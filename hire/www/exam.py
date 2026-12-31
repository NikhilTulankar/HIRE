import frappe

from hire import __version__

no_cache = 1
sitemap = 0


def get_context(context):
	context.csrf_token = frappe.sessions.get_csrf_token()
	context.version = __version__
	context.lang = frappe.local.lang or "en"
	return context
