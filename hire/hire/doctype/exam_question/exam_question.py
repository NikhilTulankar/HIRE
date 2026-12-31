import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class ExamQuestion(Document):
	def validate(self):
		if flt(self.marks) <= 0:
			frappe.throw(_("Marks must be more than zero."))
		if self.question_type == "Descriptive":
			self.set("options", [])
			self.negative_marks = 0
			return
		if len(self.options) < 2:
			frappe.throw(_("Add at least two options."))
		correct = sum(1 for o in self.options if o.is_correct)
		if self.question_type == "Single Choice" and correct != 1:
			frappe.throw(_("A single choice question needs exactly one correct option."))
		if not correct:
			frappe.throw(_("Mark at least one option as correct."))
