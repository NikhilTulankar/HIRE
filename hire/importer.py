"""Adds many questions from an Excel file. HR sees every problem before anything is saved."""

import io
import re

import frappe
from frappe import _
from frappe.utils import cint, escape_html, flt, strip_html

COLUMNS = [
	"Type",
	"Skill",
	"Difficulty",
	"Title",
	"Question",
	*[f"Option {letter}" for letter in "ABCDEF"],
	"Correct",
	"Marks",
	"Negative Marks",
	"Word Limit",
	"Keywords",
	"Model Answer",
]
TYPES = ("Single Choice", "Multiple Choice", "Descriptive")
DIFFICULTIES = ("Easy", "Medium", "Hard")
MAX_ROWS = 1000
MAX_BYTES = 5 * 1024 * 1024
ROLES = ("HR User", "HR Manager", "System Manager")


def _allowed():
	frappe.only_for(ROLES)
	frappe.has_permission("Exam Question", "create", throw=True)


def _text(value):
	if value is None:
		return ""
	if isinstance(value, float) and value.is_integer():
		value = int(value)
	return str(value).strip()


def _key(text):
	return re.sub(r"\s+", " ", strip_html(text or "")).strip().lower()


def _number(text, label, problems):
	if not text:
		return 0.0
	try:
		number = float(text)
	except ValueError:
		number = -1
	if not 0 <= number < 10000:
		problems.append(_("{0} must be a number").format(label))
		return 0.0
	return number


def read_rows(file_url):
	import openpyxl

	name = frappe.db.get_value("File", {"file_url": file_url, "owner": frappe.session.user})
	if not name:
		frappe.throw(_("Upload the file again."))
	file = frappe.get_doc("File", name)
	content = file.get_content()
	if isinstance(content, str):
		content = content.encode()
	if len(content) > MAX_BYTES:
		frappe.throw(_("The file is larger than 5 MB."))
	try:
		sheet = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0]
		lines = sheet.iter_rows(values_only=True, max_col=40, max_row=MAX_ROWS + 2)
		header = [_text(c).lower() for c in next(lines, [])]
		lines = list(lines)
	except Exception:
		frappe.throw(_("This file could not be read. Save it as an Excel workbook (.xlsx) and try again."))
	missing = [c for c in ("Type", "Question", "Marks") if c.lower() not in header]
	if missing:
		frappe.throw(_("Missing columns: {0}. Start from the Excel template.").format(", ".join(missing)))
	where = {c: header.index(c.lower()) for c in COLUMNS if c.lower() in header}
	rows = []
	for number, line in enumerate(lines, start=2):
		values = {c: _text(line[where[c]]) if c in where and where[c] < len(line) else "" for c in COLUMNS}
		if any(values.values()):
			rows.append((number, values))
	if len(rows) > MAX_ROWS:
		frappe.throw(_("Import at most {0} questions at a time.").format(MAX_ROWS))
	return file, rows


def check_rows(rows):
	skills = {s.lower(): s for s in frappe.get_all("Skill", pluck="name")}
	bank = {_key(q): n for n, q in frappe.get_all("Exam Question", ["name", "question"], as_list=True)}
	seen, out = {}, []
	for number, v in rows:
		problems = []
		kind = next((t for t in TYPES if t.lower() == v["Type"].lower()), "")
		if not kind:
			problems.append(_("Type must be Single Choice, Multiple Choice or Descriptive"))
		skill = skills.get(v["Skill"].lower(), "")
		if v["Skill"] and not skill:
			problems.append(_("Skill “{0}” not found").format(v["Skill"]))
		difficulty = next((d for d in DIFFICULTIES if d.lower() == (v["Difficulty"] or "Medium").lower()), "")
		if not difficulty:
			problems.append(_("Difficulty must be Easy, Medium or Hard"))
		key = _key(escape_html(v["Question"]))
		if not key:
			problems.append(_("Question is empty"))
		elif key in seen:
			problems.append(_("Same as row {0}").format(seen[key]))
		elif key in bank:
			problems.append(_("Already in the question bank: {0}").format(bank[key]))
		seen.setdefault(key, number)
		marks = _number(v["Marks"], _("Marks"), problems)
		if not marks and not any(_("Marks") in p for p in problems):
			problems.append(_("Marks are missing"))
		negative = _number(v["Negative Marks"], _("Negative Marks"), problems)
		words = _number(v["Word Limit"], _("Word Limit"), problems)

		options = []
		if kind in ("Single Choice", "Multiple Choice"):
			given = {letter: v[f"Option {letter}"] for letter in "ABCDEF" if v[f"Option {letter}"]}
			correct = {c for c in re.split(r"[\s,;]+", v["Correct"].upper()) if c}
			if len(given) < 2:
				problems.append(_("Add at least two options"))
			if not correct:
				problems.append(_("No correct answer"))
			elif correct - set(given):
				problems.append(_("Correct answer {0} is not one of the options").format(", ".join(sorted(correct - set(given)))))
			elif kind == "Single Choice" and len(correct) > 1:
				problems.append(_("Single Choice needs one correct answer"))
			options = [{"option_text": text, "is_correct": int(letter in correct)} for letter, text in given.items()]
		out.append(
			{
				"row": number,
				"values": v,
				"problems": problems,
				"doc": {
					"doctype": "Exam Question",
					"question_type": kind,
					"skill": skill or None,
					"difficulty": difficulty,
					"title": (v["Title"] or v["Question"])[:140],
					"question": "<p>" + escape_html(v["Question"]).replace("\n", "<br>") + "</p>",
					"options": options,
					"marks": marks,
					"negative_marks": negative,
					"word_limit": cint(words),
					"keywords": v["Keywords"],
					"model_answer": v["Model Answer"],
				},
			}
		)
	return out


@frappe.whitelist(methods=["POST"])
def preview(file_url: str):
	_allowed()
	_file, rows = read_rows(file_url)
	return [
		{
			"row": r["row"],
			"problems": r["problems"],
			"type": r["values"]["Type"],
			"skill": r["values"]["Skill"],
			"difficulty": r["values"]["Difficulty"] or "Medium",
			"question": r["values"]["Question"],
			"options": [r["values"][f"Option {x}"] for x in "ABCDEF" if r["values"][f"Option {x}"]],
			"correct": r["values"]["Correct"],
			"marks": r["values"]["Marks"],
		}
		for r in check_rows(rows)
	]


@frappe.whitelist(methods=["POST"])
def import_rows(file_url: str):
	"""The file is read and checked again here, so only good rows can ever be saved."""
	_allowed()
	file, rows = read_rows(file_url)
	done = 0
	for r in check_rows(rows):
		if not r["problems"]:
			frappe.get_doc(r["doc"]).insert()
			done += 1
	frappe.delete_doc("File", file.name, ignore_permissions=True)
	return done


def _send(name, header, rows):
	import openpyxl
	from openpyxl.styles import Font

	book = openpyxl.Workbook()
	sheet = book.active
	sheet.title = "Questions"
	for r, line in enumerate([header, *rows], start=1):
		for c, value in enumerate(line, start=1):
			cell = sheet.cell(r, c)
			cell.value = value
			if isinstance(value, str) and value.startswith("="):
				cell.data_type = "s"  # Text someone typed, never a formula
			if r == 1:
				cell.font = Font(bold=True)
	for c, title in enumerate(header, start=1):
		sheet.column_dimensions[openpyxl.utils.get_column_letter(c)].width = 45 if title == "Question" else 18
	sheet.freeze_panes = "A2"
	out = io.BytesIO()
	book.save(out)
	frappe.response["filename"] = name
	frappe.response["filecontent"] = out.getvalue()
	frappe.response["type"] = "binary"


@frappe.whitelist()
def template():
	_allowed()
	skill = frappe.db.get_value("Skill", {}, "name") or ""
	_send(
		"hire_questions_template.xlsx",
		COLUMNS,
		[
			["Single Choice", skill, "Easy", "Loop keyword", "Which keyword stops a Python loop early?", "break", "stop", "exit", "", "", "", "A", 1, 0, "", "", ""],
			["Multiple Choice", skill, "Medium", "Remove rows", "Which of these remove rows from a table?", "DELETE", "TRUNCATE", "SELECT", "", "", "", "A, B", 3, 0, "", "", ""],
			["Descriptive", skill, "Medium", "Primary key", "Explain a primary key with an example.", "", "", "", "", "", "", "", 5, "", 150, "unique\nidentify | identifies", "It uniquely identifies each row."],
		],
	)


@frappe.whitelist()
def rows_to_fix(file_url: str):
	_allowed()
	_file, rows = read_rows(file_url)
	bad = [r for r in check_rows(rows) if r["problems"]]
	_send(
		"questions_to_fix.xlsx",
		[*COLUMNS, "Problem"],
		[[*(r["values"][c] for c in COLUMNS), "; ".join(r["problems"])] for r in bad],
	)
