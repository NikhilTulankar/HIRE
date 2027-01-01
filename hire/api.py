"""What the candidate's exam page may call. Guests, identified by a secret link.

Every rule that matters (time, session, marks, violation limit) is applied here;
the browser is never trusted with the answer key or the clock.
"""

import base64
import binascii
import io
import json
import random
from math import ceil

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime, time_diff_in_seconds

from hire import runner
from hire.attempts import GRACE_SECONDS, digest, finish, paper
from hire.papers import pick_questions, question_seconds

COUNTED = {
	"tab_hidden": "Left the exam tab",
	"window_blur": "Switched to another window",
	"fullscreen_exit": "Left full screen",
	"camera_lost": "Camera stopped",
	"mic_lost": "Microphone stopped",
	"screen_lost": "Stopped sharing the screen",
	"second_screen": "Connected a second screen",
}
LOGGED = {
	"right_click": "Tried to right-click",
	"clipboard": "Tried to copy, cut or paste",
	"shortcut": "Used a blocked key",
	"noise": "Sustained sound picked up",
	"extended_display": "More than one display connected",
	"reload": "Reopened the exam page",
}
MERGE_SECONDS = 3
MAX_IMAGE_BYTES = 400 * 1024
MAX_EVENTS = 3000
MAX_ANSWER_CHARS = 20000
SCREEN_CONSENT = "I also agree that pictures of my whole screen are taken during the exam."


def _rules(exam):
	return {
		"screen": cint(exam.record_screen),
		"watermark": cint(exam.watermark),
		"one_screen": cint(exam.one_screen),
		"one_by_one": cint(exam.one_by_one),
		"show_camera": cint(exam.show_camera),
	}


def _attempt(token, lock=False):
	name = frappe.db.get_value("Exam Attempt", {"token_hash": digest(token)}) if token else None
	if not name:
		frappe.throw(_("This exam link is not valid. Please use the latest link sent to you."), frappe.PermissionError)
	return frappe.get_doc("Exam Attempt", name, for_update=lock)


def _running(token, session):
	"""The attempt, locked. Second value is False when the exam is already over."""
	doc = _attempt(token, lock=True)
	if doc.status != "In Progress":
		return doc, False
	if not session or digest(session) != doc.session_hash:
		frappe.throw(_("This exam is open in another browser."), frappe.PermissionError)
	if now_datetime() > add_to_date(get_datetime(doc.ends_on), seconds=GRACE_SECONDS):
		return finish(doc.name, "Time over"), False
	if not _settle(doc):
		return finish(doc.name, "Time over"), False
	return doc, True


def _settle(doc):
	"""One question at a time: move past questions whose time ran out. False when none are left."""
	sheet = paper(doc)
	if not (sheet.get("rules") or {}).get("one_by_one"):
		return True
	position, ends = cint(doc.current_question), get_datetime(doc.question_ends_on)
	while now_datetime() > add_to_date(ends, seconds=GRACE_SECONDS):
		position += 1
		if position >= len(sheet["questions"]):
			return False
		ends = add_to_date(ends, seconds=sheet["questions"][position]["seconds"])
	if position != cint(doc.current_question):
		_go_to(doc, position, ends)
	return True


def _go_to(doc, position, ends):
	doc.current_question, doc.question_ends_on = position, ends
	frappe.db.set_value(
		"Exam Attempt",
		doc.name,
		{"current_question": position, "question_ends_on": ends},
		update_modified=False,
	)


def _may_answer(doc, row):
	"""False for a question the candidate has already passed, or has not reached."""
	if not (paper(doc).get("rules") or {}).get("one_by_one"):
		return True
	return doc.answers[cint(doc.current_question)].name == row


def _dealt(doc):
	"""The questions this candidate may see now, without answers, keywords or hidden tests."""
	sheet = paper(doc)
	rows = {row.question: row for row in doc.answers}
	out = {"total": len(sheet["questions"]), "position": 0}
	chosen = sheet["questions"]
	if (sheet.get("rules") or {}).get("one_by_one"):
		out["position"] = cint(doc.current_question)
		out["question_seconds"] = max(0, ceil(time_diff_in_seconds(doc.question_ends_on, now_datetime())))
		chosen = [chosen[out["position"]]]
	out["questions"] = [
		{
			"row": rows[q["id"]].name,
			"type": q["type"],
			"text": q["text"],
			"marks": q["marks"],
			"negative_marks": q["negative_marks"],
			"word_limit": q["word_limit"],
			"options": q["options"],
			"languages": q.get("languages"),
			"time_limit": q.get("time_limit"),
			"samples": [
				{"input": t["input"], "expected": t["expected"]} for t in q.get("tests", []) if t["sample"]
			],
			"language": rows[q["id"]].code_language or "",
			"selected": json.loads(rows[q["id"]].selected_options or "[]"),
			"answer": rows[q["id"]].answer_text or "",
		}
		for q in chosen
	]
	return out


def _closed(doc):
	out = {"closed": True, "reason": doc.submit_reason or doc.status}
	if doc.status == "Completed" and frappe.db.get_value("Exam", doc.exam, "share_result"):
		out.update(result=doc.result, percentage=flt(doc.percentage))
	return out


def _seconds_left(doc):
	return max(0, int(time_diff_in_seconds(doc.ends_on, now_datetime())))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=600, seconds=3600)
def get_info(token: str):
	doc = _attempt(token)
	exam = frappe.get_cached_doc("Exam", doc.exam)
	status = doc.status
	if status == "Invited" and get_datetime(doc.valid_until) < now_datetime():
		status = "Expired"
	rules = (paper(doc).get("rules") or {}) if doc.paper_json else _rules(exam)
	consent = frappe.db.get_single_value("HIRE Settings", "consent_text") or ""
	info = {
		"status": status,
		"rules": rules,
		"email": doc.email_id if rules.get("watermark") else "",
		"name": doc.applicant_name,
		"exam": exam.title,
		"minutes": cint(exam.duration_minutes) + cint(doc.extra_minutes),
		"questions": cint(exam.questions_per_paper) or len(exam.questions),
		"instructions": exam.instructions,
		"max_violations": cint(exam.max_violations),
		"auto_submit": exam.on_limit == "Submit exam automatically",
		"consent_text": f"{consent} {_(SCREEN_CONSENT)}".strip() if rules.get("screen") else consent,
	}
	if status in ("Marking", "Pending Review", "Completed"):
		info.update(_closed(doc))
	return info


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(key="token", limit=60, seconds=3600)
def start(token: str, photo: str, consent: int = 0, session: str | None = None, screen: str | None = None):
	"""Start or resume. Refused without consent and a real camera picture."""
	doc = _attempt(token, lock=True)
	resuming = doc.status == "In Progress"
	if resuming:
		if doc.session_hash and digest(session) != doc.session_hash:
			frappe.throw(
				_("This exam is already open in another browser. Contact the recruiter if your computer crashed."),
				frappe.PermissionError,
			)
		doc, open_ = (doc, True) if not doc.session_hash else _running(token, session)
		if not open_ or not _seconds_left(doc) or not _settle(doc):
			return _closed(finish(doc.name, "Time over"))
	elif doc.status != "Invited" or get_datetime(doc.valid_until) < now_datetime():
		frappe.throw(_("This exam link can no longer be used."), frappe.PermissionError)

	if not cint(consent):
		frappe.throw(_("Please agree to the camera and microphone terms to start."))
	image = _read_image(photo, reject_dark=True)
	rules = (paper(doc).get("rules") or {}) if resuming else _rules(frappe.get_cached_doc("Exam", doc.exam))
	screen_image = _read_image(screen, screen=True) if rules.get("screen") else None

	if not doc.session_hash:
		session = frappe.generate_hash(length=48)
		doc.session_hash = digest(session)
	if not resuming:
		_deal_paper(doc)
	doc.flags.by_system = True
	doc.flags.ignore_permissions = True
	doc.save()
	if resuming:
		_record(doc, "reload", LOGGED["reload"])
	_save_photo(doc, image, "Photo at start")
	if screen_image:
		_save_photo(doc, screen_image, "Screen at start", "screen")

	exam = frappe.get_cached_doc("Exam", doc.exam)
	return {
		"session": session,
		"seconds_left": _seconds_left(doc),
		"violations": cint(doc.violation_count),
		"snapshot_interval": cint(exam.snapshot_interval),
		**_dealt(doc),
	}


def _deal_paper(doc):
	"""Copy the questions into the attempt, so later edits never change a running exam."""
	exam = frappe.get_doc("Exam", doc.exam)
	rng = random.SystemRandom()
	questions = []
	for name, marks in pick_questions(exam):
		q = frappe.get_doc("Exam Question", name)
		options = [{"id": o.name, "text": o.option_text} for o in q.options]
		if exam.shuffle_options:
			rng.shuffle(options)
		questions.append(
			{
				"id": q.name,
				"type": q.question_type,
				"text": q.question,
				"marks": marks,
				"negative_marks": flt(q.negative_marks),
				"word_limit": cint(q.word_limit),
				"options": options,
				"correct": [o.name for o in q.options if o.is_correct],
				"keywords": q.keywords,
				"model_answer": q.model_answer,
			}
		)
		if q.question_type == "Coding":
			questions[-1].update(
				languages=[{"name": row.language, "starter": row.starter_code} for row in q.languages],
				time_limit=cint(q.time_limit),
				memory_limit=cint(q.memory_limit),
				tests=[
					{
						"input": t.test_input or "",
						"expected": t.expected_output or "",
						"sample": cint(t.is_sample),
						"marks": flt(t.marks),
					}
					for t in q.test_cases
				],
			)
	# Extra time for a candidate stretches every question, not only the whole exam.
	stretch = (cint(exam.duration_minutes) + cint(doc.extra_minutes)) / cint(exam.duration_minutes)
	for q in questions:
		q["seconds"] = int(question_seconds(exam, q["type"]) * stretch)
	if exam.shuffle_questions:
		rng.shuffle(questions)
	doc.paper_json = json.dumps(
		{
			"pass_percentage": flt(exam.pass_percentage),
			"auto_descriptive": exam.descriptive_marking == "Automatic from keywords",
			"rules": _rules(exam),
			"questions": questions,
		}
	)
	doc.set("answers", [])
	for q in questions:
		doc.append("answers", {"question": q["id"], "question_type": q["type"], "marks": q["marks"]})
	now = now_datetime()
	doc.status = "In Progress"
	doc.started_on = doc.consent_on = now
	doc.ends_on = add_to_date(now, minutes=cint(exam.duration_minutes) + cint(doc.extra_minutes))
	doc.ip_address = frappe.local.request_ip
	if exam.one_by_one:
		doc.current_question = 0
		doc.question_ends_on = add_to_date(now, seconds=questions[0]["seconds"])


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_answer(
	token: str,
	session: str,
	row: str,
	selected: list | None = None,
	text: str | None = None,
	language: str | None = None,
):
	doc, open_ = _running(token, session)
	if not open_:
		return _closed(doc)
	if not _may_answer(doc, row):
		return {"skipped": True, "seconds_left": _seconds_left(doc)}
	answer, question = _question(doc, row)
	if question["type"] == "Coding":
		values = _code_values(question, language, text)
	elif question["type"] == "Descriptive":
		text = (text or "")[:MAX_ANSWER_CHARS]
		if question["word_limit"] and len(text.split()) > question["word_limit"]:
			frappe.throw(_("The answer is over the word limit."))
		values = {"answer_text": text, "answered": int(bool(text.strip()))}
	else:
		allowed = {o["id"] for o in question["options"]}
		chosen = [o for o in dict.fromkeys(str(s) for s in selected or []) if o in allowed]
		if question["type"] == "Single Choice":
			chosen = chosen[:1]
		values = {"selected_options": json.dumps(chosen), "answered": int(bool(chosen))}
	frappe.db.set_value("Exam Attempt Answer", answer.name, values, update_modified=False)
	return {"saved": True, "seconds_left": _seconds_left(doc)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def run_code(token: str, session: str, row: str, language: str, text: str):
	"""Save the code, then try it on the sample tests only."""
	doc, open_ = _running(token, session)
	if not open_:
		return _closed(doc)
	if not _may_answer(doc, row):
		frappe.throw(_("The time for this question is over."))
	answer, question = _question(doc, row)
	if question["type"] != "Coding":
		frappe.throw(_("Question not found."))
	frappe.db.set_value(
		"Exam Attempt Answer", answer.name, _code_values(question, language, text), update_modified=False
	)
	key = f"hire-run:{doc.name}"
	if frappe.cache.get_value(key, expires=True):
		frappe.throw(_("Please wait a few seconds before running again."))
	frappe.cache.set_value(key, 1, expires_in_sec=4)
	# Release the row: the clock, violations and other answers must not wait for the program.
	frappe.db.commit()  # nosemgrep
	samples = [t for t in question["tests"] if t["sample"]]
	try:
		results = runner.run_tests(language, text, samples, question["time_limit"], question["memory_limit"])
	except runner.RunnerError:
		frappe.log_error(title=f"Code runner problem: {doc.name}", message=frappe.get_traceback())
		return {"unavailable": True, "seconds_left": _seconds_left(doc)}
	return {"results": results, "seconds_left": _seconds_left(doc)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def log_event(token: str, session: str, event: str):
	doc, open_ = _running(token, session)
	if not open_:
		return _closed(doc)
	count = cint(doc.violation_count)
	if event in LOGGED:
		_record(doc, event, LOGGED[event])
	elif event in COUNTED:
		# One Alt+Tab fires several browser events. Count it once.
		last = frappe.db.get_value(
			"Exam Proctor Event", {"exam_attempt": doc.name, "counted": 1}, "creation", order_by="creation desc"
		)
		fresh = not last or time_diff_in_seconds(now_datetime(), last) > MERGE_SECONDS
		_record(doc, event, COUNTED[event], counted=fresh)
		if fresh:
			count += 1
			frappe.db.set_value("Exam Attempt", doc.name, "violation_count", count, update_modified=False)
			exam = frappe.get_cached_doc("Exam", doc.exam)
			if count > cint(exam.max_violations) and exam.on_limit == "Submit exam automatically":
				return _closed(finish(doc.name, "Violation limit"))
	else:
		frappe.throw(_("Unknown event."))
	return {"violations": count, "seconds_left": _seconds_left(doc)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def snapshot(token: str, session: str, photo: str, kind: str = "camera"):
	doc, open_ = _running(token, session)
	if not open_:
		return _closed(doc)
	screen = kind == "screen"
	if screen and not (paper(doc).get("rules") or {}).get("screen"):
		return {"seconds_left": _seconds_left(doc)}
	event_type = "screen" if screen else "snapshot"
	last = frappe.db.get_value(
		"Exam Proctor Event",
		{"exam_attempt": doc.name, "event_type": event_type},
		"creation",
		order_by="creation desc",
	)
	if not last or time_diff_in_seconds(now_datetime(), last) >= (2 if screen else 5):
		_save_photo(doc, _read_image(photo, screen=screen), "Screen" if screen else "Camera snapshot", event_type)
	return {"seconds_left": _seconds_left(doc)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def next_question(token: str, session: str, row: str):
	"""Leave question `row` for good. Calling it twice moves on only once."""
	doc, open_ = _running(token, session)
	if not open_:
		return _closed(doc)
	sheet = paper(doc)
	if not (sheet.get("rules") or {}).get("one_by_one"):
		frappe.throw(_("Question not found."))
	if _may_answer(doc, row):
		position = cint(doc.current_question) + 1
		if position >= len(sheet["questions"]):
			late = now_datetime() >= add_to_date(get_datetime(doc.question_ends_on), seconds=-2)
			return _closed(finish(doc.name, "Time over" if late else "Candidate"))
		_go_to(doc, position, add_to_date(now_datetime(), seconds=sheet["questions"][position]["seconds"]))
	return {**_dealt(doc), "seconds_left": _seconds_left(doc)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def submit(token: str, session: str):
	doc, open_ = _running(token, session)
	return _closed(finish(doc.name, "Candidate") if open_ else doc)


# --- helpers -----------------------------------------------------------------


def _question(doc, row):
	answer = next((a for a in doc.answers if a.name == row), None)
	if not answer:
		frappe.throw(_("Question not found."))
	return answer, next(q for q in paper(doc)["questions"] if q["id"] == answer.question)


def _code_values(question, language, text):
	starters = {row["name"]: row["starter"] for row in question["languages"]}
	if language not in starters:
		frappe.throw(_("Choose one of the languages allowed for this question."))
	text = text or ""
	if len(text) > MAX_ANSWER_CHARS:
		frappe.throw(_("The code is too long."))
	written = bool(text.strip()) and text.strip() != (starters[language] or "").strip()
	return {"answer_text": text, "code_language": language, "answered": int(written)}


def _record(doc, event_type, details, counted=False):
	if not counted and frappe.db.count("Exam Proctor Event", {"exam_attempt": doc.name}) >= MAX_EVENTS:
		return None
	return frappe.get_doc(
		{
			"doctype": "Exam Proctor Event",
			"exam_attempt": doc.name,
			"event_type": event_type,
			"details": details,
			"counted": int(counted),
		}
	).insert(ignore_permissions=True)


def _read_image(data_url, reject_dark=False, screen=False):
	"""Decode, check and re-encode, so only a genuine small JPEG is ever stored."""
	from PIL import Image, ImageStat

	bad = _("The camera picture could not be read. Check your camera and try again.")
	if screen:
		bad = _("The picture of your screen could not be read. Share your whole screen again.")
	prefix = "data:image/jpeg;base64,"
	if not (data_url or "").startswith(prefix) or len(data_url) > MAX_IMAGE_BYTES * 4 / 3 + 100:
		frappe.throw(bad)
	try:
		image = Image.open(io.BytesIO(base64.b64decode(data_url[len(prefix) :], validate=True)), formats=["JPEG"])
		if image.width > 1920 or image.height > 1920:
			raise ValueError
		image = image.convert("RGB")
	except (binascii.Error, ValueError, OSError):
		frappe.throw(bad)
	if reject_dark and ImageStat.Stat(image.convert("L")).mean[0] < 8:
		frappe.throw(_("The camera picture is dark. Uncover the camera or turn on a light, then try again."))
	image.thumbnail((1600, 1600) if screen else (640, 640))
	out = io.BytesIO()
	image.save(out, "JPEG", quality=55 if screen else 65)
	return out.getvalue()


def _save_photo(doc, content, details, event_type="snapshot"):
	event = _record(doc, event_type, details)
	if not event:
		return
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{event.name}.jpg",
			"attached_to_doctype": "Exam Proctor Event",
			"attached_to_name": event.name,
			"attached_to_field": "snapshot",
			"is_private": 1,
			"content": content,
		}
	).insert(ignore_permissions=True)
	event.db_set("snapshot", file.file_url, update_modified=False)
