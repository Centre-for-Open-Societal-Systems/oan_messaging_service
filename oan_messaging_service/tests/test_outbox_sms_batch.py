"""Unit tests for outbox._dispatch_sms batching and transaction locking."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from oan_messaging_service import outbox
from oan_messaging_service.gateways import Result


class _AttrDict(dict):
	def __getattr__(self, key):
		return self[key]


def _row(name: str, recipient: str, text: str, expires_at=None, attempts: int = 0):
	return _AttrDict(
		name=name,
		recipient=recipient,
		text=text,
		expires_at=expires_at,
		attempts=attempts,
	)


class TestOutboxSmsBatch(unittest.TestCase):
	def test_dispatch_sms_batch_size_1_sends_one_per_request(self):
		rows = [
			_row("SMS-1", "+251911223344", "Same text"),
			_row("SMS-2", "+251922334455", "Same text"),
		]
		claimed_batches = [[rows[0]], [rows[1]], []]
		send_calls = []
		saved = []
		commits = []

		def fake_claim(_channel, count=1):
			self.assertEqual(count, 1)
			return claimed_batches.pop(0) if claimed_batches else []

		def fake_send_batch(_cfg, recipients, text):
			send_calls.append((list(recipients), text))
			return [
				Result(
					"sent",
					"http_200",
					provider_message_id=f"id-{r}",
					pushed_at="2026-05-01 13:00:00",
					response_ms=15,
				)
				for r in recipients
			]

		cfg = {"sms_batch_size": 1, "max_attempts": 3, "send_to_all_numbers": 1}
		with (
			patch.object(outbox, "_claim", side_effect=fake_claim),
			patch.object(outbox.sms8028, "send_batch", side_effect=fake_send_batch),
			patch.object(outbox.frappe.db, "set_value", side_effect=lambda *a, **kw: saved.append(a)),
			patch.object(outbox.frappe.db, "commit", side_effect=lambda: commits.append(1)),
		):
			runs = outbox._dispatch_sms(cfg, limit=10)

		self.assertEqual(runs, 2)
		self.assertEqual(
			send_calls,
			[(["+251911223344"], "Same text"), (["+251922334455"], "Same text")],
		)
		self.assertEqual(len(commits), 2)
		self.assertEqual(len(saved), 2)

	def test_dispatch_sms_groups_same_text_and_keeps_locks_until_after_send(self):
		past = datetime(2020, 1, 1, 0, 0, 0)
		now = datetime(2026, 5, 1, 12, 0, 0)
		rows = [
			_row("SMS-1", "+251911223344", "Text A"),
			_row("SMS-2", "+251922334455", "Text A", expires_at=past),  # expired inside batch
			_row("SMS-3", "+251933445566", "Text A"),
			_row("SMS-4", "+251944556677", "Text B"),
		]
		claimed = [rows, []]
		events = []

		def fake_claim(_channel, count=1):
			self.assertEqual(count, 4)
			return claimed.pop(0) if claimed else []

		def fake_send_batch(_cfg, recipients, text):
			events.append(("send_batch", list(recipients), text))
			return [
				Result(
					"sent",
					"http_200",
					provider_message_id=f"id-{r}",
					pushed_at="2026-05-01 15:00:00",
					response_ms=20,
				)
				for r in recipients
			]

		def fake_set_value(doctype, name, values, **_kwargs):
			events.append(("set_value", name, values.get("oan_status"), values.get("oan_failure_code")))

		def fake_commit():
			events.append(("commit",))

		cfg = {"sms_batch_size": 4, "max_attempts": 3, "send_to_all_numbers": 1}
		with (
			patch.object(outbox, "now_datetime", return_value=now),
			patch.object(outbox, "_claim", side_effect=fake_claim),
			patch.object(outbox.sms8028, "send_batch", side_effect=fake_send_batch),
			patch.object(outbox.frappe.db, "set_value", side_effect=fake_set_value),
			patch.object(outbox.frappe.db, "commit", side_effect=fake_commit),
		):
			runs = outbox._dispatch_sms(cfg, limit=4)

		self.assertEqual(runs, 4)
		# Crucially: no commit happens before send_batch; only one commit at the very end.
		commit_indices = [i for i, e in enumerate(events) if e[0] == "commit"]
		self.assertEqual(commit_indices, [len(events) - 1])
		self.assertEqual(
			[e for e in events if e[0] == "send_batch"],
			[
				("send_batch", ["+251911223344", "+251933445566"], "Text A"),
				("send_batch", ["+251944556677"], "Text B"),
			],
		)
		self.assertIn(("set_value", "SMS-2", "Failed", "expired_before_send"), events)
		self.assertIn(("set_value", "SMS-1", "Sent", None), events)
		self.assertIn(("set_value", "SMS-3", "Sent", None), events)
		self.assertIn(("set_value", "SMS-4", "Sent", None), events)
