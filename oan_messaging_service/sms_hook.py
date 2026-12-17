"""Frappe ``send_sms`` hook: route Frappe's own SMS sender through the 8028 gateway.

**Explicit calls are the preferred integration.** New SMS features call
``oan_messaging_service.api.queue_sms``. This hook exists so that modules which already send
through Frappe's built-in sender (``frappe.core.doctype.sms_settings.sms_settings._send_sms``),
for example OTP senders, can switch without rewriting their send path.

It is **opt-in per module**: installing the app registers nothing. A module turns it on with
one line in its own ``hooks.py``::

    send_sms = "oan_messaging_service.sms_hook.send_sms"

Frappe then calls this function, with the same arguments, instead of its HTTP gateway. A
``send_sms`` hook applies to the whole site once any app registers it.

Compared with ``queue_sms``:

* It sends **at once**, inside the caller's request or job, and stores nothing, so it is safe
  for OTP text. A list of recipients goes to 8028 in one request. There is no retry: 8028 has no idempotency key, so a send that may have
  reached it is not repeated; a later resend by the caller is a new message.
* It **raises** on every failure (gateway not configured, invalid text or number, refusal,
  no answer), so a caller that treats an exception as "not sent" fails closed.
* Success means **queued at 8028**, not delivered.
* It writes one **SMS Log** row per accepted recipient, marked ``Confidential``, with the
  masked number, no text, the 8028 message id (so the delivery callback can update it), the
  ``pushdatetime`` sent and the response time.
  The same function is exposed as ``oan_messaging_service.api.send_confidential_sms``.
"""

from __future__ import annotations

import json

import frappe

from .gateways import sms8028
from .outbox import SMS_LOG, enabled, mask_recipient, settings
from .sms import clean_mobile, fits_one_sms, is_recipient_allowed

SENDER = "8028"


class SmsNotSent(Exception):
	"""The SMS was not queued at 8028. Never contains a number or the text."""


def send_sms(
	receiver_list: str | list[str],
	msg: str,
	sender_name: str = "",
	success_msg: bool = True,
) -> None:
	"""Frappe ``send_sms`` hook. Same signature as Frappe's ``_send_sms``.

	Raises ``SmsNotSent`` unless 8028 queued the message for every recipient.
	"""
	if isinstance(receiver_list, str):  # a JSON list, or one number
		try:
			parsed = json.loads(receiver_list)
		except ValueError:
			parsed = receiver_list
		receiver_list = parsed if isinstance(parsed, list) else [parsed]
	recipients = [str(r).strip() for r in receiver_list or [] if r is not None and str(r).strip()]
	if not recipients:
		raise SmsNotSent("no recipient")
	text = frappe.safe_decode(msg or "")
	if not enabled():
		raise SmsNotSent("the 8028 gateway is not enabled or not configured on this site")
	if not text.strip() or not fits_one_sms(text):
		raise SmsNotSent("SMS text is empty or does not fit one SMS part")

	cfg = settings()
	accepted: list[tuple[str, sms8028.Result]] = []
	failures: list[str] = []
	valid: dict[str, str] = {}  # E.164 -> recipient as given; a repeated number is sent once
	for recipient in recipients:
		phone = clean_mobile(recipient)
		if phone is None:
			failure = "invalid_recipient"
		elif not is_recipient_allowed(phone, cfg):
			failure = "recipient_not_allowed"
		else:
			valid.setdefault(phone, recipient)
			continue
		failures.append(failure)
		# Status and failure code only: never a number, the text or a credential.
		_log(f"SMS through the send_sms hook not sent: {failure}")
	# One request for every valid number: 8028 answers each with its own sms_id.
	for recipient, result in zip(valid.values(), sms8028.send_batch(cfg, list(valid), text), strict=True):
		if result.outcome == "sent":
			accepted.append((recipient, result))
			continue
		failure = result.failure_code or result.outcome
		failures.append(failure)
		_log(f"SMS through the send_sms hook not sent: {failure}")

	for recipient, result in accepted:
		_write_sms_log(sender_name, recipient, result)
	if failures:
		raise SmsNotSent(
			f"8028 did not queue {len(failures)} of {len(recipients)} SMS ({', '.join(sorted(set(failures)))})"
		)
	if success_msg:
		frappe.msgprint(frappe._("SMS accepted for sending"))


def _write_sms_log(sender_name: str, recipient: str, result: sms8028.Result) -> None:
	"""The audit row of one accepted SMS. No text, masked number."""
	try:
		masked = mask_recipient(recipient)
		frappe.get_doc(
			{
				"doctype": SMS_LOG,
				"sender_name": sender_name or SENDER,
				"sent_on": frappe.utils.nowdate(),
				"message": "[not stored: confidential]",
				"no_of_requested_sms": 1,
				"requested_numbers": masked,
				"no_of_sent_sms": 1,
				"sent_to": masked,
				"oan_status": "Sent",
				"oan_confidential": 1,
				"oan_provider_message_id": result.provider_message_id,
				"oan_provider_status": result.status,
				"oan_push_datetime": result.pushed_at,
				"oan_response_ms": result.response_ms,
			}
		).insert(ignore_permissions=True)
	except Exception as exc:  # the SMS is already queued; the log is only evidence
		_log(f"SMS Log not written for an SMS queued at 8028: {type(exc).__name__}")


def _log(message: str) -> None:
	try:
		frappe.log_error(message, "OAN Messaging")
	except Exception:  # logging must not raise
		pass


__all__ = ["SmsNotSent", "send_sms"]
