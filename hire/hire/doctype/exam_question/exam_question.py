import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from hire import runner


class ExamQuestion(Document):
	def validate(self):
		is_choice = self.question_type in ("Single Choice", "Multiple Choice")
		if not is_choice:
			self.set("options", [])
			self.negative_marks = 0
		if self.question_type == "Coding":
			self.validate_coding()
		else:
			self.set("languages", [])
			self.set("test_cases", [])
		if flt(self.marks) <= 0:
			frappe.throw(_("Marks must be more than zero."))
		if is_choice:
			self.validate_options()

	def validate_options(self):
		if len(self.options) < 2:
			frappe.throw(_("Add at least two options."))
		correct = sum(1 for o in self.options if o.is_correct)
		if self.question_type == "Single Choice" and correct != 1:
			frappe.throw(_("A single choice question needs exactly one correct option."))
		if not correct:
			frappe.throw(_("Mark at least one option as correct."))

	def validate_coding(self):
		if not self.languages:
			frappe.throw(_("Allow at least one language."))
		seen = set()
		for row in self.languages:
			if row.language in seen:
				frappe.throw(_("{0} is listed twice.").format(row.language))
			seen.add(row.language)
			row.starter_code = row.starter_code or runner.STARTERS[row.language]
			row.has_solution = int(bool((row.model_solution or "").strip()))
		if not 1 <= len(self.test_cases) <= 20:
			frappe.throw(_("Add between 1 and 20 test cases."))
		if not any(row.is_sample for row in self.test_cases):
			frappe.throw(_("Show at least one test case to the candidate as an example."))
		if not 1 <= cint(self.time_limit) <= 10:
			frappe.throw(_("Time Limit must be between 1 and 10 seconds."))
		if not 32 <= cint(self.memory_limit) <= 1024:
			frappe.throw(_("Memory Limit must be between 32 and 1024 MB."))
		self.marks = sum(flt(row.marks) for row in self.test_cases)


@frappe.whitelist(methods=["POST"])
def test_solutions(question: str):
	"""Run each model solution against every test case."""
	doc = frappe.get_doc("Exam Question", question)
	doc.check_permission("write")
	tests = [{"input": t.test_input, "expected": t.expected_output} for t in doc.test_cases]
	out = []
	try:
		for row in doc.languages:
			if row.has_solution:
				results = runner.run_tests(
					row.language, row.model_solution, tests, doc.time_limit, doc.memory_limit
				)
				out.append({"language": row.language, "results": results})
	except runner.RunnerError as e:
		frappe.throw(str(e))
	if not out:
		frappe.throw(_("Add a model solution to at least one language first."))
	return out
