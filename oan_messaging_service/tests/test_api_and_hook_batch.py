"""Unit tests for queue_sms (list, confidential) and sms_hook.send_sms batching."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from oan_messaging_service import api, sms_hook
from oan_messaging_service.gateways import Result


def _mock_ethiopia():
	return (
		patch.object(frappe, "get_system_settings", return_value="Ethiopia"),
		patch.object(frappe, "db", SimpleNamespace(get_value=lambda *a, **kw: "ET")),
	)


class TestApiAndHookBatch(unittest.TestCase):
	def test_queue_sms_list_enqueues_once_and_uses_scheduler_per_row(self):
		p1, p2 = _mock_ethiopia()
		cfg = {"send_to_all_numbers": 1}
		inserted = []
		enqueued = []

		def fake_insert(channel, phone, text, expires_at, problem, dispatch, queue="short", **fields):
			inserted.append((phone, problem, dispatch, queue))
			return None if problem else f"SMS-{len(inserted)}"

		with (
			p1,
			p2,
			patch.object(api, "enabled", return_value=True),
			patch.object(api, "settings", return_value=cfg),
			patch.object(api, "_insert", side_effect=fake_insert),
			patch.object(api, "_enqueue_dispatch", side_effect=lambda q: enqueued.append(q)),
		):
			names = api.queue_sms(
				recipient=["0911223344", "invalid", "0922334455"],
				text="Hello",
				purpose="broadcast",
				source_reference="campaign:1",
				dispatch="background",
				queue="default",
			)

		self.assertEqual(names, ["SMS-1", None, "SMS-3"])
		self.assertEqual([row[2] for row in inserted], ["scheduler", "scheduler", "scheduler"])
		self.assertEqual(enqueued, ["default"])

	def test_queue_sms_confidential_raises_on_failure(self):
		p1, p2 = _mock_ethiopia()
		cfg = {"enabled": 1, "send_to_all_numbers": 1}
		with (
			p1,
			p2,
			patch.object(sms_hook, "enabled", return_value=True),
			patch.object(sms_hook, "settings", return_value=cfg),
			patch.object(
				sms_hook.sms8028,
				"send_batch",
				return_value=[
					Result("not_sent", "http_500", failure_code="provider_server_error", retryable=True)
				],
			),
		):
			with self.assertRaises(sms_hook.SmsNotSent):
				api.queue_sms(recipient="+251911223344", text="OTP 1234", confidential=True)

	def test_sms_hook_batches_unique_valid_numbers_and_reports_failures(self):
		p1, p2 = _mock_ethiopia()
		cfg = {"enabled": 1, "send_to_all_numbers": 0, "allowed_recipients": "0911223344,0922334455"}
		batch_calls = []
		logs = []

		def fake_send_batch(_cfg, phones, text):
			batch_calls.append((list(phones), text))
			return [
				Result(
					"sent",
					"http_200",
					provider_message_id=f"id-{i}",
					pushed_at="2026-05-01 13:00:00",
					response_ms=10,
				)
				for i, _ in enumerate(phones)
			]

		with (
			p1,
			p2,
			patch.object(sms_hook, "enabled", return_value=True),
			patch.object(sms_hook, "settings", return_value=cfg),
			patch.object(sms_hook, "_write_sms_log", side_effect=lambda *a: logs.append(a)),
			patch.object(sms_hook.sms8028, "send_batch", side_effect=fake_send_batch),
		):
			# Repeated number is sent once; invalid & not-allowed are reported and raise SmsNotSent.
			with self.assertRaises(sms_hook.SmsNotSent) as ctx:
				sms_hook.send_sms(
					["0911223344", "+251911223344", "bad", "0999887766", "0922334455"],
					"OTP 1234",
					success_msg=False,
				)
			self.assertIn("2 of 5", str(ctx.exception))
			self.assertEqual(batch_calls, [(["+251911223344", "+251922334455"], "OTP 1234")])
			self.assertEqual(len(logs), 2)

			# When no number is valid, send_batch is called with an empty list and SmsNotSent is raised.
			batch_calls.clear()
			with self.assertRaises(sms_hook.SmsNotSent):
				sms_hook.send_sms(["bad"], "OTP 1234", success_msg=False)
			self.assertEqual(batch_calls, [([], "OTP 1234")])
