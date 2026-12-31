"""Exam attempts: invitations, marking, results and housekeeping (HR side)."""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import (
	add_days,
	add_to_date,
	cint,
	flt,
	format_datetime,
	get_datetime,
	get_url,
	now_datetime,
	today,
)

SYSTEM_FIELDS = (
	"status",
	"invite_sent_on",
	"percentage",
	"result",
	"obtained_marks",
	"total_marks",
	"evaluated_by",
	"evaluated_on",
	"marking_note",
	"started_on",
	"ends_on",
	"submitted_on",
	"submit_reason",
	"violation_count",
	"consent_on",
	"ip_address",
	"paper_json",
	"token_hash",
	"session_hash",
)
ANSWER_SYSTEM_FIELDS = (
	"question",
	"question_type",
	"selected_options",
	"answer_text",
	"code_language",
	"code_results",
	"answered",
	"marks",
	"auto_marks",
)
GRACE_SECONDS = 15


def digest(secret):
	return hashlib.sha256((secret or "").encode()).hexdigest()


def paper(doc):
	return json.loads(doc.paper_json) if doc.paper_json else {}


def create_attempt(job_applicant, exam):
	doc = frappe.new_doc("Exam Attempt")
	doc.job_applicant = job_applicant
	doc.exam = exam
	return doc.insert(ignore_permissions=True)


def exam_link(token):
	# After '#', so the secret never reaches web server logs or referrer headers.
	return get_url(f"/exam#{token}")


def send_mail(doc, subject, template, args):
	"""Email trouble must not undo screening or a submitted exam."""
	try:
		frappe.sendmail(
			recipients=[doc.email_id],
			subject=subject,
			template=template,
			args=args,
			reference_doctype=doc.doctype,
			reference_name=doc.name,
		)
		return True
	except Exception:
		frappe.clear_last_message()
		# A plain traceback: one with variables would write the secret link to the log.
		frappe.log_error(title=f"Exam email not sent: {doc.name}", message=frappe.get_traceback())
		return False


def email_invitation(doc, token):
	exam = frappe.get_cached_doc("Exam", doc.exam)
	sent = send_mail(
		doc,
		_("Online assessment: {0}").format(exam.title),
		"exam_invitation",
		{
			"name": doc.applicant_name,
			"exam": exam.title,
			"role": frappe.db.get_value("Job Opening", doc.job_opening, "job_title"),
			"minutes": cint(exam.duration_minutes) + cint(doc.extra_minutes),
			"valid_until": format_datetime(doc.valid_until),
			"link": exam_link(token),
		},
	)
	if sent:
		doc.db_set("invite_sent_on", now_datetime(), update_modified=False)
	return sent


def sync_applicant(doc):
	latest = frappe.get_all(
		"Exam Attempt", {"job_applicant": doc.job_applicant}, pluck="name", order_by="creation desc", limit=1
	)
	if latest and latest[0] != doc.name:
		return
	done = doc.status == "Completed"
	frappe.db.set_value(
		"Job Applicant",
		doc.job_applicant,
		{
			"ha_exam_status": doc.status,
			"ha_exam_score": doc.percentage if done else 0,
			"ha_exam_result": doc.result if done else "",
		},
		update_modified=False,
	)


# --- marking -----------------------------------------------------------------


def keyword_marks(question, text):
	from hire.screening import skill_in_text

	lines = [line for line in (question.get("keywords") or "").splitlines() if line.strip()]
	if not lines or not (text or "").strip():
		return 0.0
	hits = sum(any(skill_in_text(term, text) for term in line.split("|")) for line in lines)
	return flt(flt(question["marks"]) * hits / len(lines), 2)


def code_marks(question, results):
	"""Marks for the tests passed, scaled to what the question is worth in this exam."""
	total = sum(flt(t["marks"]) for t in question["tests"])
	earned = sum(flt(t["marks"]) for t, r in zip(question["tests"], results, strict=True) if r["passed"])
	return flt(flt(question["marks"]) * earned / total, 2) if total else 0.0


def mark_answer(question, answer):
	if question["type"] == "Coding":
		return 0.0  # Filled in by mark_code, once the tests have run.
	if question["type"] == "Descriptive":
		return keyword_marks(question, answer.answer_text)
	chosen = set(json.loads(answer.selected_options or "[]"))
	if not chosen:
		return 0.0
	if chosen == set(question["correct"]):
		return flt(question["marks"])
	return -flt(question.get("negative_marks"))


def finish(name, reason):
	"""Close a running attempt and mark it. Safe to call more than once."""
	doc = frappe.get_doc("Exam Attempt", name, for_update=True)
	if doc.status != "In Progress":
		return doc
	sheet = paper(doc)
	questions = {q["id"]: q for q in sheet["questions"]}
	review = coding = False
	for row in doc.answers:
		row.auto_marks = mark_answer(questions[row.question], row)
		row.awarded_marks = row.auto_marks
		if row.question_type == "Descriptive" and row.answered and not sheet.get("auto_descriptive"):
			review = True
		if row.question_type == "Coding" and row.answered:
			coding = True
	doc.status = "Marking" if coding else "Pending Review" if review else "Completed"
	doc.submitted_on = min(now_datetime(), get_datetime(doc.ends_on))
	doc.submit_reason = reason
	if doc.status == "Completed":
		doc.evaluated_on = now_datetime()
	doc.session_hash = ""
	doc.flags.by_system = True
	doc.flags.ignore_permissions = True
	doc.save()
	if doc.status == "Completed":
		email_result(doc)
	elif doc.status == "Marking":
		queue_code_marking(doc.name)
	return doc


def queue_code_marking(name):
	frappe.enqueue(
		"hire.attempts.mark_code",
		queue="long",
		timeout=1500,
		attempt=name,
		enqueue_after_commit=True,
		now=bool(frappe.flags.in_test),
	)


def mark_code(attempt):
	"""Run every test, hidden ones too. If the runner is down, HR is told; nobody is failed for it."""
	from hire import runner

	doc = frappe.get_doc("Exam Attempt", attempt)
	if doc.status != "Marking":
		return
	questions = {q["id"]: q for q in paper(doc)["questions"]}
	results, note = {}, ""
	try:
		for row in doc.answers:
			if row.question_type == "Coding" and row.answered:
				q = questions[row.question]
				results[row.name] = runner.run_tests(
					row.code_language, row.answer_text, q["tests"], q["time_limit"], q["memory_limit"], patience=8
				)
	except runner.RunnerError as e:
		note = _("Code could not be marked: {0}. Press Mark Code Again, or enter the marks yourself.").format(e)

	doc = frappe.get_doc("Exam Attempt", attempt, for_update=True)
	if doc.status != "Marking":
		return
	for row in doc.answers:
		if row.name in results:
			row.code_results = json.dumps(results[row.name])
			row.auto_marks = row.awarded_marks = code_marks(questions[row.question], results[row.name])
	auto = paper(doc).get("auto_descriptive")
	written = any(r.question_type == "Descriptive" and r.answered for r in doc.answers)
	doc.marking_note = note
	doc.status = "Pending Review" if note or (written and not auto) else "Completed"
	if doc.status == "Completed":
		doc.evaluated_on = now_datetime()
	doc.flags.by_system = True
	doc.flags.ignore_permissions = True
	doc.save()
	if doc.status == "Completed":
		email_result(doc)


def email_result(doc):
	if frappe.db.get_value("Exam", doc.exam, "share_result"):
		send_mail(
			doc,
			_("Your assessment result: {0}").format(doc.exam),
			"exam_result",
			{
				"name": doc.applicant_name,
				"exam": doc.exam,
				"percentage": f"{flt(doc.percentage):g}",
				"result": doc.result,
			},
		)


# --- buttons on the Exam Attempt form ----------------------------------------


def _for_hr(attempt):
	doc = frappe.get_doc("Exam Attempt", attempt, for_update=True)
	doc.check_permission("write")
	return doc


@frappe.whitelist(methods=["POST"])
def finalise(attempt: str):
	doc = _for_hr(attempt)
	if doc.status != "Pending Review":
		frappe.throw(_("Only attempts waiting for review can be finalised."))
	doc.status = "Completed"
	doc.evaluated_by = frappe.session.user
	doc.evaluated_on = now_datetime()
	doc.flags.by_system = True
	doc.save()
	email_result(doc)
	return doc.result


@frappe.whitelist(methods=["POST"])
def mark_code_again(attempt: str):
	doc = _for_hr(attempt)
	if doc.status != "Pending Review" or not doc.marking_note:
		frappe.throw(_("The code in this exam is already marked."))
	doc.status = "Marking"
	doc.marking_note = ""
	doc.flags.by_system = True
	doc.save()
	queue_code_marking(doc.name)


@frappe.whitelist(methods=["POST"])
def renew_link(attempt: str, send_email: int = 0):
	"""Make a fresh link. The earlier one stops working."""
	doc = _for_hr(attempt)
	if doc.status not in ("Invited", "Expired"):
		frappe.throw(_("A new link can be made only before the exam starts."))
	token = frappe.generate_hash(length=48)
	doc.status = "Invited"
	doc.token_hash = digest(token)
	if get_datetime(doc.valid_until) <= now_datetime():
		days = frappe.db.get_value("Exam", doc.exam, "invite_valid_days") or 7
		doc.valid_until = add_days(now_datetime(), days)
	doc.flags.by_system = True
	doc.save()
	sent = email_invitation(doc, token) if cint(send_email) else False
	return {"link": exam_link(token), "sent": sent}


@frappe.whitelist(methods=["POST"])
def allow_resume(attempt: str, extra_minutes: int = 0):
	"""For a candidate whose browser or computer crashed: accept a new browser once."""
	doc = _for_hr(attempt)
	if doc.status != "In Progress":
		frappe.throw(_("This exam is not in progress."))
	doc.session_hash = ""
	if cint(extra_minutes) > 0:
		doc.ends_on = add_to_date(max(get_datetime(doc.ends_on), now_datetime()), minutes=cint(extra_minutes))
	doc.flags.by_system = True
	doc.save()


@frappe.whitelist(methods=["POST"])
def cancel(attempt: str):
	doc = _for_hr(attempt)
	if doc.status not in ("Invited", "In Progress", "Expired"):
		frappe.throw(_("A submitted exam cannot be cancelled."))
	doc.status = "Cancelled"
	doc.session_hash = ""
	doc.flags.by_system = True
	doc.save()


@frappe.whitelist()
def get_review(attempt: str):
	doc = frappe.get_doc("Exam Attempt", attempt)
	doc.check_permission("read")
	return {
		"questions": paper(doc).get("questions", []),
		"events": frappe.get_all(
			"Exam Proctor Event",
			filters={"exam_attempt": doc.name},
			fields=["event_type", "counted", "details", "snapshot", "creation"],
			order_by="creation asc",
			limit_page_length=0,
		),
	}


# --- scheduled and clean-up --------------------------------------------------


def close_overdue():
	cutoff = add_to_date(now_datetime(), seconds=-GRACE_SECONDS)
	for name in frappe.get_all("Exam Attempt", {"status": "In Progress", "ends_on": ("<", cutoff)}, pluck="name"):
		try:
			finish(name, "Time over")
			frappe.db.commit()  # nosemgrep: one bad attempt must not undo the others
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Could not close exam attempt {name}")
	# A worker restart can lose a marking job. Start it again.
	stuck = add_to_date(now_datetime(), minutes=-30)
	for name in frappe.get_all("Exam Attempt", {"status": "Marking", "modified": ("<", stuck)}, pluck="name"):
		frappe.db.set_value("Exam Attempt", name, "modified", now_datetime(), update_modified=False)
		queue_code_marking(name)
	for name in frappe.get_all(
		"Exam Attempt", {"status": "Invited", "valid_until": ("<", now_datetime())}, pluck="name"
	):
		doc = frappe.get_doc("Exam Attempt", name, for_update=True)
		if doc.status == "Invited":
			doc.status = "Expired"
			doc.flags.by_system = True
			doc.flags.ignore_permissions = True
			doc.save()


def purge_snapshots():
	days = cint(frappe.db.get_single_value("HIRE Settings", "retention_days"))
	if not days:
		return
	old = frappe.get_all(
		"Exam Proctor Event",
		filters={"snapshot": ("is", "set"), "creation": ("<", add_days(today(), -days))},
		pluck="name",
	)
	for event in old:
		files = {"attached_to_doctype": "Exam Proctor Event", "attached_to_name": event}
		for name in frappe.get_all("File", files, pluck="name"):
			frappe.delete_doc("File", name, ignore_permissions=True, force=True)
		frappe.db.set_value("Exam Proctor Event", event, "snapshot", None, update_modified=False)


def delete_for_applicant(doc, method=None):
	for name in frappe.get_all("Exam Attempt", {"job_applicant": doc.name}, pluck="name"):
		frappe.delete_doc("Exam Attempt", name, ignore_permissions=True, force=True)
