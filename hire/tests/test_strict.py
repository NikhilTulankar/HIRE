import json

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from hire import api, attempts
from hire.tests.test_hiring import photo
from hire.tests.test_v12 import TestDashboard as _Case


class TestStrict(_Case):
	test_counts = None

	def begin(self, **rules):
		self.use(shuffle_questions=0, **rules)
		_a, self.name_, self.token = self.invited()
		data = api.start(self.token, photo(), consent=1, screen=photo())
		self.session = data["session"]
		return data

	def doc(self):
		return frappe.get_doc("Exam Attempt", self.name_)

	def test_one_question_at_a_time(self):
		data = self.begin(one_by_one=1)
		first = data["questions"][0]["row"]
		self.assertEqual((len(data["questions"]), data["total"], data["question_seconds"]), (1, 3, 60))
		rows = [a.name for a in self.doc().answers]
		self.assertTrue(api.save_answer(self.token, self.session, rows[1], selected=["x"])["skipped"])
		moved = api.next_question(self.token, self.session, first)
		self.assertEqual((moved["position"], moved["questions"][0]["row"]), (1, rows[1]))
		# A repeated request stays where it is, and the first question is closed.
		self.assertEqual(api.next_question(self.token, self.session, first)["position"], 1)
		self.assertTrue(api.save_answer(self.token, self.session, first, selected=["x"])["skipped"])
		self.assertEqual(api.next_question(self.token, self.session, rows[1])["question_seconds"], 300)
		self.assertEqual(api.next_question(self.token, self.session, rows[2])["reason"], "Candidate")

	def test_question_time_is_enforced_by_server(self):
		data = self.begin(one_by_one=1)
		first = data["questions"][0]["row"]
		past = add_to_date(now_datetime(), seconds=-90)
		frappe.db.set_value("Exam Attempt", self.name_, "question_ends_on", past)
		self.assertTrue(api.save_answer(self.token, self.session, first, selected=["x"])["skipped"])
		# 90 seconds late: question 2 (60 seconds) has gone by as well.
		self.assertEqual(self.doc().current_question, 2)
		frappe.db.set_value("Exam Attempt", self.name_, "question_ends_on", past)
		self.assertEqual(api.log_event(self.token, self.session, "noise")["reason"], "Time over")

	def test_extra_time_and_crash(self):
		self.use(one_by_one=1, shuffle_questions=0)
		applicant = self.apply("SQL")
		attempt = frappe.get_doc(
			{"doctype": "Exam Attempt", "job_applicant": applicant.name, "exam": self.exam.name, "extra_minutes": 15}
		).insert()
		token = attempts.renew_link(attempt.name)["link"].split("#")[1]
		self.assertEqual(api.start(token, photo(), consent=1)["question_seconds"], 90)
		before = get_datetime(frappe.db.get_value("Exam Attempt", attempt.name, "question_ends_on"))
		attempts.allow_resume(attempt.name, 5)
		after = get_datetime(frappe.db.get_value("Exam Attempt", attempt.name, "question_ends_on"))
		self.assertEqual((after - before).total_seconds(), 300)
		self.assertEqual(api.start(token, photo(), consent=1)["position"], 0)

	def test_times_must_fit(self):
		for bad in ({"duration_minutes": 5}, {"choice_seconds": 5}):
			self.exam.reload()
			with self.assertRaises(frappe.ValidationError):
				self.use(one_by_one=1, **bad)

	def test_screen_is_needed_and_kept_apart(self):
		self.use(record_screen=1)
		_a, name, token = self.invited()
		self.assertIn("whole screen", api.get_info(token)["consent_text"])
		with self.assertRaises(frappe.ValidationError):
			api.start(token, photo(), consent=1)
		session = api.start(token, photo(), consent=1, screen=photo())["session"]
		api.snapshot(token, session, photo(), kind="screen")
		kinds = frappe.get_all("Exam Proctor Event", {"exam_attempt": name, "snapshot": ("is", "set")}, pluck="event_type")
		self.assertEqual(sorted(kinds), ["screen", "snapshot"])
		self.assertEqual(api.log_event(token, session, "screen_lost")["violations"], 1)
		private = frappe.get_all("File", {"attached_to_doctype": "Exam Proctor Event"}, pluck="is_private")
		self.assertTrue(all(private))

	def test_rules_are_fixed_at_start_and_off_by_default(self):
		self.begin()
		info = api.get_info(self.token)
		self.assertFalse(any(info["rules"].values()))
		self.assertEqual((info["email"], "whole screen" in info["consent_text"]), ("", False))
		frappe.set_user("Administrator")
		self.use(one_by_one=1, record_screen=1)
		frappe.set_user("Guest")
		self.assertFalse(any(api.get_info(self.token)["rules"].values()))
		# An exam started before this version has no rules stored, and must keep working.
		sheet = json.loads(self.doc().paper_json)
		del sheet["rules"]
		frappe.db.set_value("Exam Attempt", self.name_, "paper_json", json.dumps(sheet))
		self.assertTrue(api.submit(self.token, self.session)["closed"])


del _Case
