"""8028 SMS gateway: one mutually authenticated POST per message.

    POST {base_url}/sms/send-sms
    {"clientSecret": "...", "smstext": "...", "phonenums": ["0911223344"],
     "pushdatetime": "YYYY-MM-DD HH:MM:SS"}            # now, in East Africa Time

There is exactly one request per ``send`` or ``send_batch`` (up to 5000 numbers, one ``sms_id``
each): no redirects and no internal retries. 8028 has
no idempotency key, so a request that may have been queued is never repeated.

``Result.outcome``:

* ``sent``: 2xx with ``success: true`` and one ``data`` entry for the number. The ``sms_id``
  is kept. This means queued at 8028, not delivered.
* ``rejected``: a definite refusal (400 and the other 4xx).
* ``not_sent``: provably never queued. Retryable for a refused connection, a connect
  timeout and an HTTP 500 (8028 confirmed on 20 Nov 2026 that a 500 queues nothing).
  A TLS failure or 401/403 is not retryable: fix the configuration.
* ``unknown``: a malformed or partial 2xx, any other 5xx, a 429, a timeout after the request
  may have been written, or a redirect. Never retried.

Once a request is made, the result also carries the ``pushdatetime`` sent and the response
time, so a send can be traced at 8028 by time and number.

The client secret goes only in the request body and never reaches a log, a result or an
exception message. The gateway's ``message`` text can contain the phone number, so it is
matched on but never copied.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import phonenumbers
import requests
from urllib3.exceptions import NewConnectionError

from . import Result, tls_files
from . import result as _result

#: 8028 reads ``pushdatetime`` in East Africa Time, which has no daylight saving.
EAT = timezone(timedelta(hours=3), "EAT")
#: 8028 takes at most this many numbers in one request.
MAX_RECIPIENTS = 5000
_SMS_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_CONTROL = re.compile(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f]")


def domestic(e164: str) -> str:
	"""``+251911223344`` as 8028 wants it: the national form, digits only (``0911223344``)."""
	number = phonenumbers.parse(e164)
	return re.sub(r"\D", "", phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.NATIONAL))


def send(settings: dict, e164: str, text: str, now: datetime | None = None) -> Result:
	"""Submit one SMS. ``settings``: ``base_url``, ``client_secret``, ``client_cert``,
	``client_key`` and optionally ``ca_cert`` (PEM text). Never raises."""
	return send_batch(settings, [e164], text, now)[0]


def send_batch(settings: dict, e164s: list[str], text: str, now: datetime | None = None) -> list[Result]:
	"""Submit one request for many numbers with the same text; one ``Result`` per input, in order.

	8028 rejects the whole request when one number is invalid, so numbers that cannot be
	sent (unparseable, repeated) are refused here and left out of the request. If the
	request itself fails or is unclear, every number in it gets the same outcome. Never raises.
	"""
	results: list[Result | None] = [None] * len(e164s)
	if not text.strip() or _CONTROL.search(text):
		return [_result("rejected", "invalid_text", "text_rejected")] * len(e164s)
	phones: dict[int, str] = {}  # input index -> national form, for the numbers sent
	for index, e164 in enumerate(e164s):
		try:
			phone = domestic(e164)
		except phonenumbers.NumberParseException:
			results[index] = _result("rejected", "invalid_recipient", "invalid_recipient")
			continue
		if phone in phones.values():
			results[index] = _result("rejected", "duplicate_recipient", "invalid_recipient")
			continue
		phones[index] = phone
	if len(phones) > MAX_RECIPIENTS:
		return [_result("rejected", "batch_too_large", "provider_rejected")] * len(e164s)
	if phones:
		request: dict = {}
		sent = _submit(settings, text, list(phones.values()), now, request)
		if "started" in request:  # a request was made: record what was sent and how long it took
			elapsed = round((time.monotonic() - request["started"]) * 1000)
			sent = [replace(r, pushed_at=request["pushed"], response_ms=elapsed) for r in sent]
		for index, result in zip(phones, sent, strict=True):
			results[index] = result
	return results  # type: ignore[return-value]


def _submit(
	settings: dict, text: str, phones: list[str], now: datetime | None, request: dict
) -> list[Result]:
	"""The request itself, one ``Result`` per phone; ``request`` gets ``pushed`` and ``started``
	just before the POST."""
	count = len(phones)
	try:
		if not settings.get("client_cert") or not settings.get("client_key"):
			return [_result("not_sent", "missing_certificate", "provider_config")] * count  # nothing was sent
		pushed = (now or datetime.now(UTC)).astimezone(EAT).strftime("%Y-%m-%d %H:%M:%S")
		# json.dumps(ensure_ascii=False): the text goes out as UTF-8, not \u escapes.
		body = json.dumps(
			{
				"clientSecret": settings["client_secret"],
				"smstext": text,
				"phonenums": phones,
				"pushdatetime": pushed,
			},
			ensure_ascii=False,
			separators=(",", ":"),
		).encode("utf-8")
		try:
			files = tls_files(settings["client_cert"], settings["client_key"], settings.get("ca_cert"))
			with files as (cert, key, ca), requests.Session() as session:
				session.trust_env = False  # never pick up proxies from the environment
				request.update(pushed=pushed, started=time.monotonic())
				response = session.post(
					settings["base_url"].rstrip("/") + "/sms/send-sms",
					data=body,
					headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"},
					cert=(cert, key),
					verify=ca or True,
					timeout=(5, 15 + count // 20),  # 8028 answers a large request more slowly
					allow_redirects=False,
				)
		except ValueError:  # the certificate or key is not usable: nothing was sent
			return [_result("not_sent", "bad_certificate", "provider_config")] * count
		return _classify(response, phones)
	except requests.exceptions.ConnectTimeout:
		failure = _result("not_sent", "connect_timeout", "provider_unavailable", retryable=True)
	except requests.exceptions.Timeout:
		failure = _result("unknown", "timeout", "timeout")
	except requests.exceptions.SSLError:
		failure = _result("not_sent", "tls_error", "provider_config")
	except requests.exceptions.ConnectionError as exc:
		# requests wraps urllib3's MaxRetryError; its reason says whether a connection was ever made.
		inner = exc.args[0] if exc.args else None
		if isinstance(getattr(inner, "reason", inner), NewConnectionError):
			failure = _result("not_sent", "conn_refused", "provider_unavailable", retryable=True)
		else:
			failure = _result("unknown", "transport_error", "malformed_response")
	except Exception:  # never raise, and never let str(exc) leak the secret
		failure = _result("unknown", "adapter_error", "interrupted")
	return [failure] * count


def _classify(response: requests.Response, phones: list[str]) -> list[Result]:
	"""One ``Result`` per phone. A 2xx is read per number; any other answer applies to all."""
	status = response.status_code
	try:
		body = response.json()
	except ValueError:
		body = None
	body = body if isinstance(body, dict) else None
	if not 200 <= status <= 299:
		return [_classify_failure(status, body)] * len(phones)

	tag = f"http_{status}"
	data = body.get("data") if body else None
	if (
		body is None
		or body.get("success") is not True
		or not isinstance(data, list)
		or len(data) != len(phones)
	):
		return [_result("unknown", tag, "malformed_response")] * len(phones)
	entries = {}  # national form without the leading 0 -> the entry 8028 returned for it
	for entry in data:
		if isinstance(entry, dict):
			entries[re.sub(r"\D", "", str(entry.get("phone_number", "")))] = entry
	results = []
	for phone in phones:
		entry = next((e for number, e in entries.items() if number.endswith(phone[1:])), {})
		sms_id = entry.get("sms_id")
		if isinstance(sms_id, int) and not isinstance(sms_id, bool) and sms_id > 0:
			sms_id = str(sms_id)
		if not isinstance(sms_id, str) or not _SMS_ID.fullmatch(sms_id):
			results.append(_result("unknown", tag, "malformed_response"))
		else:
			results.append(Result("sent", tag, provider_message_id=sms_id))
	return results


def _classify_failure(status: int, body: dict | None) -> Result:
	"""The outcome of a non-2xx answer."""
	tag = f"http_{status}"
	if status == 500:
		return _result("not_sent", tag, "provider_server_error", retryable=True)
	if 500 <= status <= 599:
		return _result("unknown", tag, "provider_server_error")
	if body is not None and body.get("success") is True:
		return _result("unknown", tag, "malformed_response")  # success:true with an error status
	if status in (401, 403):
		return _result("not_sent", tag, "provider_auth")
	if status == 429:
		return _result("unknown", tag, "rate_limited")  # undocumented: non-queueing unconfirmed
	if status == 413:
		return _result("rejected", tag, "text_rejected")
	if status == 400:
		message = str(body.get("message", "")).lower() if body else ""
		if "phone" in message or "number" in message:
			return _result("rejected", tag, "invalid_recipient")
		if "text" in message or "message" in message:
			return _result("rejected", tag, "text_rejected")
		return _result("rejected", tag, "provider_rejected")
	if 400 <= status <= 499:
		return _result("rejected", tag, "provider_rejected")
	return _result("unknown", tag, "malformed_response")  # 1xx/3xx: redirects are never followed
