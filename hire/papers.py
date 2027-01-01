"""Chooses the questions for a paper, fixed or drawn at random from the question bank."""

import random

import frappe
from frappe import _
from frappe.utils import cint, flt

RANDOM = "Random from question bank"


def matching(row, exclude=()):
	"""Names of the enabled questions one random set can draw from."""
	filters = {"disabled": 0, "question_type": row.question_type}
	if row.skill:
		filters["skill"] = row.skill
	if row.difficulty:
		filters["difficulty"] = row.difficulty
	return [n for n in frappe.get_all("Exam Question", filters, pluck="name") if n not in exclude]


def overlap(a, b):
	"""Could one question belong to both sets? If so it might be drawn twice."""
	return (
		a.question_type == b.question_type
		and (a.skill == b.skill or not a.skill or not b.skill)
		and (a.difficulty == b.difficulty or not a.difficulty or not b.difficulty)
	)


def validate_sets(exam):
	fixed = {row.question for row in exam.questions}
	for i, row in enumerate(exam.question_sets):
		if cint(row.pick) < 1 or flt(row.marks) <= 0:
			frappe.throw(_("Random set {0}: enter the number of questions and the marks.").format(row.idx))
		for other in exam.question_sets[:i]:
			if overlap(row, other):
				frappe.throw(
					_("Random sets {0} and {1} can pick the same question. Give them a different skill, type or difficulty.").format(
						other.idx, row.idx
					)
				)
		row.available = len(matching(row, fixed))
		if row.available < cint(row.pick):
			frappe.throw(
				_("Random set {0} needs {1} questions, but the question bank has only {2}.").format(
					row.idx, row.pick, row.available
				)
			)
		# With fewer than four times the questions, candidates' papers share many of them.
		row.bank_check = _("Enough") if row.available >= 4 * cint(row.pick) else _("Small bank")


def question_seconds(exam, question_type):
	field = {"Coding": "coding_seconds", "Descriptive": "written_seconds"}.get(question_type, "choice_seconds")
	return cint(exam.get(field))


def pick_questions(exam):
	"""List of (question, marks) for one candidate."""
	chosen = [(row.question, flt(row.marks)) for row in exam.questions]
	if exam.question_selection == RANDOM:
		rng = random.SystemRandom()
		fixed = {name for name, _marks in chosen}
		for row in exam.question_sets:
			pool = matching(row, fixed)
			if len(pool) < cint(row.pick):
				frappe.throw(_("This exam is not ready. Please contact the recruiter."))
			chosen += [(name, flt(row.marks)) for name in rng.sample(pool, cint(row.pick))]
	return chosen


@frappe.whitelist()
def sample_papers(exam: str):
	"""Two example papers for HR. Nothing is saved."""
	doc = frappe.get_doc("Exam", exam)
	doc.check_permission("read")
	papers = []
	for _i in range(2):
		rows = []
		for name, marks in pick_questions(doc):
			q = frappe.db.get_value(
				"Exam Question", name, ["name", "title", "skill", "question_type", "difficulty"], as_dict=True
			)
			rows.append({**q, "marks": marks})
		papers.append(rows)
	return papers
