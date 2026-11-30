"""8028 SMS gateway: one mutually authenticated POST per message.

    POST {base_url}/sms/send-sms
    {"clientSecret": "...", "smstext": "...", "phonenums": ["0911223344"],
     "pushdatetime": "YYYY-MM-DD HH:MM:SS"}            # now, in East Africa Time

There is exactly one request per ``send``: no redirects and no internal retries. 8028 has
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

The client secret goes only in the request body and never reaches a log, a result or an
exception message. The gateway's ``message`` text can contain the phone number, so it is
matched on but never copied.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta, timezone

import phonenumbers
import requests
from urllib3.exceptions import NewConnectionError

from . import Result, tls_files
from . import result as _result

DEFAULT_BASE_URL = "https://8028.et:3400/sms-api/v1"
#: 8028 reads ``pushdatetime`` in East Africa Time, which has no daylight saving.
EAT = timezone(timedelta(hours=3), "EAT")
_SMS_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_CONTROL = re.compile(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f]")


def domestic(e164: str) -> str:
	"""``+251911223344`` as 8028 wants it: the national form, digits only (``0911223344``)."""
	number = phonenumbers.parse(e164)
	return re.sub(r"\D", "", phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.NATIONAL))


def send(settings: dict, e164: str, text: str, now: datetime | None = None) -> Result:
	"""Submit one SMS. ``settings``: ``base_url``, ``client_secret``, ``client_cert``,
	``client_key`` and optionally ``ca_cert`` (PEM text). Never raises."""
	try:
		if not text.strip() or _CONTROL.search(text):
			return _result("rejected", "invalid_text", "text_rejected")
		try:
			phone = domestic(e164)
		except phonenumbers.NumberParseException:
			return _result("rejected", "invalid_recipient", "invalid_recipient")
		if not settings.get("client_cert") or not settings.get("client_key"):
			return _result("not_sent", "missing_certificate", "provider_config")  # nothing was sent
		pushed = (now or datetime.now(UTC)).astimezone(EAT).replace(microsecond=0)
		# json.dumps(ensure_ascii=False): the text goes out as UTF-8, not \u escapes.
		body = json.dumps(
			{
				"clientSecret": settings["client_secret"],
				"smstext": text,
				"phonenums": [phone],
				"pushdatetime": pushed.strftime("%Y-%m-%d %H:%M:%S"),
			},
			ensure_ascii=False,
			separators=(",", ":"),
		).encode("utf-8")
		try:
			files = tls_files(settings["client_cert"], settings["client_key"], settings.get("ca_cert"))
			with files as (cert, key, ca), requests.Session() as session:
				session.trust_env = False  # never pick up proxies from the environment
				response = session.post(
					settings["base_url"].rstrip("/") + "/sms/send-sms",
					data=body,
					headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"},
					cert=(cert, key),
					verify=ca or True,
					timeout=(5, 15),
					allow_redirects=False,
				)
		except ValueError:  # the certificate or key is not usable: nothing was sent
			return _result("not_sent", "bad_certificate", "provider_config")
		return _classify(response, phone)
	except requests.exceptions.ConnectTimeout:
		return _result("not_sent", "connect_timeout", "provider_unavailable", retryable=True)
	except requests.exceptions.Timeout:
		return _result("unknown", "timeout", "timeout")
	except requests.exceptions.SSLError:
		return _result("not_sent", "tls_error", "provider_config")
	except requests.exceptions.ConnectionError as exc:
		# requests wraps urllib3's MaxRetryError; its reason says whether a connection was ever made.
		inner = exc.args[0] if exc.args else None
		if isinstance(getattr(inner, "reason", inner), NewConnectionError):
			return _result("not_sent", "conn_refused", "provider_unavailable", retryable=True)
		return _result("unknown", "transport_error", "malformed_response")
	except Exception:  # never raise, and never let str(exc) leak the secret
		return _result("unknown", "adapter_error", "interrupted")


def _classify(response: requests.Response, phone: str) -> Result:
	status = response.status_code
	tag = f"http_{status}"
	try:
		body = response.json()
	except ValueError:
		body = None
	body = body if isinstance(body, dict) else None

	if 200 <= status <= 299:
		data = body.get("data") if body else None
		if body is None or body.get("success") is not True or not isinstance(data, list) or len(data) != 1:
			return _result("unknown", tag, "malformed_response")
		entry = data[0] if isinstance(data[0], dict) else {}
		sms_id = entry.get("sms_id")
		if isinstance(sms_id, int) and not isinstance(sms_id, bool) and sms_id > 0:
			sms_id = str(sms_id)
		returned = re.sub(r"\D", "", str(entry.get("phone_number", "")))
		if not isinstance(sms_id, str) or not _SMS_ID.fullmatch(sms_id) or not returned.endswith(phone[1:]):
			return _result("unknown", tag, "malformed_response")
		return Result("sent", tag, provider_message_id=sms_id)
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
