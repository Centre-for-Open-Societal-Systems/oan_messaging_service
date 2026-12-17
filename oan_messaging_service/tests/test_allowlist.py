"""Unit tests for the SMS recipient allowlist and send_to_all_numbers switch."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from oan_messaging_service import api, outbox, sms, sms_hook


def _mock_ethiopia():
	return (
		patch.object(frappe, "get_system_settings", return_value="Ethiopia"),
		patch.object(frappe, "db", SimpleNamespace(get_value=lambda *a, **kw: "ET")),
	)


class TestAllowlist(unittest.TestCase):
	def test_parse_allowed_recipients_normalizes_separators_and_formats(self):
		p1, p2 = _mock_ethiopia()
		with p1, p2:
			parsed = sms.parse_allowed_recipients("0911223344, +251922334455\ninvalid; 0933445566")
		self.assertEqual(parsed, {"+251911223344", "+251922334455", "+251933445566"})

	def test_is_recipient_allowed_respects_switch_and_empty_allowlist(self):
		p1, p2 = _mock_ethiopia()
		with p1, p2:
			self.assertFalse(sms.is_recipient_allowed("+251911223344", {"send_to_all_numbers": 0}))
			self.assertFalse(
				sms.is_recipient_allowed(
					"+251911223344", {"send_to_all_numbers": 0, "allowed_recipients": "0922334455"}
				)
			)
			self.assertTrue(
				sms.is_recipient_allowed(
					"+251922334455", {"send_to_all_numbers": 0, "allowed_recipients": "0922334455"}
				)
			)
			self.assertTrue(sms.is_recipient_allowed("+251911223344", {"send_to_all_numbers": 1}))

	def test_settings_reads_db_values_without_site_config_override(self):
		fake_doc = SimpleNamespace(
			get=lambda f: 1 if f == "send_to_all_numbers" else "0911223344",
			get_password=lambda *a, **kw: "secret",
		)
		fake_conf = {"oan_messaging_send_to_all_numbers": 0, "oan_messaging_allowed_recipients": ""}
		with (
			patch.object(frappe, "get_cached_doc", return_value=fake_doc),
			patch.object(frappe, "conf", fake_conf),
		):
			cfg = outbox.settings()
		self.assertEqual(cfg["send_to_all_numbers"], 1)
		self.assertEqual(cfg["allowed_recipients"], "0911223344")

	def test_sms_hook_blocks_unlisted_and_sends_listed(self):
		p1, p2 = _mock_ethiopia()
		cfg = {
			"enabled": 1,
			"send_to_all_numbers": 0,
			"allowed_recipients": "0911223344",
		}
		sent_calls = []

		def fake_send_batch(_cfg, phones, text):
			if phones:
				sent_calls.append((list(phones), text))
			return [
				SimpleNamespace(
					outcome="sent",
					failure_code=None,
					provider_message_id="msg-1",
					status="http_200",
					pushed_at="2026-01-01 00:00:00",
					response_ms=12,
				)
				for _ in phones
			]

		with (
			p1,
			p2,
			patch.object(sms_hook, "enabled", return_value=True),
			patch.object(sms_hook, "settings", return_value=cfg),
			patch.object(sms_hook, "_write_sms_log"),
			patch.object(sms_hook.sms8028, "send_batch", side_effect=fake_send_batch),
		):
			with self.assertRaises(sms_hook.SmsNotSent) as ctx:
				sms_hook.send_sms("0999887766", "Hello", success_msg=False)
			self.assertIn("recipient_not_allowed", str(ctx.exception))
			self.assertEqual(sent_calls, [])

			sms_hook.send_sms("+251911223344", "Hello", success_msg=False)
			self.assertEqual(sent_calls, [(["+251911223344"], "Hello")])

	def test_queue_sms_blocks_unlisted_number(self):
		p1, p2 = _mock_ethiopia()
		cfg = {"send_to_all_numbers": 0, "allowed_recipients": "0911223344"}
		inserted = []
		with (
			p1,
			p2,
			patch.object(api, "enabled", return_value=True),
			patch.object(api, "settings", return_value=cfg),
			patch.object(api, "_insert", side_effect=lambda *a, **kw: inserted.append(a)),
		):
			api.queue_sms(
				recipient="0999887766",
				text="Hello",
				purpose="transactional",
				source_reference="grievance:1:test",
			)
		self.assertEqual(len(inserted), 1)
		self.assertEqual(inserted[0][4], "recipient is not in allowed_recipients")
