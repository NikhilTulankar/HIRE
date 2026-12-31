frappe.ui.form.on("Job Opening", {
	refresh(frm) {
		frm.set_query("ha_exam", () => ({ filters: { disabled: 0 } }));
		if (frm.is_new() || !frm.doc.ha_enabled) return;
		frm.add_custom_button(
			__("Screen All Applicants Again"),
			() =>
				frappe
					.xcall("hire.screening.rescreen", { job_opening: frm.doc.name })
					.then((n) => frappe.show_alert(__("Screening {0} applicants in the background", [n]))),
			__("Screening")
		);
		frm.add_custom_button(
			__("View Ranking"),
			() => frappe.set_route("query-report", "Applicant Ranking", { job_opening: frm.doc.name }),
			__("Screening")
		);
	},
});
