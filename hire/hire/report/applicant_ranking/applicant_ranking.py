import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	conditions = {"ha_status": ("is", "set")}
	if filters.job_opening:
		conditions["job_title"] = filters.job_opening
	if filters.screening_status:
		conditions["ha_status"] = filters.screening_status
	if filters.exam_result:
		conditions["ha_exam_result"] = filters.exam_result
	rows = frappe.get_list(
		"Job Applicant",
		filters=conditions,
		fields=[
			"name",
			"applicant_name",
			"job_title",
			"ha_score",
			"ha_status",
			"ha_exam_status",
			"ha_exam_score",
			"ha_exam_result",
			"ha_experience",
			"ha_qualification",
			"ha_notes",
			"status",
		],
		limit_page_length=0,
	)
	order = {"Shortlisted": 0, "Needs Review": 1, "Below Criteria": 2}
	rows.sort(
		key=lambda r: (
			r.job_title or "",
			0 if r.ha_exam_result == "Pass" else 1,
			order.get(r.ha_status, 3),
			-flt(r.ha_exam_score),
			-flt(r.ha_score),
			r.name,
		)
	)
	rank, opening = 0, None
	for row in rows:
		rank = rank + 1 if row.job_title == opening else 1
		opening = row.job_title
		row.rank = rank
		if not row.ha_exam_result:
			row.ha_exam_score = None
	return get_columns(), rows


def get_columns():
	def col(fieldname, label, fieldtype="Data", width=120, options=None):
		return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, "options": options}

	return [
		col("rank", _("Rank"), "Int", 60),
		col("name", _("Applicant"), "Link", 190, "Job Applicant"),
		col("applicant_name", _("Name"), width=150),
		col("job_title", _("Job Opening"), "Link", 150, "Job Opening"),
		col("ha_score", _("Screening Score"), "Percent", 120),
		col("ha_status", _("Screening"), width=120),
		col("ha_exam_status", _("Exam"), width=120),
		col("ha_exam_score", _("Exam Score"), "Percent", 100),
		col("ha_exam_result", _("Result"), width=80),
		col("ha_experience", _("Experience (Years)"), "Float", 120),
		col("ha_qualification", _("Qualification"), width=120),
		col("ha_notes", _("Why This Score"), width=380),
		col("status", _("Applicant Status"), width=120),
	]
