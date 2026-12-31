frappe.ui.form.on("HIRE Settings", {
	refresh(frm) {
		if (!frm.doc.runner_url) return;
		frm.add_custom_button(__("Test Code Runner"), async () => {
			if (frm.is_dirty()) await frm.save();
			const found = await frappe.xcall("hire.runner.test_connection");
			frappe.msgprint({
				title: __("Code runner is answering"),
				message: Object.entries(found)
					.map(([name, ok]) => `<div class="py-1"><span class="indicator-pill ${ok ? "green" : "orange"}">${ok ? __("Ready") : __("Not installed")}</span> ${name}</div>`)
					.join(""),
			});
		});
	},
});
