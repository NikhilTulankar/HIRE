frappe.ui.form.on("Job Applicant", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(
			__("Exam Attempts"),
			() => frappe.set_route("List", "Exam Attempt", { job_applicant: frm.doc.name }),
			__("View")
		);
		if (["Rejected", "Accepted"].includes(frm.doc.status)) return;
		frm.add_custom_button(
			__("Exam Invitation"),
			async () => {
				const r = frm.doc.job_title
					? await frappe.db.get_value("Job Opening", frm.doc.job_title, "ha_exam")
					: null;
				frappe.new_doc("Exam Attempt", {
					job_applicant: frm.doc.name,
					exam: r?.message?.ha_exam || undefined,
				});
			},
			__("Create")
		);
	},
});
