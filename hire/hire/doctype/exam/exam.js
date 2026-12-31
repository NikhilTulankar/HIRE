frappe.ui.form.on("Exam", {
	setup(frm) {
		frm.set_query("question", "questions", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		if (!frm.is_new()) frm.add_custom_button(__("Preview Sample Papers"), () => sample_papers(frm));
	},
});

async function sample_papers(frm) {
	if (frm.is_dirty()) await frm.save();
	const papers = await frappe.xcall("hire.papers.sample_papers", { exam: frm.doc.name });
	const esc = frappe.utils.escape_html;
	const table = (rows, i) => `<div class="col-md-6"><h5>${__("Candidate {0}", ["AB"[i]])}</h5>
		<table class="table table-bordered table-sm"><thead><tr><th>${__("Question")}</th><th>${__("Type")}</th><th>${__("Skill")}</th><th class="text-right">${__("Marks")}</th></tr></thead><tbody>
		${rows.map((q) => `<tr><td>${esc(q.title)}</td><td>${__(q.question_type)}</td><td>${esc(q.skill || "")}</td><td class="text-right">${q.marks}</td></tr>`).join("")}</tbody></table></div>`;
	new frappe.ui.Dialog({
		title: __("Sample Papers"),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "papers", options: `<div class="row">${papers.map(table).join("")}</div>` }],
	}).show();
}
