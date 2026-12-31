import base64
import io
import json

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime

from hire import api, attempts
from hire.screening import evaluate, extract_text, skill_in_text


def photo(shade=140):
	from PIL import Image

	out = io.BytesIO()
	Image.new("RGB", (320, 240), (shade, shade, shade)).save(out, "JPEG")
	return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def ensure(doctype, key, **values):
	if not frappe.db.exists(doctype, key):
		frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
	return key


class TestScoring(FrappeTestCase):
	def test_term_matching(self):
		for term, text, expected in [
			("Java", "JavaScript only", False),
			("Java", "Java, Spring.", True),
			("C++", "worked in C++ daily", True),
			("C", "worked in C++ daily", False),
			("C#", "C#/.NET", True),
			(".NET", "C#/.NET", True),
			("Node.js", "node.js.", True),
			("Node", "Node.js", False),
			("Go", "ready to go", False),
			("Go", "Go and Rust", True),
			("Machine Learning", "machine\nlearning", True),
			("Python", "\u2022Python", True),
			("Python", "-Python", True),
		]:
			self.assertEqual(skill_in_text(term, text), expected, (term, text))

	def test_weights_must_haves_and_unreadable(self):
		criteria = {
			"skills": [{"skill": "Python", "weight": 3, "mandatory": 1}, {"skill": "SQL", "weight": 1}],
			"weight_skills": 50,
			"min_experience": 4,
			"weight_experience": 50,
			"threshold": 60,
		}
		got = evaluate(criteria, {"skills_text": "python", "experience": 2})
		self.assertEqual((got["score"], got["status"]), (62.5, "Shortlisted"))
		got = evaluate(criteria, {"skills_text": "SQL", "experience": 40})
		self.assertEqual((got["score"], got["status"]), (62.5, "Below Criteria"))
		self.assertEqual(evaluate(criteria, {"experience": 9})["status"], "Needs Review")
		got = evaluate({**criteria, "enforce": 1}, {"skills_text": "python, sql", "experience": 3})
		self.assertEqual(got["status"], "Below Criteria")

	def test_odd_resume_files(self):
		self.assertEqual(extract_text(b"\xff\xd8\xff\x00"), "")
		self.assertIn("Python", extract_text(b"I know Python"))


class TestFlow(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		ensure("Warehouse Type", "Transit", name="Transit")
		company = frappe.db.get_value("Company", {}) or ensure(
			"Company", "HA Test Co", company_name="HA Test Co", default_currency="INR", country="Kenya", abbr="HTC"
		)
		for skill in ("Python", "SQL"):
			ensure("Skill", skill, skill_name=skill)
		ensure("Designation", "HA Developer", designation_name="HA Developer")
		self.single = self.question("Single Choice", [("four", 1), ("five", 0)], marks=2, negative_marks=1)
		self.multi = self.question("Multiple Choice", [("a", 1), ("b", 1), ("c", 0)], marks=2)
		self.written = self.question("Descriptive", [], marks=4, keywords="index | indexing\nprimary key", word_limit=10)
		self.exam = frappe.get_doc(
			{
				"doctype": "Exam",
				"title": "HA " + frappe.generate_hash(length=6),
				"duration_minutes": 30,
				"pass_percentage": 50,
				"max_violations": 1,
				"questions": [{"question": q} for q in (self.single, self.multi, self.written)],
			}
		).insert()
		self.opening = frappe.get_doc(
			{
				"doctype": "Job Opening",
				"job_title": "HA Dev " + frappe.generate_hash(length=6),
				"designation": "HA Developer",
				"company": company,
				"status": "Open",
				"ha_enabled": 1,
				"ha_threshold": 60,
				"ha_exam": self.exam.name,
				"ha_auto_invite": 1,
				"ha_skills": [{"skill": "Python", "weight": 1, "mandatory": 1}, {"skill": "SQL", "weight": 1}],
			}
		).insert()

	def tearDown(self):
		frappe.set_user("Administrator")

	def question(self, kind, options, **values):
		return (
			frappe.get_doc(
				{
					"doctype": "Exam Question",
					"question_type": kind,
					"title": kind,
					"question": "<p>Q</p>",
					"options": [{"option_text": t, "is_correct": c} for t, c in options],
					**values,
				}
			)
			.insert()
			.name
		)

	def apply(self, skills="Python, SQL"):
		return frappe.get_doc(
			{
				"doctype": "Job Applicant",
				"applicant_name": "Asha <b>K</b>",
				"email_id": f"{frappe.generate_hash(length=8)}@example.com",
				"job_title": self.opening.name,
				"ha_skills_text": skills,
			}
		).insert()

	def invited(self):
		"""An attempt with a link we know."""
		applicant = self.apply()
		name = frappe.db.get_value("Exam Attempt", {"job_applicant": applicant.name})
		token = attempts.renew_link(name)["link"].split("#")[1]
		frappe.set_user("Guest")
		return applicant, name, token

	def answer_all(self, name, token, session, text="Use indexing on <script>x</script> primary key"):
		def pick(q, *labels):
			ids = {o.option_text: o.name for o in frappe.get_all("Exam Question Option", {"parent": q}, ["name", "option_text"])}
			return [ids[x] for x in labels]

		rows = dict(frappe.get_all("Exam Attempt Answer", {"parent": name}, ["question", "name"], as_list=True))
		api.save_answer(token, session, rows[self.single], selected=pick(self.single, "four"))
		api.save_answer(token, session, rows[self.multi], selected=pick(self.multi, "a", "b"))
		api.save_answer(token, session, rows[self.written], text=text)
		return rows

	def test_sorting_and_auto_invite(self):
		good, poor = self.apply(), self.apply("SQL")
		self.assertEqual(frappe.db.get_value("Job Applicant", good.name, ["ha_score", "ha_status"]), (100, "Shortlisted"))
		self.assertEqual(frappe.db.get_value("Job Applicant", poor.name, "ha_status"), "Below Criteria")
		self.assertEqual(frappe.db.count("Exam Attempt", {"job_applicant": good.name}), 1)
		self.assertFalse(frappe.db.exists("Exam Attempt", {"job_applicant": poor.name}))
		poor.reload()
		poor.ha_decision = "Shortlist"
		poor.save()
		self.assertTrue(frappe.db.exists("Exam Attempt", {"job_applicant": poor.name}))
		self.assertEqual(frappe.get_meta("Job Applicant").sort_field, "ha_score")

	def test_start_needs_consent_and_camera(self):
		_applicant, name, token = self.invited()
		for args in ({"photo": photo()}, {"photo": "", "consent": 1}, {"photo": photo(0), "consent": 1}):
			with self.assertRaises(frappe.ValidationError):
				api.start(token, **args)
		self.assertEqual(frappe.db.get_value("Exam Attempt", name, "status"), "Invited")
		with self.assertRaises(frappe.PermissionError):
			api.get_info("wrong")

	def test_full_exam_with_review(self):
		applicant, name, token = self.invited()
		data = api.start(token, photo(), consent=1)
		sent = json.dumps(data)
		for secret in ("correct", "keywords", "model_answer"):
			self.assertNotIn(secret, sent)
		with self.assertRaises(frappe.PermissionError):
			api.start(token, photo(), consent=1)
		with self.assertRaises(frappe.PermissionError):
			api.save_answer(token, "other", data["questions"][0]["row"])
		rows = self.answer_all(name, token, data["session"])
		with self.assertRaises(frappe.ValidationError):
			api.save_answer(token, data["session"], rows[self.written], text="word " * 11)
		self.assertTrue(api.submit(token, data["session"])["closed"])
		self.assertTrue(api.save_answer(token, data["session"], rows[self.single], selected=[])["closed"])

		frappe.set_user("Administrator")
		doc = frappe.get_doc("Exam Attempt", name)
		self.assertEqual((doc.status, doc.result or "", doc.obtained_marks), ("Pending Review", "", 8))
		row = next(r for r in doc.answers if r.question == self.written)
		self.assertIn("<script>x</script>", row.answer_text)
		row.awarded_marks = 1
		doc.percentage = 99
		doc.answers[0].auto_marks = 77
		doc.save()
		attempts.finalise(name)
		doc.reload()
		self.assertEqual((doc.status, doc.percentage, doc.result), ("Completed", 62.5, "Pass"))
		self.assertNotEqual(doc.answers[0].auto_marks, 77)
		self.assertEqual(frappe.db.get_value("Job Applicant", applicant.name, "ha_exam_result"), "Pass")
		row = next(r for r in doc.answers if r.question == self.written)
		row.awarded_marks = 5
		with self.assertRaises(frappe.ValidationError):
			doc.save()

		photos = frappe.get_all("File", {"attached_to_doctype": "Exam Proctor Event"}, ["is_private"])
		self.assertTrue(photos and all(p.is_private for p in photos))
		frappe.delete_doc("Job Applicant", applicant.name)
		self.assertFalse(frappe.db.exists("Exam Attempt", name))
		self.assertFalse(frappe.db.exists("Exam Proctor Event", {"exam_attempt": name}))

	def test_automatic_result_and_negative_marks(self):
		self.exam.descriptive_marking = "Automatic from keywords"
		self.exam.save()
		_applicant, name, token = self.invited()
		data = api.start(token, photo(), consent=1)
		rows = self.answer_all(name, token, data["session"], text="an index")
		wrong = frappe.db.get_value("Exam Question Option", {"parent": self.single, "option_text": "five"})
		api.save_answer(token, data["session"], rows[self.single], selected=[wrong])
		api.submit(token, data["session"])
		doc = frappe.get_doc("Exam Attempt", name)
		self.assertEqual((doc.status, doc.obtained_marks, doc.result), ("Completed", 3, "Fail"))

	def test_violation_limit_submits(self):
		_applicant, name, token = self.invited()
		session = api.start(token, photo(), consent=1)["session"]
		self.assertEqual(api.log_event(token, session, "tab_hidden")["violations"], 1)
		self.assertEqual(api.log_event(token, session, "window_blur")["violations"], 1)
		self.assertEqual(api.log_event(token, session, "right_click")["violations"], 1)
		frappe.db.sql(
			"update `tabExam Proctor Event` set creation=%s where exam_attempt=%s",
			(add_to_date(now_datetime(), minutes=-1), name),
		)
		self.assertEqual(api.log_event(token, session, "fullscreen_exit")["reason"], "Violation limit")

	def test_time_limit_is_enforced_by_server(self):
		_applicant, name, token = self.invited()
		data = api.start(token, photo(), consent=1)
		frappe.db.set_value("Exam Attempt", name, "ends_on", add_to_date(now_datetime(), minutes=-5))
		self.assertEqual(
			api.save_answer(token, data["session"], data["questions"][0]["row"], text="late")["reason"], "Time over"
		)

	def test_resume_after_crash(self):
		_applicant, name, token = self.invited()
		session = api.start(token, photo(), consent=1)["session"]
		self.assertEqual(api.start(token, photo(), consent=1, session=session)["session"], session)
		frappe.set_user("Administrator")
		attempts.allow_resume(name, 5)
		frappe.set_user("Guest")
		self.assertNotEqual(api.start(token, photo(), consent=1)["session"], session)
		with self.assertRaises(frappe.PermissionError):
			api.submit(token, session)

	def test_snapshots_are_purged(self):
		_applicant, name, token = self.invited()
		api.start(token, photo(), consent=1)
		frappe.db.sql(
			"update `tabExam Proctor Event` set creation=%s where exam_attempt=%s",
			(add_to_date(now_datetime(), days=-200), name),
		)
		attempts.purge_snapshots()
		self.assertFalse(frappe.db.exists("Exam Proctor Event", {"exam_attempt": name, "snapshot": ("is", "set")}))

	def test_guest_cannot_use_hr_methods(self):
		_applicant, name, _token = self.invited()
		for fn in (attempts.get_review, attempts.finalise, attempts.renew_link, attempts.cancel):
			with self.assertRaises(frappe.PermissionError):
				fn(name)
