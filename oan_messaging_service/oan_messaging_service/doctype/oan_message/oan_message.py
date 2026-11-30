import frappe
from frappe.model.document import Document


class OANMessage(Document):
	def on_trash(self):
		frappe.throw(frappe._("OAN Message rows are an audit trail and cannot be deleted."))
