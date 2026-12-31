import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, flt, get_datetime, now_datetime

from hire import attempts


class ExamAttempt(Document):
	def before_insert(self):
		exam = frappe.db.get_value("Exam", self.exam, ["disabled", "invite_valid_days"], as_dict=True)
		if not exam or exam.disabled:
			frappe.throw(_("This exam is disabled."))
		active = frappe.db.exists(
			"Exam Attempt",
			{
				"job_applicant": self.job_applicant,
				"exam": self.exam,
				"status": ("in", ["Invited", "In Progress", "Marking", "Pending Review"]),
			},
		)
		if active:
			frappe.throw(_("{0} already has an open attempt for this exam: {1}").format(self.job_applicant, active))
		if not self.valid_until:
			self.valid_until = add_days(now_datetime(), exam.invite_valid_days or 7)
		self.status = "Invited"
		self.set("answers", [])
		for field in attempts.SYSTEM_FIELDS:
			if field != "status":
				self.set(field, None)
		self.flags.token = frappe.generate_hash(length=48)
		self.token_hash = attempts.digest(self.flags.token)

	def after_insert(self):
		attempts.sync_applicant(self)
		attempts.email_invitation(self, self.flags.token)

	def validate(self):
		if self.is_new():
			if get_datetime(self.valid_until) <= now_datetime():
				frappe.throw(_("Invitation Valid Until must be in the future."))
			return
		if not self.flags.by_system:
			self.keep_system_fields()
		self.set_totals()

	def keep_system_fields(self):
		"""HR may change marks and comments. Everything the exam recorded stays as recorded."""
		before = self.get_doc_before_save()
		if not before:
			return
		for field in attempts.SYSTEM_FIELDS:
			self.set(field, before.get(field))
		recorded = {row.name: row for row in before.answers}
		if {row.name for row in self.answers} != set(recorded):
			frappe.throw(_("Answers cannot be added or removed."))
		for row in self.answers:
			old = recorded[row.name]
			changed = flt(row.awarded_marks) != flt(old.awarded_marks) or (row.reviewer_comment or "") != (
				old.reviewer_comment or ""
			)
			if changed and self.status not in ("Pending Review", "Completed"):
				frappe.throw(_("Marks can be changed only after the exam is submitted."))
			for field in attempts.ANSWER_SYSTEM_FIELDS:
				row.set(field, old.get(field))
			if flt(row.awarded_marks) > flt(row.marks):
				frappe.throw(_("Row {0}: awarded marks are more than the maximum.").format(row.idx))
			if flt(row.awarded_marks) < min(0, flt(row.auto_marks)):
				frappe.throw(_("Row {0}: awarded marks are too low.").format(row.idx))

	def set_totals(self):
		if self.status not in ("Pending Review", "Completed"):
			return
		self.total_marks = sum(flt(row.marks) for row in self.answers)
		self.obtained_marks = max(0, flt(sum(flt(row.awarded_marks) for row in self.answers), 2))
		self.percentage = flt(self.obtained_marks / self.total_marks * 100, 2) if self.total_marks else 0
		if self.status == "Completed":
			needed = flt(attempts.paper(self).get("pass_percentage"))
			self.result = "Pass" if self.percentage >= needed else "Fail"
		else:
			self.result = ""

	def on_update(self):
		attempts.sync_applicant(self)

	def on_trash(self):
		for name in frappe.get_all("Exam Proctor Event", {"exam_attempt": self.name}, pluck="name"):
			frappe.delete_doc("Exam Proctor Event", name, ignore_permissions=True, force=True)
