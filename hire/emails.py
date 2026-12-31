"""Emails to candidates. HR writes them in HIRE Settings; what is saved there is what is sent."""

import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, flt, format_datetime, now_datetime, strip_html, validate_email_address

SETTINGS = "HIRE Settings"
DATE_FORMAT = "d MMMM yyyy, h:mm a"
COMMON = ("name", "job", "company", "exam")
FIELDS = {
	"invite": (*COMMON, "minutes", "valid_until", "button", "link"),
	"result": (*COMMON, "score", "result"),
}
DEFAULTS = {
	"invite_subject": "Online assessment: {{ exam }}",
	"invite_message": (
		"<p>Dear {{ name }},</p>"
		"<p><br></p>"
		"<p>Thank you for applying for {{ job }}. We would like you to take the next step, an online assessment.</p>"
		"<p><br></p>"
		"<p><strong>{{ exam }}</strong><br>Time allowed: {{ minutes }} minutes<br>Start before: {{ valid_until }}</p>"
		"<p><br></p>"
		"<p>{{ button }}</p>"
		"<p><br></p>"
		"<p>Please use Chrome or Edge on a laptop or desktop with a working camera and microphone. The exam starts "
		"only after you allow both. Photos are taken from your camera during the exam, and leaving the exam screen "
		"is recorded.</p>"
		"<p><br></p>"
		"<p>This link is personal, so please do not forward it. If you need extra time or another arrangement "
		"because of a disability or a health condition, reply before you start.</p>"
	),
	"result_subject": "Your assessment result: {{ exam }}",
	"result_message": (
		"<p>Dear {{ name }},</p>"
		"<p><br></p>"
		"<p>Thank you for taking {{ exam }}. Your score is {{ score }}%, and your result is: {{ result }}.</p>"
		"<p><br></p>"
		"<p>Our recruitment team will contact you about the next step.</p>"
	),
}
for _field in ("invite_message", "result_message"):
	# The editor's own wrapper, so the email looks the same before and after HR edits it.
	DEFAULTS[_field] = f'<div class="ql-editor read-mode">{DEFAULTS[_field]}</div>'
TOKEN = re.compile(r"\{\{(?:\s|&nbsp;)*([a-z_]+)(?:\s|&nbsp;)*\}\}")
BUTTON = (
	'<a href="{0}" style="display:inline-block;padding:10px 18px;background:#1d4e89;color:#ffffff;'
	'text-decoration:none;border-radius:4px"><span style="color:#ffffff !important">{1}</span></a>'
)


def check(kind, subject, message):
	"""Refuse a template that would reach a candidate with a broken placeholder or no exam link."""
	names = ", ".join("{{ %s }}" % f for f in FIELDS[kind])
	for text in (subject, message):
		if not strip_html(text or "").strip():
			frappe.throw(_("The email needs a subject and a message."))
		unknown = [t for t in TOKEN.findall(text) if t not in FIELDS[kind]]
		if unknown or re.search(r"\{\{|\}\}", TOKEN.sub("", text)):
			frappe.throw(
				_("{0} cannot be filled in. Type placeholders exactly like these: {1}").format(
					escape_html("{{ %s }}" % unknown[0]) if unknown else _("A placeholder"), names
				)
			)
	used = set(TOKEN.findall(message))
	if set(TOKEN.findall(subject)) & {"button", "link"}:
		frappe.throw(_("Put the exam link in the message, not in the subject."))
	if kind == "invite" and not used & {"button", "link"}:
		frappe.throw(_("Add {{ button }} or {{ link }} to the message. Candidates need it to open the exam."))


def fill(kind, values):
	"""Subject and message with every placeholder replaced, in one pass."""
	settings = frappe.get_cached_doc(SETTINGS)
	subject = settings.get(f"{kind}_subject") or DEFAULTS[f"{kind}_subject"]
	message = settings.get(f"{kind}_message") or DEFAULTS[f"{kind}_message"]
	plain = {k: str(v if v is not None else "") for k, v in values.items()}
	safe = {k: escape_html(v) for k, v in plain.items()}
	if "link" in plain:
		safe["button"] = BUTTON.format(safe["link"], _("Open the assessment"))
	subject = TOKEN.sub(lambda m: plain.get(m[1], ""), subject)
	message = TOKEN.sub(lambda m: safe.get(m[1], ""), message)
	return " ".join(subject.split()), message


def sender():
	account = frappe.get_cached_doc(SETTINGS).sender_account
	return frappe.db.get_value("Email Account", account, "email_id") if account else None


def send(kind, doc, **values):
	"""Email trouble must not undo screening or a submitted exam."""
	try:
		opening = frappe.db.get_value("Job Opening", doc.job_opening, ["job_title", "company"], as_dict=True) or {}
		subject, message = fill(
			kind,
			{
				"name": doc.applicant_name,
				"job": opening.get("job_title") or _("our open position"),
				"company": opening.get("company"),
				"exam": doc.exam,
				**values,
			},
		)
		frappe.sendmail(
			recipients=[doc.email_id],
			sender=sender(),
			subject=subject,
			message=message,
			reference_doctype=doc.doctype,
			reference_name=doc.name,
		)
		return True
	except Exception:
		frappe.clear_last_message()
		# A plain traceback: one with variables would write the secret link to the log.
		frappe.log_error(title=f"Exam email not sent: {doc.name}", message=frappe.get_traceback())
		return False


def send_invitation(doc, link):
	exam = frappe.get_cached_doc("Exam", doc.exam)
	return send(
		"invite",
		doc,
		minutes=cint(exam.duration_minutes) + cint(doc.extra_minutes),
		valid_until=format_datetime(doc.valid_until, DATE_FORMAT),
		link=link,
	)


def send_result(doc):
	return send("result", doc, score=f"{flt(doc.percentage):g}", result=_(doc.result))


def fill_blank_settings():
	"""New installs and updates start with the standard text, ready to edit."""
	for field, text in DEFAULTS.items():
		if not frappe.db.get_single_value(SETTINGS, field):
			frappe.db.set_single_value(SETTINGS, field, text, update_modified=False)


# --- buttons on HIRE Settings ------------------------------------------------


def _sample(kind):
	frappe.has_permission(SETTINGS, "write", throw=True)
	if kind not in FIELDS:
		frappe.throw(_("Unknown email."))
	return fill(
		kind,
		{
			"name": "Asha Kulkarni",
			"job": "Python Developer",
			"company": frappe.db.get_value("Company", {}, "name") or "Your Company",
			"exam": "Python Developer Assessment",
			"minutes": 60,
			"valid_until": format_datetime(add_days(now_datetime(), 7), DATE_FORMAT),
			"link": frappe.utils.get_url("/exam"),
			"score": 72,
			"result": _("Pass"),
		},
	)


@frappe.whitelist()
def preview(kind: str):
	subject, message = _sample(kind)
	return {"subject": subject, "message": message}


@frappe.whitelist(methods=["POST"])
def send_test(kind: str, to: str):
	"""Send the sample, with made-up details and no working exam link, to an address HR types."""
	subject, message = _sample(kind)
	validate_email_address(to, throw=True)
	queued = frappe.sendmail(recipients=[to], sender=sender(), subject=f"[Test] {subject}", message=message)
	if not queued:
		frappe.throw(_("No email was sent. Try a different address, and check your outgoing Email Account."))
	return to


@frappe.whitelist()
def standard_text(kind: str):
	frappe.has_permission(SETTINGS, "write", throw=True)
	return {f: DEFAULTS[f] for f in (f"{kind}_subject", f"{kind}_message")}
