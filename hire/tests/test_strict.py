import json

import frappe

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
		self.assertEqual((len(data["questions"]), data["total"]), (1, 3))
		rows = [a.name for a in self.doc().answers]
		self.assertTrue(api.save_answer(self.token, self.session, rows[1], selected=["x"])["skipped"])
		moved = api.next_question(self.token, self.session, first)
		self.assertEqual((moved["position"], moved["questions"][0]["row"]), (1, rows[1]))
		# A repeated request stays where it is, and the first question is closed.
		self.assertEqual(api.next_question(self.token, self.session, first)["position"], 1)
		self.assertTrue(api.save_answer(self.token, self.session, first, selected=["x"])["skipped"])
		frappe.set_user("Administrator")
		attempts.allow_resume(self.name_, 5)
		frappe.set_user("Guest")
		resumed = api.start(self.token, photo(), consent=1)
		self.assertEqual(resumed["position"], 1)
		self.session = resumed["session"]
		self.assertEqual(api.next_question(self.token, self.session, rows[1])["position"], 2)
		self.assertEqual(api.next_question(self.token, self.session, rows[2])["reason"], "Candidate")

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
		self.assertNotIn("whole screen", info["consent_text"])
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
