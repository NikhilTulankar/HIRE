"""Scores a Job Applicant against the skills and criteria on the Job Opening."""

import io
import re
import zipfile
from xml.etree import ElementTree

import frappe
from frappe import _
from frappe.utils import cint, flt

LEVELS = ["High School", "Diploma", "Bachelor's", "Master's", "Doctorate"]
INPUT_FIELDS = (
	"job_title",
	"resume_attachment",
	"ha_skills_text",
	"ha_experience",
	"ha_qualification",
	"ha_notice_days",
	"ha_decision",
	"cover_letter",
)
MAX_RESUME_BYTES = 10 * 1024 * 1024
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024


# --- document events ---------------------------------------------------------


def validate_opening(doc, method=None):
	if not doc.get("ha_enabled"):
		return
	if not doc.get("ha_skills") and not (
		flt(doc.ha_min_experience) or doc.ha_min_qualification or cint(doc.ha_max_notice)
	):
		frappe.throw(_("Add at least one required skill or criterion, or turn off automatic screening."))
	if not 0 <= flt(doc.ha_threshold) <= 100:
		frappe.throw(_("Shortlist at Score must be between 0 and 100."))


def validate_applicant(doc, method=None):
	if flt(doc.get("ha_experience")) < 0 or cint(doc.get("ha_notice_days")) < 0:
		frappe.throw(_("Experience and notice period cannot be negative."))


def queue_screening(doc, method=None):
	before = doc.get_doc_before_save()
	if before and not any(str(before.get(f) or "") != str(doc.get(f) or "") for f in INPUT_FIELDS):
		return
	if not doc.job_title:
		return
	frappe.enqueue(
		"hire.screening.screen_applicant",
		applicant=doc.name,
		enqueue_after_commit=True,
		now=bool(frappe.flags.in_test),
	)


# --- scoring -----------------------------------------------------------------


def skill_in_text(term, text):
	"""Whole-term match that copes with C++, C#, .NET and Node.js."""
	term = term.strip()
	if not term:
		return False
	pattern = r"(?<!\w)(?<!\w[-.])" + r"\s+".join(re.escape(p) for p in term.split())
	pattern += r"(?![\w+#&])(?!\.\w)"
	# One and two letter names (R, C, Go) are ordinary words in other cases.
	flags = 0 if len(term) <= 2 else re.IGNORECASE
	return bool(re.search(pattern, text, flags))


def evaluate(criteria, profile):
	"""Pure scoring. Both arguments are dicts; returns score, status and notes."""
	skills = criteria.get("skills") or []
	declared = {s.strip().lower() for s in re.split(r"[,;\n]", profile.get("skills_text") or "") if s.strip()}
	declared_text = profile.get("skills_text") or ""
	resume = profile.get("resume_text") or ""

	parts, notes, hard_misses = [], [], []

	if skills:
		matched, missing, gained, possible = [], [], 0, 0
		for row in skills:
			terms = [row["skill"], *(row.get("aliases") or "").split(",")]
			weight = cint(row.get("weight")) or 1
			possible += weight
			found = any(
				t.strip().lower() in declared or skill_in_text(t, declared_text) or skill_in_text(t, resume)
				for t in terms
				if t.strip()
			)
			if found:
				gained += weight
				matched.append(row["skill"])
			else:
				missing.append(row["skill"])
				if row.get("mandatory"):
					hard_misses.append(_("must-have skill {0}").format(row["skill"]))
		parts.append((criteria.get("weight_skills"), gained / possible))
		notes.append(_("Skills matched: {0}").format(", ".join(matched) or _("none")))
		if missing:
			notes.append(_("Skills not found: {0}").format(", ".join(missing)))

	enforce = criteria.get("enforce")
	needed = flt(criteria.get("min_experience"))
	if needed:
		has = flt(profile.get("experience"))
		parts.append((criteria.get("weight_experience"), min(has / needed, 1)))
		notes.append(_("Experience: {0} of {1} years").format(f"{has:g}", f"{needed:g}"))
		if enforce and has < needed:
			hard_misses.append(_("minimum experience"))

	level = criteria.get("min_qualification")
	if level in LEVELS:
		has = profile.get("qualification")
		ok = has in LEVELS and LEVELS.index(has) >= LEVELS.index(level)
		parts.append((criteria.get("weight_qualification"), 1 if ok else 0))
		notes.append(_("Qualification: {0} (needs {1})").format(has or _("not given"), level))
		if enforce and not ok:
			hard_misses.append(_("minimum qualification"))

	max_notice = cint(criteria.get("max_notice"))
	if max_notice and cint(profile.get("notice_days")) > max_notice:
		notes.append(
			_("Notice period: {0} days (maximum {1})").format(cint(profile.get("notice_days")), max_notice)
		)
		if enforce:
			hard_misses.append(_("notice period"))

	total = sum(cint(w) for w, _share in parts)
	if total:
		score = sum(cint(w) * share for w, share in parts) / total * 100
	else:
		score = sum(share for _w, share in parts) / len(parts) * 100 if parts else 0
	score = flt(score, 2)

	if skills and not declared and not resume.strip():
		status = "Needs Review"
		notes.append(_("No skills entered and no readable resume, so a person needs to look."))
	elif hard_misses:
		status = "Below Criteria"
		notes.append(_("Did not meet: {0}").format(", ".join(hard_misses)))
	else:
		status = "Shortlisted" if score >= flt(criteria.get("threshold")) else "Below Criteria"

	return {"score": score, "status": status, "notes": "\n".join(notes)}


def screen_applicant(applicant):
	# Lock the row so two saves close together cannot both send an invitation.
	if not frappe.db.get_value("Job Applicant", applicant, "name", for_update=True):
		return
	doc = frappe.get_doc("Job Applicant", applicant)
	opening = frappe.get_doc("Job Opening", doc.job_title) if doc.job_title else None
	if not opening or not opening.ha_enabled:
		return

	resume_text, resume_note = read_resume(doc)
	outcome = evaluate(
		{
			"skills": [s.as_dict() for s in opening.ha_skills],
			"min_experience": opening.ha_min_experience,
			"min_qualification": opening.ha_min_qualification,
			"max_notice": opening.ha_max_notice,
			"enforce": opening.ha_enforce,
			"threshold": opening.ha_threshold,
			"weight_skills": opening.ha_weight_skills,
			"weight_experience": opening.ha_weight_experience,
			"weight_qualification": opening.ha_weight_qualification,
		},
		{
			"skills_text": doc.ha_skills_text,
			"resume_text": resume_text,
			"experience": doc.ha_experience,
			"qualification": doc.ha_qualification,
			"notice_days": doc.ha_notice_days,
		},
	)
	status, notes = outcome["status"], outcome["notes"]
	if resume_note:
		notes += "\n" + resume_note
	if doc.ha_decision:
		status = "Shortlisted" if doc.ha_decision == "Shortlist" else "Below Criteria"
		notes += "\n" + _("Status set by HR decision.")

	frappe.db.set_value(
		"Job Applicant",
		doc.name,
		{"ha_score": outcome["score"], "ha_status": status, "ha_notes": notes},
		update_modified=False,
	)

	if (
		status == "Shortlisted"
		and doc.status not in ("Rejected", "Accepted")
		and opening.ha_auto_invite
		and opening.ha_exam
		and not frappe.db.get_value("Exam", opening.ha_exam, "disabled")
		and not frappe.db.exists("Exam Attempt", {"job_applicant": doc.name, "exam": opening.ha_exam})
	):
		from hire.attempts import create_attempt

		create_attempt(doc.name, opening.ha_exam)


# --- resume text -------------------------------------------------------------


def read_resume(doc):
	"""Returns (text, note). An unreadable file never blocks screening."""
	if not doc.resume_attachment:
		return "", ""
	name = frappe.db.get_value(
		"File",
		{
			"file_url": doc.resume_attachment,
			"attached_to_doctype": "Job Applicant",
			"attached_to_name": doc.name,
		},
	)
	unreadable = _("Resume could not be read automatically (scanned, protected or unsupported file).")
	if not name:
		return "", unreadable
	try:
		content = frappe.get_doc("File", name).get_content()
		if isinstance(content, str):
			content = content.encode()
		if len(content) > MAX_RESUME_BYTES:
			return "", unreadable
		text = extract_text(content)
	except Exception:
		frappe.log_error(title=f"Resume not readable: {doc.name}")
		return "", unreadable
	return (text, "") if text.strip() else ("", unreadable)


def extract_text(content):
	if content[:5] == b"%PDF-":
		from pypdf import PdfReader

		reader = PdfReader(io.BytesIO(content))
		return "\n".join(page.extract_text() or "" for page in reader.pages[:20])
	if content[:4] == b"PK\x03\x04":
		with zipfile.ZipFile(io.BytesIO(content)) as archive:
			if archive.getinfo("word/document.xml").file_size > MAX_DOCX_XML_BYTES:
				return ""
			xml = archive.read("word/document.xml")
		if b"<!DOCTYPE" in xml[:2000]:
			return ""
		ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
		root = ElementTree.fromstring(xml)
		return "\n".join("".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p"))
	try:
		return content.decode("utf-8")
	except UnicodeDecodeError:
		return ""


@frappe.whitelist(methods=["POST"])
def rescreen(job_opening: str):
	"""Score every open applicant of a job opening again."""
	frappe.has_permission("Job Opening", "write", job_opening, throw=True)
	frappe.has_permission("Job Applicant", "write", throw=True)
	names = frappe.get_list(
		"Job Applicant",
		filters={"job_title": job_opening, "status": ("not in", ["Rejected", "Accepted"])},
		pluck="name",
		limit_page_length=0,
	)
	for name in names:
		frappe.enqueue(
			"hire.screening.screen_applicant",
			applicant=name,
			enqueue_after_commit=True,
			now=bool(frappe.flags.in_test),
		)
	return len(names)
