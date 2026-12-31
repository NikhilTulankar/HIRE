import frappe


def execute():
	for doctype, field, value in (
		("Exam Question", "difficulty", "Medium"),
		("Exam", "question_selection", "Same questions for everyone"),
	):
		frappe.db.set_value(doctype, {field: ("is", "not set")}, field, value, update_modified=False)
	for name in frappe.get_all("Exam", pluck="name"):
		count = frappe.db.count("Exam Paper Question", {"parent": name, "parenttype": "Exam"})
		frappe.db.set_value("Exam", name, "questions_per_paper", count, update_modified=False)
