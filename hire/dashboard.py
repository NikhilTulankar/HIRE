"""Numbers for the Hiring Dashboard page."""

import frappe
from frappe.utils import add_days, cint, flt, today

TAKEN = ("Marking", "Pending Review", "Completed")
MIN_ANSWERS = 5


@frappe.whitelist()
def get_data(job_opening: str | None = None, days: int = 90):
	frappe.has_permission("Job Applicant", "read", throw=True)
	frappe.has_permission("Exam Attempt", "read", throw=True)
	filters = {"job_title": job_opening} if job_opening else {"job_title": ("is", "set")}
	if cint(days):
		filters["creation"] = (">=", add_days(today(), -cint(days)))
	# get_list, so a user limited to some openings sees only those.
	people = frappe.get_list(
		"Job Applicant",
		filters=filters,
		fields=["name", "job_title", "status", "ha_status"],
		limit_page_length=0,
	)
	names = {p.name for p in people}
	latest = {}
	for a in frappe.get_all(
		"Exam Attempt",
		filters={"status": ("in", TAKEN)},
		fields=["name", "job_applicant", "exam", "status", "result", "percentage"],
		order_by="creation asc",
		limit_page_length=0,
	):
		if a.job_applicant in names:
			latest[a.job_applicant] = a

	titles = dict(frappe.get_all("Job Opening", fields=["name", "job_title"], as_list=True, limit_page_length=0))
	total, jobs = _stages(), {}
	for p in people:
		attempt = latest.get(p.name)
		flags = {
			"applied": 1,
			"shortlisted": p.ha_status == "Shortlisted",
			"taken": bool(attempt),
			"passed": bool(attempt) and attempt.result == "Pass",
			"hired": p.status == "Accepted",
		}
		job = jobs.setdefault(p.job_title, {"job": p.job_title, "title": titles.get(p.job_title), **_stages()})
		for stage, yes in flags.items():
			total[stage] += int(yes)
			job[stage] += int(yes)

	marked = [a for a in latest.values() if a.status == "Completed"]
	bins = [0] * 10
	for a in marked:
		bins[min(9, int(flt(a.percentage) // 10))] += 1
	pass_marks = {
		flt(p) for p in frappe.get_all("Exam", {"name": ("in", {a.exam for a in marked})}, pluck="pass_percentage")
	} if marked else set()
	return {
		"stages": total,
		"jobs": sorted(jobs.values(), key=lambda j: -j["applied"]),
		"marked": len(marked),
		"passed": sum(a.result == "Pass" for a in marked),
		"average": flt(sum(flt(a.percentage) for a in marked) / len(marked), 1) if marked else None,
		"waiting": sum(a.status == "Pending Review" for a in latest.values()),
		"bins": bins,
		"pass_mark": pass_marks.pop() if len(pass_marks) == 1 else None,
		"hardest": hardest([a.name for a in marked]),
	}


def _stages():
	return dict.fromkeys(("applied", "shortlisted", "taken", "passed", "hired"), 0)


def hardest(attempts, limit=5):
	"""Questions most often answered badly: under half the marks. Blank answers are left out."""
	if not attempts:
		return []
	tally = {}
	for row in frappe.get_all(
		"Exam Attempt Answer",
		filters={"parent": ("in", attempts), "answered": 1},
		fields=["question", "marks", "awarded_marks"],
		limit_page_length=0,
	):
		seen = tally.setdefault(row.question, [0, 0])
		seen[0] += 1
		seen[1] += flt(row.awarded_marks) < flt(row.marks) / 2
	ranked = sorted(
		((bad / n * 100, n, q) for q, (n, bad) in tally.items() if n >= MIN_ANSWERS and bad), reverse=True
	)[:limit]
	return [
		{
			"question": q,
			"title": frappe.db.get_value("Exam Question", q, "title") or q,
			"wrong": round(share),
			"answers": n,
		}
		for share, n, q in ranked
	]
