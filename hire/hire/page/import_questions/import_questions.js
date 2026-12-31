frappe.pages["import-questions"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Import Questions"), single_column: true });
	new ImportQuestions(page);
};

class ImportQuestions {
	constructor(page) {
		this.page = page;
		this.body = $('<div class="p-3"></div>').appendTo(page.main);
		page.add_inner_button(__("Download Excel Template"), () => download("hire.importer.template"));
		page.add_inner_button(__("Question Bank"), () => frappe.set_route("List", "Exam Question"));
		this.empty();
	}

	empty() {
		this.page.clear_primary_action();
		this.body.html(`<p>${__("Fill in the Excel template, then upload it here. You will see every problem before anything is saved.")}</p>
			<p class="text-muted">${__("Coding questions are added one at a time on the Exam Question form.")}</p>
			<button class="btn btn-primary btn-sm choose">${__("Choose Excel File")}</button>`);
		this.body.find(".choose").on("click", () => this.choose());
	}

	choose() {
		new frappe.ui.FileUploader({
			allow_multiple: false,
			make_attachments_public: false,
			disable_file_browser: true,
			allow_web_link: false,
			allow_link: false,
			allow_take_photo: false,
			restrictions: { allowed_file_types: [".xlsx"], max_file_size: 5 * 1024 * 1024 },
			on_success: (file) => this.check(file),
		});
	}

	async check(file) {
		this.file = file;
		this.rows = await frappe.xcall("hire.importer.preview", { file_url: file.file_url });
		this.show("all");
	}

	show(filter) {
		const esc = (s) => frappe.utils.escape_html(String(s ?? ""));
		const bad = this.rows.filter((r) => r.problems.length);
		const good = this.rows.length - bad.length;
		const list = { all: this.rows, ready: this.rows.filter((r) => !r.problems.length), fix: bad }[filter];
		const shown = list.slice(0, 200);
		const tab = (key, label, n) => `<button class="btn btn-sm ${key === filter ? "btn-primary" : "btn-default"}" data-filter="${key}">${label} ${n}</button>`;
		this.body.html(`
			<div class="d-flex align-items-center mb-3"><div class="flex-grow-1"><b>${esc(this.file.file_name)}</b>
				<div class="text-muted">${__("{0} rows read. Nothing is saved until you press Import.", [this.rows.length])}</div></div>
				<button class="btn btn-default btn-sm choose">${__("Choose Another File")}</button></div>
			<div class="d-flex mb-3" style="gap:8px">${tab("all", __("All"), this.rows.length)}${tab("ready", __("Ready"), good)}${tab("fix", __("Need Fixing"), bad.length)}
				<span class="flex-grow-1"></span>${bad.length ? `<button class="btn btn-default btn-sm download">${__("Download Rows to Fix")}</button>` : ""}</div>
			<div class="table-responsive"><table class="table table-bordered"><thead><tr>${["Row", "Type", "Skill", "Difficulty", "Question", "Options", "Correct", "Marks", "Status"].map((h) => `<th>${__(h)}</th>`).join("")}</tr></thead><tbody>
			${shown.map((r) => `<tr><td>${r.row}</td><td>${esc(r.type)}</td><td>${esc(r.skill)}</td><td>${esc(r.difficulty)}</td><td>${esc(r.question)}</td><td>${r.options.map(esc).join(" | ")}</td><td>${esc(r.correct)}</td><td>${esc(r.marks)}</td>
				<td>${r.problems.length ? r.problems.map((p) => `<div class="text-danger">✕ ${esc(p)}</div>`).join("") : `<span class="text-success">✓ ${__("Ready")}</span>`}</td></tr>`).join("")}
			</tbody></table></div>
			${list.length > shown.length ? `<p class="text-muted">${__("Showing the first {0} of {1} rows.", [shown.length, list.length])}</p>` : ""}`);
		this.body.find("[data-filter]").on("click", (e) => this.show($(e.currentTarget).data("filter")));
		this.body.find(".choose").on("click", () => this.choose());
		this.body.find(".download").on("click", () => download("hire.importer.rows_to_fix", { file_url: this.file.file_url }));
		if (good) this.page.set_primary_action(__("Import {0} Questions", [good]), () => this.save());
		else this.page.clear_primary_action();
	}

	async save() {
		this.page.btn_primary.prop("disabled", true);
		try {
			const n = await frappe.xcall("hire.importer.import_rows", { file_url: this.file.file_url });
			this.empty();
			frappe.msgprint({ title: __("Done"), indicator: "green", message: __("{0} questions added to the question bank.", [n]) });
		} finally {
			this.page.btn_primary.prop("disabled", false);
		}
	}
}

function download(method, args = {}) {
	window.open(`/api/method/${method}?${new URLSearchParams(args)}`);
}
