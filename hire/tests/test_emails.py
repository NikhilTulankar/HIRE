from unittest.mock import patch

import frappe

from hire import api, emails
from hire.tests.test_hiring import photo
from hire.tests.test_v12 import TestDashboard as _Case


class TestEmails(_Case):
	test_counts = None

	def settings(self, **values):
		doc = frappe.get_doc("HIRE Settings")
		doc.update(values)
		doc.save()

	def sent(self, act):
		with patch("frappe.sendmail") as mail:
			act()
		return mail.call_args.kwargs if mail.called else None

	def test_invitation_uses_the_saved_text(self):
		self.settings(
			invite_subject="Hi {{ name }}: {{exam}}",
			invite_message="<p>{{ name }} / {{ job }} / {{&nbsp;minutes }}</p><p>{{ button }}</p><p>{{ link }}</p>",
		)
		got = self.sent(self.apply)
		self.assertEqual(got["subject"], f"Hi Asha <b>K</b>: {self.exam.name}")
		self.assertIn(f"Asha &lt;b&gt;K&lt;/b&gt; / {self.opening.job_title} / 30</p>", got["message"])
		self.assertEqual(got["message"].count("/exam#"), 2)
		self.assertNotIn("{{", got["message"])

	def test_details_are_never_read_as_placeholders(self):
		self.settings(invite_message="<p>{{ name }} {{ button }}</p>")
		_subject, message = emails.fill("invite", {"name": "{{ link }}", "link": "https://x/exam#secret"})
		self.assertTrue(message.startswith("<p>{{ link }} <a href"))

	def test_result_email_uses_the_saved_text(self):
		self.use(share_result=1, questions=[{"question": self.single}])
		self.settings(result_subject="R {{ result }}", result_message="<p>{{ name }} got {{ score }}</p>")
		_a, _name, token = self.invited()
		session = api.start(token, photo(), consent=1)["session"]
		got = self.sent(lambda: api.submit(token, session))
		self.assertEqual((got["subject"], got["message"][-9:]), ("R Fail", "got 0</p>"))

	def test_broken_text_is_refused(self):
		for bad in (
			{"invite_message": "<p>No way to open the exam</p>"},
			{"invite_message": "<p>{{ button }} {{ nmae }}</p>"},
			{"invite_message": "<p>{{ button }} {{ na<b>me</b> }}</p>"},
			{"invite_message": "<p>{{ button }} {{ score }}</p>"},
			{"invite_subject": "{{ link }}"},
			{"result_message": "<p><br></p>"},
		):
			with self.assertRaises(frappe.ValidationError, msg=str(bad)):
				self.settings(**bad)

	def test_blank_text_becomes_standard(self):
		self.settings(invite_subject="", invite_message="")
		got = frappe.get_doc("HIRE Settings")
		self.assertEqual(got.invite_subject, emails.DEFAULTS["invite_subject"])
		self.assertIn("{{ button }}", got.invite_message)

	def test_test_email_and_guest_is_refused(self):
		got = self.sent(lambda: emails.send_test("invite", "hr@company.test"))
		self.assertEqual(got["recipients"], ["hr@company.test"])
		self.assertTrue(got["subject"].startswith("[Test] "))
		with self.assertRaises(frappe.ValidationError):
			emails.send_test("invite", "not an address")
		with patch("frappe.sendmail", return_value=None), self.assertRaises(frappe.ValidationError):
			emails.send_test("invite", "hr@company.test")
		frappe.set_user("Guest")
		for args in ((emails.preview,), (emails.send_test, "a@b.test"), (emails.standard_text,)):
			with self.assertRaises(frappe.PermissionError):
				args[0]("invite", *args[1:])


del _Case
