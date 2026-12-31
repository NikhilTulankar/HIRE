import frappe
from frappe import _
from frappe.model.document import Document

from hire import emails


class HIRESettings(Document):
	def validate(self):
		for field, text in emails.DEFAULTS.items():
			if not self.get(field):
				self.set(field, text)
		for kind in emails.FIELDS:
			emails.check(kind, self.get(f"{kind}_subject"), self.get(f"{kind}_message"))
		if self.sender_account and not frappe.db.get_value("Email Account", self.sender_account, "enable_outgoing"):
			frappe.throw(_("Email Account {0} cannot send email. Turn on Enable Outgoing first.").format(self.sender_account))
