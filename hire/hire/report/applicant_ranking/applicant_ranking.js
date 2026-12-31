frappe.query_reports["Applicant Ranking"] = {
	filters: [
		{ fieldname: "job_opening", label: __("Job Opening"), fieldtype: "Link", options: "Job Opening" },
		{
			fieldname: "screening_status",
			label: __("Screening"),
			fieldtype: "Select",
			options: "\nShortlisted\nNeeds Review\nBelow Criteria",
		},
		{ fieldname: "exam_result", label: __("Result"), fieldtype: "Select", options: "\nPass\nFail" },
	],
};
