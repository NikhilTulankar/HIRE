const HA = "hire.attempts.";

frappe.ui.form.on("Exam Attempt", {
	setup(frm) {
		frm.set_query("exam", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		const status = frm.doc.status;
		if (frm.is_new()) {
			frm.set_intro(__("Saving this emails the exam link to the applicant."), "blue");
			return;
		}
		frm.set_intro("");
		const grid = frm.get_field("answers").grid;
		grid.cannot_add_rows = grid.cannot_delete_rows = true;
		grid.refresh();
		const button = (label, fn) => frm.add_custom_button(label, fn);

		if (["Invited", "Expired"].includes(status)) {
			if (!frm.doc.invite_sent_on)
				frm.set_intro(__("The invitation was not emailed. Check the outgoing Email Account, or copy the link."), "orange");
			button(__("Email New Link"), () => renew(frm, 1));
			button(__("Copy New Link"), () => renew(frm, 0));
		}
		if (status === "In Progress")
			button(__("Allow Resume"), () =>
				frappe.prompt(
					{
						fieldname: "extra_minutes",
						fieldtype: "Int",
						label: __("Extra Minutes"),
						default: 0,
						description: __("The candidate can open the same link again in any browser, once."),
					},
					(v) => run(frm, "allow_resume", v),
					__("Allow Resume")
				)
			);
		if (["Invited", "In Progress", "Expired"].includes(status))
			button(__("Cancel Exam"), () =>
				frappe.confirm(__("Cancel this exam? The candidate will not be able to continue."), () =>
					run(frm, "cancel")
				)
			);
		if (status === "Marking")
			frm.set_intro(__("The candidate's code is being tested. Reload in a minute."), "blue");
		if (status === "Pending Review") {
			if (frm.doc.marking_note) {
				frm.set_intro(frappe.utils.escape_html(frm.doc.marking_note), "orange");
				button(__("Mark Code Again"), () => run(frm, "mark_code_again"));
			} else frm.set_intro(__("Check the suggested marks for written answers under Marks, then finalise."), "blue");
			frm.add_custom_button(__("Finalise Result"), async () => {
				if (frm.is_dirty()) await frm.save();
				frappe.confirm(__("Finalise the result at {0}%?", [frm.doc.percentage]), () => run(frm, "finalise"));
			}).addClass("btn-primary");
		}
		show_review(frm);
	},
});

function run(frm, method, args = {}) {
	return frappe.xcall(HA + method, { attempt: frm.doc.name, ...args }).then(() => frm.reload_doc());
}

async function renew(frm, send_email) {
	const r = await frappe.xcall(HA + "renew_link", { attempt: frm.doc.name, send_email });
	await frm.reload_doc();
	if (send_email && r.sent) frappe.show_alert({ message: __("New link emailed"), indicator: "green" });
	else frappe.msgprint({ title: __("New exam link"), message: `<code>${frappe.utils.escape_html(r.link)}</code><p class="mt-3">${__("Earlier links no longer work.")}</p>` });
}

async function show_review(frm) {
	const esc = (s) => frappe.utils.escape_html(String(s ?? ""));
	const name = frm.doc.name;
	const data = await frappe.xcall(HA + "get_review", { attempt: name });
	if (frm.doc.name !== name) return;

	const rows = Object.fromEntries((frm.doc.answers || []).map((a) => [a.question, a]));
	const sheet = data.questions
		.map((q, i) => {
			const a = rows[q.id] || {};
			let body;
			if (q.type === "Coding") {
				const tests = JSON.parse(a.code_results || "[]");
				const pre = (s) => `<pre class="mb-0">${esc(s)}</pre>`;
				body = a.answered
					? `<div class="text-muted small mb-1">${esc(a.code_language)}</div><pre class="border rounded p-3">${esc(a.answer_text)}</pre>`
					: `<span class="text-muted">${__("Not answered")}</span>`;
				if (tests.length)
					body += `<table class="table table-bordered table-sm mt-2"><thead><tr><th>${__("Input")}</th><th>${__("Expected")}</th><th>${__("Output")}</th><th>${__("Result")}</th></tr></thead><tbody>${tests
						.map((t) => `<tr><td>${pre(t.input)}</td><td>${pre(t.expected)}</td><td>${pre(t.error || t.output)}</td><td><span class="indicator-pill ${t.passed ? "green" : "red"}">${t.passed ? __("Passed") : __("Failed")}</span></td></tr>`)
						.join("")}</tbody></table>`;
			} else			if (q.type === "Descriptive") {
				body = `<div class="border rounded p-3" style="white-space:pre-wrap">${esc(a.answer_text) || `<span class="text-muted">${__("Not answered")}</span>`}</div>`;
				if (q.model_answer)
					body += `<div class="text-muted small mt-2" style="white-space:pre-wrap"><b>${__("Model answer")}:</b> ${esc(q.model_answer)}</div>`;
			} else {
				const chosen = JSON.parse(a.selected_options || "[]");
				body = q.options
					.map((o) => {
						const picked = chosen.includes(o.id), right = q.correct.includes(o.id);
						const note = [picked && __("Chosen"), right && __("Correct")].filter(Boolean).join(", ");
						const color = right ? "green" : picked ? "red" : "gray";
						return `<div class="py-1">${esc(o.text)} ${note ? `<span class="indicator-pill ${color}">${note}</span>` : ""}</div>`;
					})
					.join("");
			}
			return `<div class="mb-4 pb-3 border-bottom"><div class="d-flex justify-content-between"><b>${__("Question {0}", [i + 1])}</b><span class="text-muted">${flt(a.awarded_marks)} / ${flt(q.marks)}</span></div><div class="my-2">${frappe.dom.remove_script_and_style(q.text)}</div>${body}</div>`;
		})
		.join("");
	frm.get_field("answer_sheet").$wrapper.html(sheet || `<p class="text-muted">${__("The exam has not started.")}</p>`);

	const when = (e) => frappe.datetime.str_to_user(e.creation);
	const events = data.events.filter((e) => !["snapshot", "screen"].includes(e.event_type));
	const pictures = (type) => data.events.filter((e) => e.snapshot && e.event_type === type);
	const table = events.length
		? `<table class="table table-bordered table-sm"><thead><tr><th>${__("Time")}</th><th>${__("What happened")}</th><th>${__("Counted")}</th></tr></thead><tbody>${events
				.map((e) => `<tr><td>${when(e)}</td><td>${esc(__(e.details))}</td><td>${e.counted ? __("Yes") : ""}</td></tr>`)
				.join("")}</tbody></table>`
		: `<p class="text-muted">${__("Nothing recorded.")}</p>`;
	const gallery = (list, width) => list
		.map((e) => `<a href="${encodeURI(e.snapshot)}" target="_blank" class="mr-2 mb-2 d-inline-block"><img loading="lazy" width="${width}" src="${encodeURI(e.snapshot)}" alt="${esc(__(e.details))}"><div class="small text-muted">${when(e)}</div></a>`)
		.join("");
	frm.get_field("proctoring").$wrapper.html(
		table +
			`<h5 class="mt-4">${__("Camera")}</h5><div>${gallery(pictures("snapshot"), 160) || __("No pictures.")}</div>` +
			(pictures("screen").length ? `<h5 class="mt-4">${__("Screen")}</h5><div>${gallery(pictures("screen"), 320)}</div>` : "")
	);
}
