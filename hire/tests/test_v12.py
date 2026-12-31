import io
import json
from unittest.mock import patch

import frappe
import openpyxl
from frappe.tests.utils import FrappeTestCase

from hire import api, attempts, dashboard, importer, papers, runner
from hire.tests.test_hiring import TestFlow, ensure, photo


def fake_piston(method, action, payload=None, **kwargs):
	"""Stands in for the server: the 'code' says how to turn input into output."""
	code, stdin = payload["files"][0]["content"], payload["stdin"]
	if "crash" in code:
		return {"run": {"stdout": "", "stderr": "Boom", "code": 1, "signal": None}}
	if "loop" in code:
		return {"run": {"stdout": "", "stderr": "", "code": None, "signal": "SIGKILL"}}
	if "typo" in code:
		return {"compile": {"stderr": "expected ;", "code": 1}, "run": {}}
	numbers = [int(n) for n in stdin.split()]
	return {"run": {"stdout": f"{max(numbers) if 'max' in code else numbers[0]} \n\n", "stderr": "", "code": 0}}


def down(*args, **kwargs):
	raise runner.RunnerError("no answer")


class Base(TestFlow):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("HIRE Settings", "runner_url", "http://runner.invalid:2000")
		frappe.clear_document_cache("HIRE Settings", "HIRE Settings")

	def coding(self, **values):
		return self.question(
			"Coding",
			[],
			skill="Python",
			languages=[{"language": "Python", "model_solution": "max"}, {"language": "Java"}],
			test_cases=[
				{"test_input": "4 9 7", "expected_output": "9", "is_sample": 1, "marks": 1},
				{"test_input": "5 1", "expected_output": "5", "marks": 1},
				{"test_input": "1 88", "expected_output": "88", "marks": 2},
			],
			**values,
		)

	def use(self, **values):
		self.exam.update(values)
		self.exam.save()


# TestFlow's own tests run from test_hiring; only the helpers are wanted here.
for name in [n for n in dir(TestFlow) if n.startswith("test_")]:
	setattr(Base, name, None)


class TestRandomPapers(Base):
	def bank(self, n, **values):
		return [self.question("Single Choice", [("a", 1), ("b", 0)], skill="Python", **values) for _ in range(n)]

	def test_pick_counts_marks_and_no_repeats(self):
		skill = ensure("Skill", "HA Random", skill_name="HA Random")
		for q in self.bank(6, difficulty="Hard"):
			frappe.db.set_value("Exam Question", q, "skill", skill)
		sets = [{"skill": skill, "question_type": "Single Choice", "difficulty": "Hard", "pick": 3, "marks": 4}]
		self.use(question_selection=papers.RANDOM, questions=[{"question": self.multi}], question_sets=sets)
		self.assertEqual((self.exam.questions_per_paper, self.exam.total_marks), (4, 14))
		self.assertEqual((self.exam.question_sets[0].available, self.exam.question_sets[0].bank_check), (6, "Small bank"))
		seen = set()
		for _i in range(40):
			got = papers.pick_questions(self.exam)
			self.assertEqual((len({q for q, _m in got}), sum(m for _q, m in got)), (4, 14))
			seen.add(frozenset(q for q, _m in got))
		self.assertGreater(len(seen), 1)

		_applicant, name, token = self.invited()
		self.assertEqual(api.get_info(token)["questions"], 4)
		self.assertEqual(len(api.start(token, photo(), consent=1)["questions"]), 4)

	def test_bad_sets_are_refused(self):
		one = {"skill": "Python", "question_type": "Single Choice", "difficulty": "Hard", "pick": 1, "marks": 1}
		self.bank(3, difficulty="Hard")
		for sets in ([], [one, {**one, "difficulty": ""}], [{**one, "pick": 5000}], [{**one, "marks": 0}]):
			self.exam.reload()
			with self.assertRaises(frappe.ValidationError):
				self.use(question_selection=papers.RANDOM, question_sets=sets)


class TestCoding(Base):
	def start(self, **values):
		self.q = self.coding()
		self.use(questions=[{"question": self.q, "marks": 8}], **values)
		_applicant, self.name_, self.token = self.invited()
		data = api.start(self.token, photo(), consent=1)
		self.session, self.row = data["session"], data["questions"][0]["row"]
		return data

	def result(self):
		return frappe.get_doc("Exam Attempt", self.name_)

	def test_question_rules(self):
		doc = frappe.get_doc("Exam Question", self.coding())
		self.assertEqual(doc.marks, 4)
		self.assertEqual(doc.languages[1].starter_code, runner.STARTERS["Java"])
		for row in doc.test_cases:
			row.is_sample = 0
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_exam_needs_runner(self):
		q = self.coding()
		frappe.db.set_single_value("HIRE Settings", "runner_url", "")
		with self.assertRaises(frappe.ValidationError):
			self.use(questions=[{"question": q}])

	def test_hidden_tests_stay_hidden_and_marks_scale(self):
		data = self.start()
		sent = json.dumps(data)
		self.assertNotIn("1 88", sent)
		self.assertNotIn("model_solution", sent)
		with patch("hire.runner._call", fake_piston):
			got = api.run_code(self.token, self.session, self.row, "Python", "first")
			self.assertEqual([r["passed"] for r in got["results"]], [False])
			with self.assertRaises(frappe.ValidationError):
				api.run_code(self.token, self.session, self.row, "Python", "first")
			api.submit(self.token, self.session)
		doc = self.result()
		# Only the 1-mark test of 4 passes, and the question is worth 8 here.
		self.assertEqual((doc.status, doc.obtained_marks, doc.result), ("Completed", 2, "Fail"))
		self.assertEqual(len(json.loads(doc.answers[0].code_results)), 3)

	def test_runner_down_goes_to_hr_and_can_be_retried(self):
		self.start()
		api.save_answer(self.token, self.session, self.row, text="max", language="Python")
		with patch("hire.runner._call", down):
			self.assertTrue(api.run_code(self.token, self.session, self.row, "Python", "max")["unavailable"])
			api.submit(self.token, self.session)
		doc = self.result()
		self.assertEqual((doc.status, doc.result or ""), ("Pending Review", ""))
		self.assertTrue(doc.marking_note)
		frappe.set_user("Administrator")
		with patch("hire.runner._call", fake_piston):
			attempts.mark_code_again(self.name_)
		self.assertEqual((self.result().status, self.result().percentage), ("Completed", 100))

	def test_language_must_be_allowed_and_starter_is_not_an_answer(self):
		self.start()
		with self.assertRaises(frappe.ValidationError):
			api.save_answer(self.token, self.session, self.row, text="x", language="C++")
		api.save_answer(self.token, self.session, self.row, text=runner.STARTERS["Python"], language="Python")
		self.assertFalse(self.result().answers[0].answered)

	def test_addresses(self):
		hosted = "https://api.example.com/api/v2/piston"
		self.assertEqual(runner.address("http://10.0.0.5:2000/", "execute"), "http://10.0.0.5:2000/api/v2/execute")
		self.assertEqual(runner.address(hosted + "/", "execute"), hosted + "/execute")

	def test_busy_service_is_retried_then_reported(self):
		class Reply:
			headers = {"Retry-After": "1"}

			def __init__(self, status):
				self.status_code = status

			def json(self):
				return {"message": "slow down"} if self.status_code == 429 else {"run": {"stdout": "1", "code": 0}}

		tests = [{"input": "", "expected": "1"}]
		with patch("hire.runner.time.sleep"), patch("hire.runner.requests.request") as send:
			send.side_effect = [Reply(429), Reply(429), Reply(200)]
			self.assertTrue(runner.run_tests("Python", "x", tests, 2, 128, patience=2)[0]["passed"])
			send.side_effect = [Reply(429), Reply(429)]
			with self.assertRaises(runner.RunnerError):
				runner.run_tests("Python", "x", tests, 2, 128)

	def test_failures_are_explained(self):
		tests = [{"input": "1", "expected": "1"}]
		with patch("hire.runner._call", fake_piston):
			for code, words in (("crash", "Boom"), ("loop", "too long"), ("typo", "expected ;")):
				got = runner.run_tests("Python", code, tests, 2, 128)[0]
				self.assertFalse(got["passed"])
				self.assertIn(words, got["error"])
			self.assertTrue(runner.run_tests("Python", "ok", tests, 2, 128)[0]["passed"])


class TestImport(Base):
	def upload(self, *rows, header=None):
		book = openpyxl.Workbook()
		book.active.append(header or importer.COLUMNS)
		for r in rows:
			book.active.append(r)
		for cell in (c for line in book.active.iter_rows() for c in line if c.data_type == "f"):
			cell.data_type = "s"
		out = io.BytesIO()
		book.save(out)
		return (
			frappe.get_doc(
				{"doctype": "File", "file_name": f"q{frappe.generate_hash(length=5)}.xlsx", "is_private": 1, "content": out.getvalue()}
			)
			.insert()
			.file_url
		)

	def row(self, text, kind="Single Choice", skill="python", correct="A", marks=1, level="Easy", options=("def", "func")):
		return [kind, skill, level, "", text, *options, *[None] * (6 - len(options)), correct, marks, None, None, None, None]

	def test_problems_and_import(self):
		t = frappe.generate_hash(length=8)
		url = self.upload(
			self.row(f"{t} is a < b & c?"),
			self.row(f"{t} two", correct=""),
			self.row(f"{t} three", skill="Pyhton"),
			self.row(f"{t}  IS a < b & c?"),
			self.row(f"{t} five", correct="D"),
			self.row(f"{t} six", kind="Multiple Choice", correct="a, b", options=(3, 3.5)),
			self.row(f"{t} seven", kind="Descriptive", options=(), correct="", marks="many"),
			self.row(f"{t} eight", correct="A B"),
			[None] * 17,
			self.row(f"{t} nine", kind="Coding"),
		)
		got = {r["row"]: r["problems"] for r in importer.preview(url)}
		self.assertEqual([n for n, p in got.items() if not p], [2, 7])
		self.assertEqual(got[5], ["Same as row 2"])
		self.assertEqual({n: len(p) for n, p in got.items() if p}, {3: 1, 4: 1, 5: 1, 6: 1, 8: 1, 9: 1, 11: 1})
		before = frappe.db.count("Exam Question")
		self.assertEqual(importer.import_rows(url), 2)
		self.assertEqual(frappe.db.count("Exam Question"), before + 2)
		saved = frappe.get_doc("Exam Question", {"title": f"{t} six"})
		self.assertEqual([(o.option_text, o.is_correct) for o in saved.options], [("3", 1), ("3.5", 1)])
		again = importer.preview(self.upload(self.row(f"{t} is a < b & c?")))
		self.assertIn("Already in the question bank", again[0]["problems"][0])

	def test_template_is_valid_and_formulas_are_text(self):
		importer.template()
		sheet = openpyxl.load_workbook(io.BytesIO(frappe.response["filecontent"])).active
		rows = [list(r) for r in sheet.iter_rows(min_row=2, values_only=True)]
		self.assertFalse([p for r in importer.preview(self.upload(*rows)) for p in r["problems"] if "Already" not in p])
		importer.rows_to_fix(self.upload(self.row("x", skill="=1+1")))
		cell = openpyxl.load_workbook(io.BytesIO(frappe.response["filecontent"])).active["B2"]
		self.assertEqual(cell.data_type, "s")

	def test_wrong_file_and_guest(self):
		with self.assertRaises(frappe.ValidationError):
			importer.preview(self.upload(header=["Name"]))
		url = self.upload(self.row("guest"))
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			importer.preview(url)


class TestDashboard(Base):
	def test_counts(self):
		self.use(descriptive_marking="Automatic from keywords", questions=[{"question": self.single}])
		for i in range(6):
			_a, name, token = self.invited()
			data = api.start(token, photo(), consent=1)
			label = "four" if i < 2 else "five"
			option = frappe.db.get_value("Exam Question Option", {"parent": self.single, "option_text": label})
			api.save_answer(token, data["session"], data["questions"][0]["row"], selected=[option])
			api.submit(token, data["session"])
			frappe.set_user("Administrator")
		hired = self.apply("SQL")
		frappe.db.set_value("Job Applicant", hired.name, "status", "Accepted")
		got = dashboard.get_data(self.opening.name, 30)
		self.assertEqual(got["stages"], {"applied": 7, "shortlisted": 6, "taken": 6, "passed": 2, "hired": 1})
		self.assertEqual((got["marked"], got["passed"], got["average"], got["pass_mark"]), (6, 2, 33.3, 50))
		self.assertEqual((got["bins"][0], got["bins"][9], sum(got["bins"])), (4, 2, 6))
		self.assertEqual([(q["question"], q["wrong"], q["answers"]) for q in got["hardest"]], [(self.single, 67, 6)])
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			dashboard.get_data()


del Base, TestFlow, FrappeTestCase
