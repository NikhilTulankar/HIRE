import json

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from hire import emails

MODULE = "HIRE"
QUALIFICATIONS = "\nHigh School\nDiploma\nBachelor's\nMaster's\nDoctorate"
WEB_FORM = "job-application"

CUSTOM_FIELDS = {
	"Job Opening": [
		{
			"fieldname": "ha_tab",
			"fieldtype": "Tab Break",
			"label": "Screening and Exam",
			"insert_after": "publish_salary_range",
		},
		{
			"fieldname": "ha_enabled",
			"fieldtype": "Check",
			"label": "Screen Applicants Automatically",
			"insert_after": "ha_tab",
		},
		{
			"fieldname": "ha_threshold",
			"fieldtype": "Percent",
			"label": "Shortlist at Score",
			"default": "60",
			"insert_after": "ha_enabled",
		},
		{"fieldname": "ha_cb1", "fieldtype": "Column Break", "insert_after": "ha_threshold"},
		{
			"fieldname": "ha_exam",
			"fieldtype": "Link",
			"options": "Exam",
			"label": "Exam",
			"insert_after": "ha_cb1",
		},
		{
			"fieldname": "ha_auto_invite",
			"fieldtype": "Check",
			"label": "Email Exam Link to Shortlisted Applicants",
			"default": "1",
			"insert_after": "ha_exam",
		},
		{
			"fieldname": "ha_sb_skills",
			"fieldtype": "Section Break",
			"label": "Skills",
			"insert_after": "ha_auto_invite",
		},
		{
			"fieldname": "ha_skills",
			"fieldtype": "Table",
			"options": "Screening Skill",
			"label": "Required Skills",
			"insert_after": "ha_sb_skills",
		},
		{
			"fieldname": "ha_sb_criteria",
			"fieldtype": "Section Break",
			"label": "Other Criteria",
			"insert_after": "ha_skills",
		},
		{
			"fieldname": "ha_min_experience",
			"fieldtype": "Float",
			"label": "Minimum Experience (Years)",
			"non_negative": 1,
			"insert_after": "ha_sb_criteria",
		},
		{
			"fieldname": "ha_min_qualification",
			"fieldtype": "Select",
			"options": QUALIFICATIONS,
			"label": "Minimum Qualification",
			"insert_after": "ha_min_experience",
		},
		{
			"fieldname": "ha_max_notice",
			"fieldtype": "Int",
			"label": "Maximum Notice Period (Days)",
			"non_negative": 1,
			"insert_after": "ha_min_qualification",
		},
		{
			"fieldname": "ha_enforce",
			"fieldtype": "Check",
			"label": "Applicant Must Meet All of These",
			"description": "Otherwise a miss only lowers the score",
			"insert_after": "ha_max_notice",
		},
		{"fieldname": "ha_cb2", "fieldtype": "Column Break", "insert_after": "ha_enforce"},
		{
			"fieldname": "ha_weight_skills",
			"fieldtype": "Int",
			"label": "Weight: Skills",
			"default": "70",
			"non_negative": 1,
			"insert_after": "ha_cb2",
		},
		{
			"fieldname": "ha_weight_experience",
			"fieldtype": "Int",
			"label": "Weight: Experience",
			"default": "20",
			"non_negative": 1,
			"insert_after": "ha_weight_skills",
		},
		{
			"fieldname": "ha_weight_qualification",
			"fieldtype": "Int",
			"label": "Weight: Qualification",
			"default": "10",
			"non_negative": 1,
			"insert_after": "ha_weight_experience",
		},
	],
	"Job Applicant": [
		{
			"fieldname": "ha_sb_profile",
			"fieldtype": "Section Break",
			"label": "Skills and Experience",
			"insert_after": "resume_link",
		},
		{
			"fieldname": "ha_skills_text",
			"fieldtype": "Small Text",
			"label": "Key Skills",
			"description": "Comma separated",
			"insert_after": "ha_sb_profile",
		},
		{
			"fieldname": "ha_experience",
			"fieldtype": "Float",
			"label": "Total Experience (Years)",
			"non_negative": 1,
			"insert_after": "ha_skills_text",
		},
		{"fieldname": "ha_cb1", "fieldtype": "Column Break", "insert_after": "ha_experience"},
		{
			"fieldname": "ha_qualification",
			"fieldtype": "Select",
			"options": QUALIFICATIONS,
			"label": "Highest Qualification",
			"insert_after": "ha_cb1",
		},
		{
			"fieldname": "ha_notice_days",
			"fieldtype": "Int",
			"label": "Notice Period (Days)",
			"non_negative": 1,
			"insert_after": "ha_qualification",
		},
		{
			"fieldname": "ha_sb_screening",
			"fieldtype": "Section Break",
			"label": "Screening and Exam",
			"insert_after": "ha_notice_days",
		},
		{
			"fieldname": "ha_score",
			"fieldtype": "Percent",
			"label": "Screening Score",
			"read_only": 1,
			"no_copy": 1,
			"in_list_view": 1,
			"insert_after": "ha_sb_screening",
		},
		{
			"fieldname": "ha_status",
			"fieldtype": "Select",
			"options": "\nShortlisted\nNeeds Review\nBelow Criteria",
			"label": "Screening Status",
			"read_only": 1,
			"no_copy": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"insert_after": "ha_score",
		},
		{
			"fieldname": "ha_decision",
			"fieldtype": "Select",
			"options": "\nShortlist\nDo Not Shortlist",
			"label": "HR Decision",
			"description": "Overrides the automatic status",
			"no_copy": 1,
			"insert_after": "ha_status",
		},
		{
			"fieldname": "ha_notes",
			"fieldtype": "Small Text",
			"label": "Why This Score",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "ha_decision",
		},
		{"fieldname": "ha_cb2", "fieldtype": "Column Break", "insert_after": "ha_notes"},
		{
			"fieldname": "ha_exam_status",
			"fieldtype": "Data",
			"label": "Exam Status",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "ha_cb2",
		},
		{
			"fieldname": "ha_exam_score",
			"fieldtype": "Percent",
			"label": "Exam Score",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "ha_exam_status",
		},
		{
			"fieldname": "ha_exam_result",
			"fieldtype": "Data",
			"label": "Exam Result",
			"read_only": 1,
			"no_copy": 1,
			"in_standard_filter": 1,
			"insert_after": "ha_exam_score",
		},
	],
}

WEB_FORM_FIELDS = [
	{"fieldname": "", "fieldtype": "Section Break", "label": "Skills and Experience"},
	{
		"fieldname": "ha_skills_text",
		"fieldtype": "Small Text",
		"label": "Key Skills",
		"reqd": 1,
		"description": "Separate with commas. Example: Python, SQL, Excel",
	},
	{"fieldname": "ha_experience", "fieldtype": "Float", "label": "Total Experience (Years)", "reqd": 1},
	{"fieldname": "", "fieldtype": "Column Break", "label": ""},
	{
		"fieldname": "ha_qualification",
		"fieldtype": "Select",
		"options": QUALIFICATIONS,
		"label": "Highest Qualification",
		"reqd": 1,
	},
	{"fieldname": "ha_notice_days", "fieldtype": "Int", "label": "Notice Period (Days)"},
]


def after_install():
	setup()
	settings = frappe.get_single("HIRE Settings")
	settings.flags.ignore_permissions = True
	settings.save()


def after_migrate():
	setup()


def setup():
	fields = {
		doctype: [{**field, "module": MODULE} for field in rows] for doctype, rows in CUSTOM_FIELDS.items()
	}
	create_custom_fields(fields, update=True)
	sort_applicants_by_score()
	show_scores_in_list()
	extend_job_application_form()
	emails.fill_blank_settings()


def sort_applicants_by_score():
	"""Highest screening score first, unless the site already chose its own order."""
	if frappe.db.exists("Property Setter", {"doc_type": "Job Applicant", "property": "sort_field"}):
		return
	for prop, value in (("sort_field", "ha_score"), ("sort_order", "DESC")):
		setter = make_property_setter(
			"Job Applicant", None, prop, value, "Data", for_doctype=True, validate_fields_for_doctype=False
		)
		setter.db_set("module", MODULE)


def show_scores_in_list():
	"""Give the list room for the score columns, unless HR already set up its own columns."""
	if frappe.db.exists("List View Settings", "Job Applicant"):
		return
	columns = [
		("applicant_name", "Applicant Name"),
		("status_field", "Status"),
		("ha_score", "Screening Score"),
		("ha_status", "Screening Status"),
		("ha_exam_result", "Exam Result"),
		("job_title", "Job Opening"),
	]
	frappe.get_doc(
		{
			"doctype": "List View Settings",
			"name": "Job Applicant",
			"total_fields": "6",
			"fields": json.dumps([{"fieldname": f, "label": label} for f, label in columns]),
		}
	).insert(ignore_permissions=True)


def extend_job_application_form():
	"""Add our questions to HRMS's public form.

	Rows are written directly: saving a standard Web Form in developer mode
	would rewrite files inside the hrms app. Runs after each migrate because an
	HRMS update resets the form.
	"""
	if not frappe.db.exists("Web Form", WEB_FORM):
		return
	if frappe.db.exists("Web Form Field", {"parent": WEB_FORM, "fieldname": "ha_skills_text"}):
		return
	idx = frappe.db.count("Web Form Field", {"parent": WEB_FORM})
	for offset, field in enumerate(WEB_FORM_FIELDS, start=1):
		frappe.get_doc(
			{
				"doctype": "Web Form Field",
				"parent": WEB_FORM,
				"parenttype": "Web Form",
				"parentfield": "web_form_fields",
				"idx": idx + offset,
				**field,
			}
		).db_insert()
	frappe.clear_document_cache("Web Form", WEB_FORM)


def before_uninstall():
	names = [f["fieldname"] for f in WEB_FORM_FIELDS if f["fieldname"]]
	frappe.db.delete("Web Form Field", {"parent": WEB_FORM, "fieldname": ("in", names)})
	frappe.db.delete("Web Form Field", {"parent": WEB_FORM, "label": "Skills and Experience"})
	for doctype, rows in CUSTOM_FIELDS.items():
		frappe.db.delete("Custom Field", {"dt": doctype, "fieldname": ("in", [r["fieldname"] for r in rows])})
		frappe.clear_cache(doctype=doctype)
	if "ha_score" in (frappe.db.get_value("List View Settings", "Job Applicant", "fields") or ""):
		frappe.delete_doc("List View Settings", "Job Applicant", ignore_permissions=True)
	frappe.db.delete("Property Setter", {"doc_type": "Job Applicant", "module": MODULE})
	frappe.clear_document_cache("Web Form", WEB_FORM)
