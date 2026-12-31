frappe.pages["hiring-dashboard"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Hiring Dashboard"), single_column: true });
	wrapper.dashboard = new HiringDashboard(page);
};
frappe.pages["hiring-dashboard"].on_page_show = (wrapper) => wrapper.dashboard?.load();

class HiringDashboard {
	constructor(page) {
		this.page = page;
		const change = () => this.load();
		this.job = page.add_field({ fieldname: "job", label: __("Job Opening"), fieldtype: "Link", options: "Job Opening", change });
		this.days = page.add_field({
			fieldname: "days",
			label: __("Applied In"),
			fieldtype: "Select",
			default: "90",
			options: [
				{ value: "30", label: __("Last 30 Days") },
				{ value: "90", label: __("Last 90 Days") },
				{ value: "365", label: __("Last 12 Months") },
				{ value: "0", label: __("All Time") },
			],
			change,
		});
		page.add_inner_button(__("Export"), () => this.export());
		this.body = $('<div class="hire-dash p-3"></div>').appendTo(page.main);
	}

	async load() {
		const ask = (this.ask = {});
		const data = await frappe.xcall("hire.dashboard.get_data", { job_opening: this.job.get_value() || null, days: this.days.get_value() || 90 });
		if (ask !== this.ask) return; // a newer filter was chosen meanwhile
		this.data = data;
		this.draw();
	}

	draw() {
		const d = this.data, s = d.stages, esc = (t) => frappe.utils.escape_html(String(t ?? ""));
		if (!s.applied) return this.body.html(`<p class="text-muted p-5 text-center">${__("No applicants match these filters.")}</p>`);
		const none = `<p class="text-muted">${__("Not enough finished exams yet.")}</p>`;
		const tile = (label, value, note) => `<div class="hd-card"><div>${label}</div><div class="hd-big">${value}</div><div class="text-muted small">${note}</div></div>`;
		const bars = (rows, max, suffix = "") =>
			rows.map(([label, value, tip]) => `<div class="hd-row" title="${esc(tip || `${label}: ${value}${suffix}`)}"><span class="hd-label">${esc(label)}</span><span class="hd-track"><i style="width:${max ? (value / max) * 85 : 0}%"></i><span>${value}${suffix}</span></span></div>`).join("");
		const stages = [["applied", __("Applied")], ["shortlisted", __("Shortlisted")], ["taken", __("Took the exam")], ["passed", __("Passed")], ["hired", __("Hired")]];

		this.body.html(`<style>
			.hire-dash { --hd: #2a78d6; font-variant-numeric: tabular-nums; }
			.hd-tiles, .hd-grid { display: grid; gap: 16px; margin-bottom: 16px; }
			.hd-tiles { grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); }
			.hd-grid { grid-template-columns: repeat(auto-fit, minmax(min(430px, 100%), 1fr)); }
			.hd-card { border: 1px solid var(--border-color); border-radius: 10px; padding: 16px 18px; background: var(--card-bg); min-width: 0; }
			.hd-card h5 { margin: 0 0 2px; font-weight: 600; } .hd-big { font-size: 28px; font-weight: 700; line-height: 1.3; }
			.hd-row { display: flex; align-items: center; gap: 10px; min-height: 34px; } .hd-label { width: 38%; max-width: 230px; flex: none; }
			.hd-track { flex: 1; display: flex; align-items: center; gap: 8px; } .hd-track i { height: 18px; background: var(--hd); border-radius: 0 4px 4px 0; } .hd-row:hover i, .hd-col:hover rect { opacity: .8; }
			.hd-card svg text { fill: var(--text-color); font-size: 12px; }
		</style>
		<div class="hd-tiles">
			${tile(__("Applicants"), s.applied, __("In {0} job openings", [d.jobs.length]))}
			${tile(__("Pass rate"), d.marked ? Math.round((d.passed / d.marked) * 100) + "%" : "–", __("{0} of {1} marked exams", [d.passed, d.marked]))}
			${tile(__("Average score"), d.average === null ? "–" : d.average + "%", d.pass_mark === null ? "" : __("Pass mark is {0}%", [d.pass_mark]))}
			${tile(__("Waiting for review"), d.waiting, `<a href="#" class="waiting">${__("Open the list")}</a>`)}
		</div>
		<div class="hd-grid">
			<div class="hd-card"><h5>${__("From application to hire")}</h5><p class="text-muted small">${__("Number of applicants at each stage")}</p>${bars(stages.map(([k, l]) => [l, s[k]]), s.applied)}</div>
			<div class="hd-card"><h5>${__("Exam scores")}</h5><p class="text-muted small">${__("Candidates by score (%)")}</p>${d.marked ? this.histogram() : none}</div>
			<div class="hd-card"><h5>${__("By job")}</h5><div class="table-responsive mt-3"><table class="table mb-0"><thead><tr><th>${__("Job")}</th>${stages.map(([, l]) => `<th class="text-right">${l}</th>`).join("")}</tr></thead>
				<tbody>${d.jobs.map((j) => `<tr><td>${frappe.utils.get_form_link("Job Opening", j.job, true, esc(j.title || j.job))}</td>${stages.map(([k]) => `<td class="text-right">${j[k]}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>
			<div class="hd-card"><h5>${__("Questions most people get wrong")}</h5><p class="text-muted small">${__("Share of answers that earned less than half the marks. A very high share can mean the question is unclear.")}</p>
				${d.hardest.length ? bars(d.hardest.map((q) => [q.title, q.wrong, __("{0}% of {1} answers", [q.wrong, q.answers])]), 100, "%") : none}</div>
		</div>`);
		this.body.find(".waiting").on("click", (e) => {
			e.preventDefault();
			frappe.set_route("List", "Exam Attempt", { status: "Pending Review" });
		});
	}

	histogram() {
		const { bins, pass_mark } = this.data, max = Math.max(...bins), h = 130;
		const cols = bins.map((n, i) => {
			const y = 160 - (n / max) * h, x = 10 + i * 53, range = `${i * 10}–${i === 9 ? 100 : i * 10 + 9}`;
			return `<g class="hd-col"><title>${range}%: ${n}</title><rect x="${x}" y="${y}" width="51" height="${160 - y}" rx="4" fill="var(--hd)"/>${n ? `<rect x="${x}" y="${Math.max(y, 156)}" width="51" height="${160 - Math.max(y, 156)}" fill="var(--hd)"/><text x="${x + 25}" y="${y - 6}" text-anchor="middle">${n}</text>` : ""}<text x="${x + 25}" y="177" text-anchor="middle">${range}</text></g>`;
		});
		const px = 9 + pass_mark * 5.3;
		const line = pass_mark ? `<path d="M${px} 2V160" stroke="var(--text-color)" stroke-dasharray="4 3"/><text x="${px + (pass_mark > 50 ? -6 : 6)}" y="11" text-anchor="${pass_mark > 50 ? "end" : "start"}">${__("Pass mark {0}%", [pass_mark])}</text>` : "";
		return `<svg viewBox="0 -4 550 186" width="100%" role="img" aria-label="${__("Candidates by score (%)")}: ${bins.join(", ")}">${cols.join("")}<path d="M8 160H542" stroke="var(--border-color)"/>${line}</svg>`;
	}

	export() {
		if (!this.data) return;
		const head = [__("Job"), __("Applied"), __("Shortlisted"), __("Took the exam"), __("Passed"), __("Hired")];
		const rows = this.data.jobs.map((j) => [j.title || j.job, j.applied, j.shortlisted, j.taken, j.passed, j.hired]);
		frappe.tools.downloadify([head, ...rows], null, __("Hiring Dashboard"));
	}
}
