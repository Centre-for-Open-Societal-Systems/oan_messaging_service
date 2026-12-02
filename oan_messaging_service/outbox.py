"""Dispatch for the OAN Message outbox, and the daily purge.

* ``dispatch_queued`` sends due ``Queued`` rows through their channel's gateway (SMS: 8028;
  Telegram: the Bot API): one row per
  transaction, ``FOR UPDATE SKIP LOCKED`` (safe with several workers), one commit per row so
  a crash never makes the next run resend a message that may already be queued.
* A row ends as ``Sent`` (accepted by the provider, not delivered), ``Failed`` (refused, or provably
  never queued and out of attempts), or ``Unknown`` (it may have been queued; it is flagged
  ``needs_attention`` and never resent). ``Delivered`` comes from the delivery callback.
* ``purge_content`` (daily) clears the text and masks the recipient of finished rows once
  they are older than ``content_retention_days`` (default 7).

Configuration: **OAN Messaging Settings**. ``site_config.json`` keys ``oan_messaging_<field>``
(``enabled``, ``base_url``, ``client_secret``, ``client_cert``, ``client_key``, ``ca_cert``,
``callback_secret``, ``callback_secret_previous``, ``telegram_bot_token``, ``telegram_api_url``) override it, so a deployment can inject secrets from its secret store.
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

DOCTYPE = "OAN Message"
SETTINGS = "OAN Messaging Settings"
CHANNELS = ("SMS", "Telegram")
PASSWORDS = (
	"client_secret",
	"client_key",
	"callback_secret",
	"callback_secret_previous",
	"telegram_bot_token",
)


def settings() -> dict[str, Any]:
	doc = frappe.get_cached_doc(SETTINGS)
	values = {
		field: frappe.conf.get(f"oan_messaging_{field}") or doc.get(field)
		for field in ("enabled", "base_url", "client_cert", "ca_cert", "telegram_api_url")
	}
	for field in PASSWORDS:
		values[field] = frappe.conf.get(f"oan_messaging_{field}") or doc.get_password(
			field, raise_exception=False
		)
	# Use `is not None` so explicit 0 / "" in site_config overrides a truthy DB value.
	for field in ("send_to_all_numbers", "allowed_recipients"):
		conf_val = frappe.conf.get(f"oan_messaging_{field}")
		values[field] = conf_val if conf_val is not None else doc.get(field)
	values["max_attempts"] = max(1, cint(doc.get("max_attempts")) or 3)
	return values


def enabled(channel: str = "SMS") -> bool:
	"""Whether this site can send on ``channel``: the master switch is on and the channel's
	credentials are set."""
	s = settings()
	if not cint(s["enabled"]):
		return False
	if channel == "Telegram":
		return bool(s["telegram_bot_token"])
	return bool(s["client_secret"] and s["client_cert"] and s["client_key"])


def mask_recipient(recipient: str | None) -> str:
	"""Keep only the last two digits, e.g. ``********01``."""
	value = (recipient or "").strip()
	return "*" * max(0, len(value) - 2) + value[-2:] if value else ""


def dispatch_queued(limit: int = 50) -> int:
	"""Send due queued rows; returns how many rows were sent to the gateway."""
	ready = [channel for channel in CHANNELS if enabled(channel)]
	if not ready:
		return 0
	cfg = settings()
	m = frappe.qb.DocType(DOCTYPE)
	seen: set[str] = set()
	runs = 0
	for _ in range(limit):
		row = (
			frappe.qb.from_(m)
			.select(m.name, m.channel, m.recipient, m.text, m.reply_markup, m.attempts, m.expires_at)
			.where(m.status == "Queued")
			.where(m.channel.isin(ready))
			.where(m.next_attempt_at.isnull() | (m.next_attempt_at <= now_datetime()))
			.orderby(m.creation)
			.limit(1)
			.for_update(skip_locked=True)
		).run(as_dict=True)
		if not row or row[0].name in seen:  # each row at most once per run
			break
		row = row[0]
		seen.add(row.name)
		attempts = cint(row.attempts) + 1
		if row.expires_at and row.expires_at <= now_datetime():
			update = {"status": "Failed", "failure_code": "expired_before_send"}
		elif row.channel != "Telegram" and not is_recipient_allowed(row.recipient, cfg):
			update = {"status": "Failed", "failure_code": "recipient_not_allowed"}
		else:
			if row.channel == "Telegram":
				markup = json.loads(row.reply_markup) if row.reply_markup else None
				result = telegram.send(cfg, row.recipient, row.text, markup)
			else:
				result = sms8028.send(cfg, row.recipient, row.text)
			update = {"provider_status": result.status, "failure_code": result.failure_code}
			if result.outcome == "sent":
				update.update(status="Sent", provider_message_id=result.provider_message_id)
			elif result.outcome == "not_sent" and result.retryable and attempts < cfg["max_attempts"]:
				# The provider's own wait when it gave one, else a bounded exponential backoff.
				delay = result.retry_after or min(30 * 2**attempts, 3600)
				update["next_attempt_at"] = add_to_date(now_datetime(), seconds=delay)
			elif result.outcome == "unknown":
				update.update(status="Unknown", needs_attention=1)  # may be queued: never resent
			else:
				update.update(status="Failed", needs_attention=int(result.outcome == "not_sent"))
		frappe.db.set_value(DOCTYPE, row.name, {**update, "attempts": attempts}, update_modified=True)
		# One commit per row: it releases this row's lock and records the outcome before the next.
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		runs += 1
	return runs


def purge_content(limit: int = 500) -> int:
	"""Clear text and mask the recipient of finished rows past the retention period.

	Runs whether or not the gateway is enabled (privacy). Queued rows keep their content.
	Returns the number of rows purged. The scheduler commits when the job ends.
	"""
	days = frappe.conf.get("oan_messaging_content_retention_days")
	if days is None:
		days = frappe.db.get_single_value(SETTINGS, "content_retention_days")
	m = frappe.qb.DocType(DOCTYPE)
	rows = (
		frappe.qb.from_(m)
		.select(m.name, m.recipient)
		.where(IfNull(m.text, "") != "")
		.where(m.status != "Queued")
		.where(m.modified < now_datetime() - timedelta(days=max(1, cint(days) or 7)))
		.orderby(m.modified)
		.limit(limit)
	).run(as_dict=True)
	for row in rows:
		frappe.db.set_value(
			DOCTYPE, row.name, {"text": "", "recipient": mask_recipient(row.recipient)}, update_modified=False
		)
	return len(rows)
