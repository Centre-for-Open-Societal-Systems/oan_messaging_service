"""Unit tests for sms8028.send_batch and response classification."""

from __future__ import annotations

import json
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import requests

from oan_messaging_service.gateways import sms8028


@contextmanager
def _fake_tls_files(*_args, **_kwargs):
	yield ("/tmp/cert.pem", "/tmp/key.pem", None)


def _fake_response(status_code: int, payload=None, json_error: bool = False):
	def _json():
		if json_error:
			raise ValueError("bad json")
		return payload

	return SimpleNamespace(status_code=status_code, json=_json)


def _cfg():
	return {
		"base_url": "https://8028.example",
		"client_secret": "secret-value",
		"client_cert": "CERT",
		"client_key": "KEY",
	}


class TestSms8028Batch(unittest.TestCase):
	def test_send_batch_mix_invalid_duplicate_and_valid_preserves_order(self):
		posted = []

		class FakeSession:
			trust_env = True

			def __enter__(self):
				return self

			def __exit__(self, *args):
				return False

			def post(self, url, data, **kwargs):
				posted.append((url, json.loads(data.decode("utf-8"))))
				# Return data in reverse order to verify matching by phone_number.
				return _fake_response(
					200,
					{
						"success": True,
						"data": [
							{"phone_number": "251922334455", "sms_id": "id-2"},
							{"phone_number": "0911223344", "sms_id": 101},
						],
					},
				)

		inputs = ["not-a-phone", "+251911223344", "+251911223344", "+251922334455"]
		fixed_now = datetime(2026, 5, 1, 10, 0, 0, tzinfo=UTC)
		with (
			patch.object(sms8028, "tls_files", _fake_tls_files),
			patch.object(sms8028.requests, "Session", FakeSession),
		):
			results = sms8028.send_batch(_cfg(), inputs, "Hello", now=fixed_now)

		self.assertEqual(len(posted), 1)
		self.assertEqual(posted[0][1]["phonenums"], ["0911223344", "0922334455"])
		self.assertEqual(posted[0][1]["pushdatetime"], "2026-05-01 13:00:00")

		self.assertEqual(len(results), 4)
		self.assertEqual((results[0].outcome, results[0].status), ("rejected", "invalid_recipient"))
		self.assertIsNone(results[0].pushed_at)

		self.assertEqual((results[1].outcome, results[1].provider_message_id), ("sent", "101"))
		self.assertEqual(results[1].pushed_at, "2026-05-01 13:00:00")
		self.assertIsInstance(results[1].response_ms, int)

		self.assertEqual((results[2].outcome, results[2].status), ("rejected", "duplicate_recipient"))
		self.assertIsNone(results[2].pushed_at)

		self.assertEqual((results[3].outcome, results[3].provider_message_id), ("sent", "id-2"))
		self.assertEqual(results[3].pushed_at, "2026-05-01 13:00:00")

	def test_classify_2xx_missing_entry_and_wrong_count(self):
		# Different count -> every number in the request is Unknown / malformed_response.
		resp_wrong_count = _fake_response(
			200,
			{"success": True, "data": [{"phone_number": "0911223344", "sms_id": "id-1"}]},
		)
		res_wrong_count = sms8028._classify(resp_wrong_count, ["0911223344", "0922334455"])
		self.assertEqual(
			[(r.outcome, r.failure_code) for r in res_wrong_count],
			[("unknown", "malformed_response"), ("unknown", "malformed_response")],
		)

		# Same count, but second entry doesn't match the second phone_number.
		resp_missing_entry = _fake_response(
			200,
			{
				"success": True,
				"data": [
					{"phone_number": "0911223344", "sms_id": "id-1"},
					{"phone_number": "0999999999", "sms_id": "id-9"},
				],
			},
		)
		res_missing_entry = sms8028._classify(resp_missing_entry, ["0911223344", "0922334455"])
		self.assertEqual(
			[(r.outcome, r.provider_message_id, r.failure_code) for r in res_missing_entry],
			[("sent", "id-1", None), ("unknown", None, "malformed_response")],
		)

	def test_send_batch_non_2xx_and_timeout_apply_to_all_numbers(self):
		class ServerErrorSession:
			def __enter__(self):
				return self

			def __exit__(self, *args):
				return False

			def post(self, *args, **kwargs):
				return _fake_response(500, {"success": False})

		class TimeoutSession:
			def __enter__(self):
				return self

			def __exit__(self, *args):
				return False

			def post(self, *args, **kwargs):
				raise requests.exceptions.ReadTimeout("timed out")

		phones = ["+251911223344", "+251922334455"]
		with (
			patch.object(sms8028, "tls_files", _fake_tls_files),
			patch.object(sms8028.requests, "Session", ServerErrorSession),
		):
			err_results = sms8028.send_batch(_cfg(), phones, "Hello")
		self.assertEqual(
			[(r.outcome, r.status, r.retryable) for r in err_results],
			[("not_sent", "http_500", True), ("not_sent", "http_500", True)],
		)

		with (
			patch.object(sms8028, "tls_files", _fake_tls_files),
			patch.object(sms8028.requests, "Session", TimeoutSession),
		):
			timeout_results = sms8028.send_batch(_cfg(), phones, "Hello")
		self.assertEqual(
			[(r.outcome, r.status, r.retryable) for r in timeout_results],
			[("unknown", "timeout", False), ("unknown", "timeout", False)],
		)
