import frappe
from frappe.model.document import Document

from oan_messaging_service.gateways import tls_files


class OANMessagingSettings(Document):
	def validate(self):
		# 8028 is only reached over HTTPS with a client certificate, so the settings insist on it.
		if self.enabled and not (self.base_url or "").startswith("https://"):
			frappe.throw(frappe._("Base URL must start with https://."))
		if self.max_attempts is not None and int(self.max_attempts) < 1:
			frappe.throw(frappe._("Send attempts must be at least 1."))
		# A key that was just typed is in the field; one left alone shows as asterisks.
		key = self.client_key
		if not key or set(key) == {"*"}:
			key = self.get_password("client_key", raise_exception=False)
		cert = self.client_cert
		if cert or key:
			try:
				with tls_files(cert, key, self.ca_cert):
					pass
			except ValueError as exc:
				frappe.throw(frappe._("Client certificate or key: {0}").format(exc))
