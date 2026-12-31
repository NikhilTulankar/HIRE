app_name = "hire"
app_title = "HIRE"
app_publisher = "Nikhil tulankar"
app_description = "Applicant screening and proctored exams for Frappe HR"
app_email = "tulankarnikhil9@gmail.com"
app_license = "mit"

required_apps = ["erpnext", "hrms"]

after_install = "hire.install.after_install"
after_migrate = "hire.install.after_migrate"
before_uninstall = "hire.install.before_uninstall"

doctype_js = {
	"Job Applicant": "public/js/job_applicant.js",
	"Job Opening": "public/js/job_opening.js",
}

doc_events = {
	"Job Applicant": {
		"validate": "hire.screening.validate_applicant",
		"on_update": "hire.screening.queue_screening",
		"on_trash": "hire.attempts.delete_for_applicant",
	},
	"Job Opening": {"validate": "hire.screening.validate_opening"},
}

scheduler_events = {
	"cron": {"*/5 * * * *": ["hire.attempts.close_overdue"]},
	"daily": ["hire.attempts.purge_snapshots"],
}
