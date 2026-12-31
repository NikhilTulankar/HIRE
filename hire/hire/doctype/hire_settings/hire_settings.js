frappe.ui.form.on("HIRE Settings", {
	setup(frm) {
		frm.set_query("sender_account", () => ({ filters: { enable_outgoing: 1 } }));
	},

	refresh(frm) {
		for (const [kind, label] of [["invite", __("Invitation Email")], ["result", __("Result Email")]]) {
			frm.add_custom_button(__("Preview"), () => preview(frm, kind), label);
			frm.add_custom_button(__("Send Test Email"), () => send_test(frm, kind), label);
			frm.add_custom_button(__("Use Standard Text"), () => use_standard(frm, kind), label);
		}
		if (!frm.doc.runner_url) return;
		frm.add_custom_button(__("Test Code Runner"), async () => {
			await save(frm);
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

const save = (frm) => (frm.is_dirty() ? frm.save() : Promise.resolve());

async function preview(frm, kind) {
	await save(frm);
	const mail = await frappe.xcall("hire.emails.preview", { kind });
	new frappe.ui.Dialog({
		title: __("Preview With Sample Details"),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				fieldname: "mail",
				options: `<p><b>${__("Subject")}:</b> ${frappe.utils.escape_html(mail.subject)}</p><div class="border rounded p-4">${frappe.dom.remove_script_and_style(mail.message)}</div>`,
			},
		],
	}).show();
}

async function send_test(frm, kind) {
	await save(frm);
	const mine = frappe.session.user_email;
	frappe.prompt(
		{ fieldname: "to", fieldtype: "Data", options: "Email", label: __("Send To"), reqd: 1, default: mine === "admin@example.com" ? "" : mine },
		async ({ to }) => {
			await frappe.xcall("hire.emails.send_test", { kind, to });
			frappe.show_alert({ message: __("Test email queued for {0}", [to]), indicator: "green" });
		},
		__("Send Test Email"),
		__("Send")
	);
}

function use_standard(frm, kind) {
	frappe.confirm(__("Replace your text with the standard text? You can still change it before saving."), async () => {
		frm.set_value(await frappe.xcall("hire.emails.standard_text", { kind }));
	});
}
