"""Dispatch for the outbox, and the daily purge.

SMS rows live in Frappe's core **SMS Log** (tracking fields prefixed ``oan_``, see
``install.py``); Telegram rows live in **OAN Message**.

* ``dispatch_queued`` sends due ``Queued`` rows through their channel's gateway (SMS: 8028;
  Telegram: the Bot API), ``FOR UPDATE SKIP LOCKED`` (safe with several workers). Telegram
  commits one row at a time; SMS with the same text go to 8028 in one request and are committed
  together. Either way a crash never makes the next run resend a message that may already be queued.
* A row ends as ``Sent`` (accepted by the provider, not delivered), ``Failed`` (refused, or provably
  never queued and out of attempts), or ``Unknown`` (it may have been queued; it is flagged
  ``needs_attention`` and never resent). ``Delivered`` comes from the delivery callback.
* Confidential SMS never reach this outbox: they are sent at once and stored without text
  (see ``sms_hook``).
* ``purge_content`` (daily) clears the text and masks the recipient of finished rows once
  they are older than ``content_retention_days`` (default 7).

Configuration: **OAN Messaging Settings** (synced from environment variables on deploy by
``site_settings.sync_settings``).
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import frappe
from frappe.query_builder.functions import IfNull
from frappe.utils import add_to_date, cint, now_datetime

from .gateways import sms8028, telegram
from .sms import is_recipient_allowed

DOCTYPE = "OAN Message"  # Telegram
SMS_LOG = "SMS Log"  # SMS
SETTINGS = "OAN Messaging Settings"
CHANNELS = ("SMS", "Telegram")
PASSWORDS = (
	"client_secret",
	"client_key",
	"callback_secret",
	"callback_secret_previous",
	"telegram_bot_token",
	"chat_link_api_key",
	"chat_link_api_secret",
	"phone_lookup_key",
)


def settings() -> dict[str, Any]:
	doc = frappe.get_cached_doc(SETTINGS)
	values = {
		field: doc.get(field)
		for field in (
			"enabled",
			"base_url",
			"client_cert",
			"ca_cert",
			"telegram_api_url",
			"chat_link_source_url",
			"send_to_all_numbers",
			"allowed_recipients",
		)
	}
	for field in PASSWORDS:
		values[field] = doc.get_password(field, raise_exception=False)
	values["max_attempts"] = max(1, cint(doc.get("max_attempts")) or 3)
	values["sms_batch_size"] = min(max(1, cint(doc.get("sms_batch_size"))), sms8028.MAX_RECIPIENTS)
	return values


def enabled(channel: str = "SMS") -> bool:
	"""Whether this site can send on ``channel``: the master switch is on and the channel's
	credentials are set."""
	s = settings()
	if not cint(s["enabled"]):
		return False
	if channel == "Telegram":
		return bool(s["telegram_bot_token"])
	return bool(s["base_url"] and s["client_secret"] and s["client_cert"] and s["client_key"])


def mask_recipient(recipient: str | None) -> str:
	"""Keep only the last two digits, e.g. ``********01``."""
	value = (recipient or "").strip()
	return "*" * max(0, len(value) - 2) + value[-2:] if value else ""


def _claim(channel: str, count: int = 1) -> list:
	"""Lock and return up to ``count`` of the oldest due ``Queued`` rows of ``channel``, each a
	dict with ``name``, ``recipient``, ``text``, ``reply_markup``, ``attempts`` and ``expires_at``."""
	if channel == "Telegram":
		m = frappe.qb.DocType(DOCTYPE)
		query = frappe.qb.from_(m).select(
			m.name, m.recipient, m.text, m.reply_markup, m.attempts, m.expires_at
		)
		status, due = m.status, m.next_attempt_at
		query = query.where(m.channel == "Telegram")
	else:
		m = frappe.qb.DocType(SMS_LOG)
		query = frappe.qb.from_(m).select(
			m.name,
			m.requested_numbers.as_("recipient"),
			m.message.as_("text"),
			m.oan_attempts.as_("attempts"),
			m.oan_expires_at.as_("expires_at"),
		)
		status, due = m.oan_status, m.oan_next_attempt_at
	rows = (
		query.where(status == "Queued")
		.where(due.isnull() | (due <= now_datetime()))
		.orderby(m.creation)
		.limit(count)
		.for_update(skip_locked=True)
	).run(as_dict=True)
	return rows


def _outcome(result, attempts: int, max_attempts: int) -> dict[str, Any]:
	"""The row update (unprefixed field names) for one gateway ``result``."""
	update: dict[str, Any] = {"provider_status": result.status, "failure_code": result.failure_code}
	if result.outcome == "sent":
		update.update(status="Sent", provider_message_id=result.provider_message_id)
	elif result.outcome == "not_sent" and result.retryable and attempts < max_attempts:
		# The provider's own wait when it gave one, else a bounded exponential backoff.
		delay = result.retry_after or min(30 * 2**attempts, 3600)
		update["next_attempt_at"] = add_to_date(now_datetime(), seconds=delay)
	elif result.outcome == "unknown":
		update.update(status="Unknown", needs_attention=1)  # may be queued: never resent
	else:
		update.update(status="Failed", needs_attention=int(result.outcome == "not_sent"))
	return update


def dispatch_queued(limit: int = 50) -> int:
	"""Send due queued rows; returns how many rows were sent to the gateway."""
	cfg = settings()
	runs = 0
	for channel in CHANNELS:
		if enabled(channel):
			runs += _dispatch_channel(channel, cfg, limit)
	return runs


def _dispatch_channel(channel: str, cfg: dict[str, Any], limit: int) -> int:
	if channel == "SMS":
		return _dispatch_sms(cfg, limit)
	seen: set[str] = set()
	runs = 0
	for _ in range(limit):
		rows = _claim(channel)
		if not rows or rows[0].name in seen:  # each row at most once per run
			break
		row = rows[0]
		seen.add(row.name)
		attempts = cint(row.attempts) + 1
		if row.expires_at and row.expires_at <= now_datetime():
			update = {"status": "Failed", "failure_code": "expired_before_send"}
		else:
			markup = json.loads(row.reply_markup) if row.reply_markup else None
			update = _outcome(
				telegram.send(cfg, row.recipient, row.text, markup), attempts, cfg["max_attempts"]
			)
		_save(DOCTYPE, "", row.name, update, attempts)
		runs += 1
	return runs


def _dispatch_sms(cfg: dict[str, Any], limit: int) -> int:
	"""Send due SMS rows, one 8028 request per text: rows with the same text go together, up to
	``sms_batch_size`` per request (1, the default, sends one row per request).

	Every row of a request is locked until the whole request has been recorded, then committed
	at once, so a crash never makes the next run resend a message that may already be queued
	(the same guarantee as one row at a time, over a larger batch).
	"""
	limit = max(limit, cfg["sms_batch_size"])  # a run always has room for one full request
	seen: set[str] = set()
	runs = 0
	while runs < limit:
		rows = [r for r in _claim("SMS", min(cfg["sms_batch_size"], limit - runs)) if r.name not in seen]
		if not rows:  # each row at most once per run
			break
		groups: dict[str, list] = {}
		for row in rows:
			attempts = cint(row.attempts) + 1
			if row.expires_at and row.expires_at <= now_datetime():
				_save(
					SMS_LOG,
					"oan_",
					row.name,
					{"status": "Failed", "failure_code": "expired_before_send"},
					attempts,
					commit=False,
				)
			elif not is_recipient_allowed(row.recipient, cfg):
				_save(
					SMS_LOG,
					"oan_",
					row.name,
					{"status": "Failed", "failure_code": "recipient_not_allowed"},
					attempts,
					commit=False,
				)
			else:
				groups.setdefault(row.text, []).append(row)
		for text, group in groups.items():
			results = sms8028.send_batch(cfg, [r.recipient for r in group], text)
			for row, result in zip(group, results, strict=True):
				attempts = cint(row.attempts) + 1
				update = _outcome(result, attempts, cfg["max_attempts"])
				if result.pushed_at:  # what was sent to 8028 and how long it took
					update.update(push_datetime=result.pushed_at, response_ms=result.response_ms)
				if update.get("status") == "Sent":
					update.update(sent_to=row.recipient, no_of_sent_sms=1)
				_save(SMS_LOG, "oan_", row.name, update, attempts, commit=False)
		# One commit per request: it releases the rows' locks and records every outcome together.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		seen.update(r.name for r in rows)
		runs += len(rows)
	return runs


def _save(
	doctype: str, prefix: str, name: str, update: dict[str, Any], attempts: int, commit: bool = True
) -> None:
	"""Write one row's outcome. ``prefix`` is added to every field except the SMS Log's own."""
	own = {"sent_to", "no_of_sent_sms"}
	values = {
		(field if field in own else prefix + field): value
		for field, value in {**update, "attempts": attempts}.items()
	}
	frappe.db.set_value(doctype, name, values, update_modified=True)
	if commit:
		# One commit per row: it releases this row's lock and records the outcome before the next.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit


def purge_content(limit: int = 500) -> int:
	"""Clear text and mask the recipient of finished rows past the retention period.

	Runs whether or not the gateway is enabled (privacy). Queued rows keep their content;
	confidential SMS and SMS Log rows written by Frappe itself are not touched (the first
	never stored text, the second are not ours). Returns the number of rows purged. The
	scheduler commits when the job ends.
	"""
	days = frappe.db.get_single_value(SETTINGS, "content_retention_days")
	cutoff = now_datetime() - timedelta(days=max(1, cint(days) or 7))

	m = frappe.qb.DocType(DOCTYPE)
	telegram_rows = (
		frappe.qb.from_(m)
		.select(m.name, m.recipient)
		.where(IfNull(m.text, "") != "")
		.where(m.status != "Queued")
		.where(m.modified < cutoff)
		.orderby(m.modified)
		.limit(limit)
	).run(as_dict=True)
	for row in telegram_rows:
		frappe.db.set_value(
			DOCTYPE, row.name, {"text": "", "recipient": mask_recipient(row.recipient)}, update_modified=False
		)

	s = frappe.qb.DocType(SMS_LOG)
	sms_rows = (
		frappe.qb.from_(s)
		.select(s.name, s.requested_numbers, s.sent_to)
		.where(IfNull(s.message, "") != "")
		.where(s.oan_status.isin(["Sent", "Delivered", "Failed", "Unknown"]))
		.where(IfNull(s.oan_confidential, 0) == 0)
		.where(s.modified < cutoff)
		.orderby(s.modified)
		.limit(limit)
	).run(as_dict=True)
	for row in sms_rows:
		frappe.db.set_value(
			SMS_LOG,
			row.name,
			{
				"message": "",
				"requested_numbers": mask_recipient(row.requested_numbers),
				"sent_to": mask_recipient(row.sent_to),
			},
			update_modified=False,
		)
	return len(telegram_rows) + len(sms_rows)
