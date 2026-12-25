"""Sync `OAN Messaging Settings` into the DB from environment variables on deploy."""

from __future__ import annotations

import json
import os

import frappe
from frappe import _

SETTINGS_DOCTYPE = "OAN Messaging Settings"
SETTINGS_ENV = "OAN_MESSAGING_SETTINGS"
#: Desk access, and write on `OAN Messaging Settings` except its endpoint URLs.
INTEGRATION_ADMIN_ROLE = "OAN Integration Admin"
#: Secrets come from their own variables, so they can be read from a Secret and not from the JSON.
SECRET_ENVS = {
	"client_secret": "OAN_MESSAGING_CLIENT_SECRET",
	"client_key": "OAN_MESSAGING_CLIENT_KEY",
	"callback_secret": "OAN_MESSAGING_CALLBACK_SECRET",
	"telegram_bot_token": "OAN_MESSAGING_TELEGRAM_BOT_TOKEN",
}


def sync_integration_admin():
	"""Create the user that holds only the integration admin role, from $OAN_MESSAGING_ADMIN_EMAIL and
	$OAN_MESSAGING_ADMIN_PASSWORD.

	Skipped when either is empty. An existing user keeps its password, so a password changed in the
	Desk survives an upgrade. An account that holds any other role is left alone.
	"""
	email = (os.environ.get("OAN_MESSAGING_ADMIN_EMAIL") or "").strip().lower()
	password = os.environ.get("OAN_MESSAGING_ADMIN_PASSWORD")
	if not email or not password:
		frappe.logger("oan_messaging_service").info(
			"Integration admin user: no email and password given, skipped"
		)
		return
	if not frappe.db.exists("User", email):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Integration Admin",
				"send_welcome_email": 0,
				"new_password": password,
				"roles": [{"role": INTEGRATION_ADMIN_ROLE}],
			}
		)
		user.insert(ignore_permissions=True)
		frappe.logger("oan_messaging_service").info(f"Integration admin user {email} created")
		return
	roles = set(frappe.get_all("Has Role", {"parent": email, "parenttype": "User"}, pluck="role"))
	if email in ("administrator", "guest") or roles - {INTEGRATION_ADMIN_ROLE}:
		frappe.logger("oan_messaging_service").info(
			f"Integration admin user: {email} already holds other roles, left unchanged"
		)
	elif not roles:
		frappe.get_doc("User", email).add_roles(INTEGRATION_ADMIN_ROLE)


def sync_settings() -> None:
	"""Set `OAN Messaging Settings` from $OAN_MESSAGING_SETTINGS (a JSON map) and the secret variables.

	The secrets are $OAN_MESSAGING_CLIENT_SECRET, $OAN_MESSAGING_CLIENT_KEY, $OAN_MESSAGING_CALLBACK_SECRET and
	$OAN_MESSAGING_TELEGRAM_BOT_TOKEN. Empty values are
	skipped, so a field left out or a missing secret keeps what the DB has.
	"""
	sync_integration_admin()
	values = {
		fieldname: value
		for fieldname, value in json.loads(os.environ.get(SETTINGS_ENV) or "{}").items()
		if value not in (None, "")
	}
	for fieldname, variable in SECRET_ENVS.items():
		if os.environ.get(variable):
			values[fieldname] = os.environ[variable]
	if not values:
		return
	meta = frappe.get_meta(SETTINGS_DOCTYPE)
	unknown = sorted(fieldname for fieldname in values if not meta.has_field(fieldname))
	if unknown:
		frappe.throw(_("{0} has no field {1}.").format(SETTINGS_DOCTYPE, ", ".join(unknown)))
	doc = frappe.get_single(SETTINGS_DOCTYPE)
	doc.update(values)
	doc.save(ignore_permissions=True)
	frappe.logger("oan_messaging_service").info(f"{SETTINGS_DOCTYPE}: {', '.join(sorted(values))} written")
