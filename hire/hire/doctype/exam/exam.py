import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from hire import papers, runner


class Exam(Document):
	def validate(self):
		if cint(self.duration_minutes) <= 0:
			frappe.throw(_("Duration must be more than zero."))
		if not 0 <= flt(self.pass_percentage) <= 100:
			frappe.throw(_("Pass Percentage must be between 0 and 100."))
		if self.snapshot_interval and cint(self.snapshot_interval) < 10:
			frappe.throw(_("Camera snapshots can be taken at most every 10 seconds."))
		self.validate_questions()
		if self.question_selection == papers.RANDOM:
			if not self.question_sets:
				frappe.throw(_("Add at least one random question set."))
			papers.validate_sets(self)
		else:
			self.set("question_sets", [])
			if not self.questions:
				frappe.throw(_("Add at least one question."))
		self.set_totals()
		self.validate_question_times()
		kinds = {row.question_type for row in [*self.questions, *self.question_sets]}
		if "Coding" in kinds and not runner.is_configured():
			frappe.throw(_("Coding questions need a code runner. Set it up in HIRE Settings first."))

	def validate_questions(self):
		seen = set()
		for row in self.questions:
			if row.question in seen:
				frappe.throw(_("Row {0}: question {1} is repeated.").format(row.idx, row.question))
			seen.add(row.question)
			question = frappe.db.get_value(
				"Exam Question", row.question, ["marks", "question_type", "disabled"], as_dict=True
			)
			if question.disabled:
				frappe.throw(_("Row {0}: question {1} is disabled.").format(row.idx, row.question))
			row.question_type = question.question_type
			row.marks = flt(row.marks) or question.marks

	def validate_question_times(self):
		if not self.one_by_one:
			return
		needed = 0
		for row in [*self.questions, *self.question_sets]:
			seconds = papers.question_seconds(self, row.question_type)
			if seconds < 10:
				frappe.throw(_("Give each question at least 10 seconds."))
			needed += seconds * (cint(row.pick) if row.doctype == "Exam Question Set" else 1)
		if needed > cint(self.duration_minutes) * 60:
			frappe.throw(
				_("The time for all questions adds up to {0} minutes, but the exam is {1} minutes.").format(
					-(-needed // 60), self.duration_minutes
				)
			)

	def set_totals(self):
		self.questions_per_paper = len(self.questions) + sum(cint(row.pick) for row in self.question_sets)
		self.total_marks = sum(flt(row.marks) for row in self.questions) + sum(
			cint(row.pick) * flt(row.marks) for row in self.question_sets
		)
