frappe.ui.form.on("Exam Question", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.question_type !== "Coding") return;
		frm.add_custom_button(__("Test Model Solutions"), async () => {
			if (frm.is_dirty()) await frm.save();
			frappe.dom.freeze(__("Running..."));
			let runs;
			try {
				runs = await frappe.xcall("hire.hire.doctype.exam_question.exam_question.test_solutions", {
					question: frm.doc.name,
				});
			} finally {
				frappe.dom.unfreeze();
			}
			const code = (s) => `<pre class="mb-0">${frappe.utils.escape_html(s || "")}</pre>`;
			frappe.msgprint({
				title: __("Model Solution Results"),
				wide: true,
				message: runs
					.map((r) => `<h5>${frappe.utils.escape_html(r.language)}</h5><table class="table table-bordered table-sm"><thead><tr><th>${__("Input")}</th><th>${__("Expected")}</th><th>${__("Output")}</th><th>${__("Result")}</th></tr></thead><tbody>
						${r.results.map((t) => `<tr><td>${code(t.input)}</td><td>${code(t.expected)}</td><td>${code(t.error || t.output)}</td><td><span class="indicator-pill ${t.passed ? "green" : "red"}">${t.passed ? __("Passed") : __("Failed")}</span></td></tr>`).join("")}</tbody></table>`)
					.join(""),
			});
		});
	},
});
