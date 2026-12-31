"""Runs candidates' code on a separate Piston server. Code never runs on this one."""

import frappe
import requests
from frappe import _
from frappe.utils import cint

# Our name: (Piston's name, file name)
LANGUAGES = {
	"Python": ("python", "main.py"),
	"JavaScript": ("javascript", "main.js"),
	"Java": ("java", "Main.java"),
	"C++": ("c++", "main.cpp"),
}
STARTERS = {
	"Python": "import sys\n\ndata = sys.stdin.read().split()\n# Write your code here, then print the answer\n",
	"JavaScript": 'const data = require("fs").readFileSync(0, "utf8").trim().split(/\\s+/);\n// Write your code here, then print the answer with console.log\n',
	"Java": "import java.util.*;\n\npublic class Main {\n    public static void main(String[] args) {\n        Scanner in = new Scanner(System.in);\n        // Write your code here, then print the answer\n    }\n}\n",
	"C++": "#include <iostream>\nusing namespace std;\n\nint main() {\n    // Write your code here, then print the answer\n    return 0;\n}\n",
}
MAX_OUTPUT = 2000


class RunnerError(Exception):
	"""The server could not run the code. Never the candidate's fault."""


def is_configured():
	return bool(frappe.db.get_single_value("HIRE Settings", "runner_url"))


def _call(method, path, payload=None, timeout=30):
	settings = frappe.get_cached_doc("HIRE Settings")
	if not settings.runner_url:
		raise RunnerError("No code runner is set up")
	headers = {}
	key = settings.get_password("runner_key", raise_exception=False)
	if key:
		headers["Authorization"] = key
	try:
		res = requests.request(
			method, settings.runner_url.rstrip("/") + path, json=payload, headers=headers, timeout=(5, timeout)
		)
		data = res.json()
	except (requests.RequestException, ValueError) as e:
		raise RunnerError(f"Code runner did not answer: {type(e).__name__}") from e
	if res.status_code != 200:
		detail = data.get("message") if isinstance(data, dict) else ""
		raise RunnerError(f"Code runner refused the request: {detail or res.status_code}")
	return data


def clean(text):
	"""Trailing spaces and blank lines at the end never decide a mark."""
	return "\n".join(line.rstrip() for line in (text or "").replace("\r\n", "\n").rstrip().split("\n"))


def run_one(language, code, stdin, seconds, memory_mb):
	name, filename = LANGUAGES[language]
	limit = cint(memory_mb) * 1024 * 1024
	if language == "Java":
		limit = -1  # The JVM reserves far more memory than it uses, and would not start.
	data = _call(
		"POST",
		"/api/v2/execute",
		{
			"language": name,
			"version": "*",
			"files": [{"name": filename, "content": code}],
			"stdin": stdin or "",
			"run_timeout": cint(seconds) * 1000,
			"run_memory_limit": limit,
		},
		timeout=cint(seconds) + 20,
	)
	built = data.get("compile") or {}
	if built.get("code") or built.get("signal"):
		return {"output": "", "error": (built.get("stderr") or built.get("output") or _("Could not compile"))[:MAX_OUTPUT]}
	run = data.get("run") or {}
	error = ""
	if run.get("signal"):
		error = _("Stopped: it took too long or used too much memory.")
	elif run.get("code"):
		error = run.get("stderr") or _("The program ended with an error.")
	# Compared in full. Only what is stored and shown is shortened.
	return {"output": run.get("stdout") or "", "error": error[-MAX_OUTPUT:]}


def run_tests(language, code, tests, seconds, memory_mb):
	results = []
	for test in tests:
		got = run_one(language, code, test["input"], seconds, memory_mb)
		results.append(
			{
				"input": test["input"],
				"expected": test["expected"],
				"output": clean(got["output"])[:MAX_OUTPUT],
				"error": got["error"],
				"passed": not got["error"] and clean(got["output"]) == clean(test["expected"]),
			}
		)
	return results


@frappe.whitelist(methods=["POST"])
def test_connection():
	frappe.has_permission("HIRE Settings", "write", throw=True)
	try:
		found = {r["language"] for r in _call("GET", "/api/v2/runtimes")}
	except RunnerError as e:
		frappe.throw(str(e))
	return {name: piston in found for name, (piston, _file) in LANGUAGES.items()}
