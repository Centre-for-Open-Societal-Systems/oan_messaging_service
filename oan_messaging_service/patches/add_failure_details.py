"""Add failure detail fields without changing existing delivery state."""

import frappe


def execute():
	frappe.reload_doc("oan_messaging_service", "doctype", "oan_message", force=True)
