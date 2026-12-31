import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class Exam(Document):
	def validate(self):
		if cint(self.duration_minutes) <= 0:
			frappe.throw(_("Duration must be more than zero."))
		if not 0 <= flt(self.pass_percentage) <= 100:
			frappe.throw(_("Pass Percentage must be between 0 and 100."))
		if self.snapshot_interval and cint(self.snapshot_interval) < 10:
			frappe.throw(_("Camera snapshots can be taken at most every 10 seconds."))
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
		self.total_marks = sum(flt(row.marks) for row in self.questions)
