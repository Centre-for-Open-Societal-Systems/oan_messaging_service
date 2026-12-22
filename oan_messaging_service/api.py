"""Public API of the messaging app.

* ``queue_sms``: the one way to send an SMS, to one number or a list. Queued by default (one
  **SMS Log** row each, never raises; a background job right after commit or the scheduler, like
  Email Queue); with ``confidential=True`` it sends at once, stores no text and raises on failure
  (OTPs, secrets). ``send_confidential_sms`` is the same confidential call.
  ``channel="Telegram"`` queues one message to a chat id the same way (to **OAN Message**).
* ``queue_telegram``: the same as ``queue_sms(channel="Telegram")``, kept for existing callers.
* ``messages_for``: delivery state of every message about one business record.
* ``sms_status``: the 8028 delivery callback (guest endpoint, checked by a shared secret).
"""

from __future__ import annotations

import hmac
import json
import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone, now_datetime, nowdate

from .gateways.sms8028 import EAT
from .outbox import DOCTYPE, SMS_LOG, enabled, settings
from .sms import MAX_PARTS, clean_mobile, fits_sms, is_recipient_allowed

# OTPs are never queued here: the outbox stores the text, and an OTP must not be stored.
# Confidential senders use ``queue_sms(confidential=True)`` (or the ``send_sms`` hook), which
# sends at once and stores nothing.
PURPOSES = frozenset({"transactional", "alert", "broadcast"})
#: ``background``: enqueue a job right after commit. ``scheduler``: leave the row ``Queued`` for
#: the next scheduler tick.
DISPATCH_MODES = frozenset({"background", "scheduler"})
#: Background queues the dispatch job can run on (the worker queues Frappe starts by default).
QUEUES = frozenset({"short", "default", "long"})
CHANNELS = frozenset({"SMS", "Telegram"})
_TELEGRAM_MAX_UNITS = 4096
_SOURCE_REF = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
#: What 8028 reports in its delivery callbacks, as an SMS Log ``oan_status``.
_CALLBACK_STATUS = {"delivered": "Delivered", "rejected": "Failed"}


def _log(message: str) -> None:
	try:
		frappe.log_error(message, "OAN Messaging")
	except Exception:  # logging must not raise either
		pass


def _row(channel: str, recipient: str, text: str, expires_at, fields: dict) -> dict:
	"""The document values of one queued row: an SMS Log for SMS, an OAN Message for Telegram."""
	if channel == "Telegram":
		return {
			"doctype": DOCTYPE,
			"channel": channel,
			"recipient": recipient,
			"text": text,
			"expires_at": expires_at,
			"status": "Queued",
			**fields,
		}
	return {
		"doctype": SMS_LOG,
		"sender_name": "8028",
		"sent_on": nowdate(),
		"message": text,
		"no_of_requested_sms": 1,
		"requested_numbers": recipient,
		"oan_status": "Queued",
		"oan_expires_at": expires_at,
		**{f"oan_{key}": value for key, value in fields.items()},
	}


def _insert(
	channel: str,
	recipient: str,
	text: str,
	expires_at,
	problem: str | None,
	dispatch: str = "background",
	queue: str = "short",
	**fields,
) -> str | None:
	"""Insert one queued row and, unless ``dispatch`` is ``scheduler``, enqueue its dispatch;
	returns its name, or None.

	``problem`` is the caller's validation failure, logged here with the context. Never raises.
	"""
	context = f"{fields.get('reference_doctype')} {fields.get('reference_name')} {fields.get('event')}"
	savepoint = "oan_queue_message"
	try:
		if expires_at is not None:
			expires_at = get_datetime(expires_at)
			if expires_at.tzinfo is not None:
				expires_at = expires_at.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
			if expires_at <= now_datetime():
				problem = problem or "already expired"
		if problem:
			_log(f"{channel} message not queued ({context}): {problem}")
			return None
		doc = frappe.get_doc(_row(channel, recipient, text, expires_at, fields))
		# The reference is informational: it may be a record created in this same
		# transaction, or one a caller deletes later. Never fail the message on it.
		doc.flags.ignore_links = True
		frappe.db.savepoint(savepoint)
		try:
			doc.insert(ignore_permissions=True)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			raise
		if dispatch == "background":
			_enqueue_dispatch(queue)
		return doc.name
	except Exception as exc:  # never break the caller's business action
		_log(f"{channel} message not queued ({context}): {type(exc).__name__}")
		return None


def _purpose_problem(purpose: str, source_reference: str) -> str | None:
	if purpose == "otp":
		return "otp is not queued through the outbox; use the send_sms hook"
	if purpose not in PURPOSES:
		return f"purpose must be one of {sorted(PURPOSES)}"
	if not _SOURCE_REF.fullmatch(source_reference or ""):
		return "source_reference must match [A-Za-z0-9._:-]{1,128}"
	return None


def queue_sms(
	*,
	recipient: str | int | list[str | int] | None,
	text: str,
	purpose: str | None = None,
	source_reference: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	event: str | None = None,
	language: str | None = None,
	expires_at: datetime | None = None,
	dispatch: str = "background",
	queue: str = "short",
	confidential: bool = False,
	channel: str = "SMS",
	reply_markup: dict | None = None,
) -> str | list[str | None] | None:
	"""The one way to send an SMS: to one number or a list, queued or confidential.

	``channel="Telegram"`` queues the same way to a chat id (or a list of them) that has started
	the bot: the text is at most 4096 UTF-16 units, ``reply_markup`` is a Bot API reply markup
	sent as it is, and ``confidential`` does not apply. Telegram never reports delivery, so a
	sent message stays _Sent_. Everything else below holds for both channels.

	**Queued** (default): one SMS Log row per recipient; returns its name, or None (disabled,
	invalid or failed), and for a list one entry per recipient. The text is stored until the
	retention period ends. ``purpose`` and ``source_reference`` are required. ``dispatch`` picks
	how it is sent: ``"background"`` (default) enqueues one background job right after the
	caller's transaction commits, on the worker ``queue`` (``"short"`` by default, or
	``"default"`` / ``"long"``); ``"scheduler"`` leaves the rows ``Queued`` for the next
	scheduler tick (at most a minute later), like Email Queue. The outbox sends rows with the
	same text together, up to ``sms_batch_size`` per request. The text may take up to three SMS
	parts. ``expires_at`` (a datetime, in the site's time zone unless it is timezone-aware)
	drops the message if it cannot be sent by then. Never raises: any failure is logged and the
	caller's business action goes on.

	**Confidential** (``confidential=True``, for OTPs and secrets): sent at once, in the caller's
	own request or job, with no text stored and no retry. Raises ``SmsNotSent`` unless 8028
	queued the message for every recipient, and returns None. Only ``recipient`` and ``text``
	are used.
	"""
	if channel not in CHANNELS:
		_log(f"message not queued ({reference_doctype} {reference_name} {event}): unknown channel")
		return None
	if channel == "Telegram":
		if confidential:
			_log(f"Telegram message not queued ({reference_doctype} {reference_name} {event}): confidential")
			return None
		return _queue_telegram(
			recipient,
			text,
			purpose,
			source_reference,
			reply_markup,
			reference_doctype,
			reference_name,
			event,
			language,
			expires_at,
			dispatch,
			queue,
		)
	if confidential:
		send_confidential_sms(recipient=recipient, text=text)
		return None
	if isinstance(recipient, list | tuple):
		# One dispatch job for the whole list, not one per recipient.
		names = [
			_queue_one(
				r,
				text,
				purpose,
				source_reference,
				reference_doctype,
				reference_name,
				event,
				language,
				expires_at,
				"scheduler" if dispatch == "background" else dispatch,
				queue,
			)
			for r in recipient
		]
		if dispatch == "background" and any(names):
			_enqueue_dispatch(queue)
		return names
	return _queue_one(
		recipient,
		text,
		purpose,
		source_reference,
		reference_doctype,
		reference_name,
		event,
		language,
		expires_at,
		dispatch,
		queue,
	)


def _enqueue_dispatch(queue: str) -> None:
	try:
		frappe.enqueue("oan_messaging_service.outbox.dispatch_queued", queue=queue, enqueue_after_commit=True)
	except Exception as exc:  # the one-minute sweep still dispatches the rows
		_log(f"Message queued but not enqueued: {type(exc).__name__}")


def _queue_one(
	recipient,
	text,
	purpose,
	source_reference,
	reference_doctype,
	reference_name,
	event,
	language,
	expires_at,
	dispatch,
	queue,
) -> str | None:
	"""Queue one SMS; returns the SMS Log name, or None. Never raises."""
	try:
		if not enabled("SMS"):
			return None
		phone = clean_mobile(recipient)
		problem = (
			"recipient is not a valid mobile number"
			if phone is None
			else (
				"recipient is not in allowed_recipients"
				if not is_recipient_allowed(phone, settings())
				else None
			)
			or _purpose_problem(purpose or "", source_reference or "")
			or (f"queue must be one of {sorted(QUEUES)}" if queue not in QUEUES else None)
			or (
				f"dispatch must be one of {sorted(DISPATCH_MODES)}"
				if dispatch not in DISPATCH_MODES
				else None
			)
			or (
				f"text is empty or longer than {MAX_PARTS} SMS parts"
				if not text or not fits_sms(text)
				else None
			)
		)
		return _insert(
			"SMS",
			phone,
			text,
			expires_at,
			problem,
			dispatch,
			queue,
			purpose=purpose,
			source_reference=source_reference,
			reference_doctype=reference_doctype,
			reference_name=reference_name,
			event=event,
			language=language,
		)
	except Exception as exc:  # never break the caller's business action
		_log(f"SMS not queued ({reference_doctype} {reference_name} {event}): {type(exc).__name__}")
		return None


def send_confidential_sms(*, recipient: str | list[str] | None, text: str, sender_name: str = "") -> None:
	"""Send an SMS at once, in the caller's own request or job, and store no text.

	For OTPs and anything else that must not sit in a queue or a table: the SMS Log row has
	no text and a masked number. It is never queued, so there is no retry (8028 has no
	idempotency key; a later resend is a new message). A list goes to 8028 in one request.
	Raises ``SmsNotSent`` unless 8028 queued the message for every recipient. Success means
	queued at 8028, not delivered. ``queue_sms(confidential=True)`` is the same call.
	"""
	from .sms_hook import send_sms

	recipients = [recipient] if isinstance(recipient, str) else list(recipient or [])
	send_sms(recipients, text, sender_name, success_msg=False)


def queue_telegram(
	*,
	chat_id: int | str | None,
	text: str,
	purpose: str,
	source_reference: str,
	reply_markup: dict | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	event: str | None = None,
	language: str | None = None,
	expires_at: datetime | None = None,
	dispatch: str = "background",
	queue: str = "short",
) -> str | None:
	"""``queue_sms(channel="Telegram")`` for one chat; kept for existing callers."""
	return queue_sms(
		recipient=chat_id,
		text=text,
		purpose=purpose,
		source_reference=source_reference,
		reply_markup=reply_markup,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		event=event,
		language=language,
		expires_at=expires_at,
		dispatch=dispatch,
		queue=queue,
		channel="Telegram",
	)


def _queue_telegram(
	chat_id,
	text,
	purpose,
	source_reference,
	reply_markup,
	reference_doctype,
	reference_name,
	event,
	language,
	expires_at,
	dispatch,
	queue,
):
	"""One chat id returns its OAN Message name, or None; a list returns one entry per chat."""
	if isinstance(chat_id, list | tuple):
		# One dispatch job for the whole list, not one per chat.
		names = [
			_queue_one_telegram(
				c,
				text,
				purpose,
				source_reference,
				reply_markup,
				reference_doctype,
				reference_name,
				event,
				language,
				expires_at,
				"scheduler" if dispatch == "background" else dispatch,
				queue,
			)
			for c in chat_id
		]
		if dispatch == "background" and any(names):
			_enqueue_dispatch(queue)
		return names
	return _queue_one_telegram(
		chat_id,
		text,
		purpose,
		source_reference,
		reply_markup,
		reference_doctype,
		reference_name,
		event,
		language,
		expires_at,
		dispatch,
		queue,
	)


def _queue_one_telegram(
	chat_id,
	text,
	purpose,
	source_reference,
	reply_markup,
	reference_doctype,
	reference_name,
	event,
	language,
	expires_at,
	dispatch,
	queue,
) -> str | None:
	"""Queue one Telegram message; returns the OAN Message name, or None. Never raises."""
	try:
		if not enabled("Telegram"):
			return None
		problem = (
			"chat_id is not a number"
			if not str(chat_id or "").lstrip("-").isdigit()
			else _purpose_problem(purpose or "", source_reference or "")
			or (f"queue must be one of {sorted(QUEUES)}" if queue not in QUEUES else None)
			or (
				f"dispatch must be one of {sorted(DISPATCH_MODES)}"
				if dispatch not in DISPATCH_MODES
				else None
			)
			or (
				"text is empty or too long"
				if not text or len(text.encode("utf-16-le")) // 2 > _TELEGRAM_MAX_UNITS
				else None
			)
		)
		return _insert(
			"Telegram",
			str(chat_id),
			text,
			expires_at,
			problem,
			dispatch,
			queue,
			purpose=purpose,
			source_reference=source_reference,
			reply_markup=json.dumps(reply_markup) if reply_markup else None,
			reference_doctype=reference_doctype,
			reference_name=reference_name,
			event=event,
			language=language,
		)
	except Exception as exc:  # never break the caller's business action
		_log(
			f"Telegram message not queued ({reference_doctype} {reference_name} {event}): {type(exc).__name__}"
		)
		return None


def messages_for(reference_doctype: str, reference_name: str) -> list[dict[str, Any]]:
	"""Delivery state of every message about one business record (for UIs and support)."""
	sms = frappe.get_all(
		SMS_LOG,
		filters={"oan_reference_doctype": reference_doctype, "oan_reference_name": reference_name},
		fields=[
			"name",
			"oan_event as event",
			"oan_status as status",
			"oan_provider_status as provider_status",
			"oan_needs_attention as needs_attention",
			"creation",
		],
	)
	telegram = frappe.get_all(
		DOCTYPE,
		filters={"reference_doctype": reference_doctype, "reference_name": reference_name},
		fields=["name", "event", "status", "provider_status", "needs_attention", "creation"],
	)
	return sorted(sms + telegram, key=lambda row: (row["creation"], row["name"]))


# Guest on purpose: 8028 calls it. The shared callback secret is checked first thing in the method.
# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["POST"])
def sms_status() -> None:
	"""8028 delivery callback: ``{"clientSecret", "sms_id", "phone_number", "status", "event_time"}``.

	The shared secret is checked here, in constant time. Mutual TLS is the gateway's job: expose
	this method only behind a listener that requires 8028's client certificate, at the path
	registered with 8028. Answers ``{"success": true}`` once the update is stored (any other
	answer makes 8028 stop sending updates); a storage failure raises, so 8028 sends the update again.
	A callback for an unknown ``sms_id`` is acknowledged and dropped. ``Delivered`` is final and
	is never overwritten by a later or duplicate callback.
	"""
	body = frappe.request.get_json(silent=True)
	cfg = settings()
	given = body.get("clientSecret") if isinstance(body, dict) else None
	# The current secret and, while it is being rotated, the previous one.
	known = [x for x in (cfg["callback_secret"], cfg["callback_secret_previous"]) if x]
	if not isinstance(given, str) or not any(hmac.compare_digest(given.encode(), x.encode()) for x in known):
		frappe.throw(frappe._("Not permitted"), frappe.AuthenticationError)
	sms_id = str(body.get("sms_id") or "")
	reported = str(body.get("status") or "").strip()
	name = (
		frappe.db.get_value(SMS_LOG, {"oan_provider_message_id": sms_id, "oan_status": ("!=", "Delivered")})
		if sms_id
		else None
	)
	if name:
		new = _CALLBACK_STATUS.get(reported.lower())
		updates: dict[str, Any] = {"oan_provider_status": reported[:64]}
		if new == "Delivered":
			# event_time is in East Africa Time, like pushdatetime.
			event_time = get_datetime(body.get("event_time"))
			delivered = (
				event_time.replace(tzinfo=EAT)
				.astimezone(ZoneInfo(get_system_timezone()))
				.replace(tzinfo=None)
				if event_time
				else now_datetime()
			)
			updates.update(oan_status="Delivered", oan_delivered_at=delivered)
		elif new == "Failed":
			updates.update(oan_status="Failed", oan_failure_code="carrier_rejected")
		frappe.db.set_value(SMS_LOG, name, updates)
	frappe.response.update({"success": True})
