"""Telegram Bot API gateway: plain-text ``sendMessage`` with link previews off.

One HTTP request per ``send``: no redirects and no internal retries. Recipients must have
started the bot first, because a bot cannot open a conversation; until they do, Telegram
answers 403 "bot can't initiate conversation" or 400 "chat not found", which is a definite
rejection (``chat_not_found``).

``Result.outcome``:

* ``sent``: ``ok: true`` with a ``message_id`` for the right chat. Telegram accepted the
  message; it never reports handset delivery.
* ``not_sent`` and retryable: 429 flood control (``retry_after`` is the wait Telegram asked
  for), a refused connection or a connect timeout. A rejected bot token (401, 404) and a TLS
  failure are not retryable: fix the configuration.
* ``rejected``: a blocked bot, an unknown chat and the other 4xx.
* ``unknown``: a 5xx, a timeout after the request may have been written, a redirect, or a
  malformed success body. Never retried.

The bot token is part of the request URL, so it is never logged and no exception text is kept.
"""

from __future__ import annotations

import math
import re

import requests
from urllib3.exceptions import NewConnectionError

from . import Result
from . import result as _result

DEFAULT_API_URL = "https://api.telegram.org"
MAX_TEXT_UTF16_UNITS = 4096
MAX_RETRY_AFTER = 3600
_CHAT_ID_LIMIT = 2**52
_CONTROL = re.compile(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f]")


def send(settings: dict, chat_id: str, text: str, reply_markup: dict | None = None) -> Result:
	"""Send one message. ``settings``: ``telegram_bot_token`` and optionally ``telegram_api_url``.
	``reply_markup`` is passed to Telegram as it is. Never raises."""
	try:
		try:
			chat = int(chat_id)
		except (TypeError, ValueError):
			chat = 0
		if chat == 0 or abs(chat) >= _CHAT_ID_LIMIT:
			return _result("rejected", "invalid_chat_id", "chat_not_found")
		if not text.strip() or _CONTROL.search(text):
			return _result("rejected", "invalid_text", "text_rejected")
		if len(text.encode("utf-16-le")) // 2 > MAX_TEXT_UTF16_UNITS:
			return _result("rejected", "text_too_long", "text_rejected")
		payload = {"chat_id": chat, "text": text, "link_preview_options": {"is_disabled": True}}
		if reply_markup is not None:
			payload["reply_markup"] = reply_markup
		url = f"{(settings.get('telegram_api_url') or DEFAULT_API_URL).rstrip('/')}/bot{settings['telegram_bot_token']}/sendMessage"
		with requests.Session() as session:
			session.trust_env = False  # never pick up proxies from the environment
			# A redirect must never forward the token-bearing URL or the message to another origin.
			response = session.post(url, json=payload, timeout=(5, 15), allow_redirects=False)
		return _classify(response, chat)
	except requests.exceptions.ConnectTimeout:
		return _result("not_sent", "connect_timeout", "provider_unavailable", retryable=True)
	except requests.exceptions.Timeout:
		return _result("unknown", "timeout", "timeout")
	except requests.exceptions.SSLError:
		return _result("not_sent", "tls_error", "provider_config")
	except requests.exceptions.ConnectionError as exc:
		inner = exc.args[0] if exc.args else None
		if isinstance(getattr(inner, "reason", inner), NewConnectionError):
			return _result("not_sent", "conn_refused", "provider_unavailable", retryable=True)
		return _result("unknown", "transport_error", "malformed_response")
	except Exception:  # never raise, and never let str(exc) leak the token-bearing URL
		return _result("unknown", "adapter_error", "interrupted")


def _classify(response: requests.Response, chat: int) -> Result:
	status = response.status_code
	tag = f"tg_{status}"
	try:
		body = response.json()
	except ValueError:
		body = None
	body = body if isinstance(body, dict) else None

	if 500 <= status <= 599:
		return _result("unknown", tag, "provider_server_error")
	if status == 200:
		message = body.get("result") if body else None
		message_id = message.get("message_id") if isinstance(message, dict) else None
		chat_id = (message.get("chat") or {}).get("id") if isinstance(message, dict) else None
		if (
			body is None
			or body.get("ok") is not True
			or type(message_id) is not int
			or message_id <= 0
			or chat_id != chat
		):
			return _result("unknown", tag, "malformed_response")
		return Result("sent", tag, provider_message_id=str(message_id))
	if body is not None and body.get("ok") is True:
		return _result("unknown", tag, "malformed_response")  # ok:true with a non-200 status
	if status == 429:
		params = body.get("parameters") if body else None
		wait = params.get("retry_after") if isinstance(params, dict) else None
		if isinstance(wait, bool) or not isinstance(wait, int | float) or not math.isfinite(wait) or wait < 0:
			wait = None
		return _result(
			"not_sent",
			tag,
			"rate_limited",
			retryable=True,
			retry_after=None if wait is None else min(math.ceil(wait), MAX_RETRY_AFTER),
		)
	if status in (401, 404):  # a bad or revoked bot token
		return _result("not_sent", tag, "provider_auth")
	if 400 <= status <= 499:
		# The description is matched, never copied: it can contain the chat or the text.
		description = str(body.get("description", "")).lower() if body else ""
		if status == 403 and ("blocked by the user" in description or "kicked" in description):
			return _result("rejected", tag, "recipient_blocked_bot")
		if status == 403 and ("initiate conversation" in description or "deactivated" in description):
			return _result("rejected", tag, "chat_not_found")
		if (
			"chat not found" in description
			or "peer_id_invalid" in description
			or "user not found" in description
		):
			return _result("rejected", tag, "chat_not_found")
		if (
			"too long" in description
			or "text must be non-empty" in description
			or "text is empty" in description
		):
			return _result("rejected", tag, "text_rejected")
		return _result("rejected", tag, "provider_rejected")
	return _result("unknown", tag, "malformed_response")  # 1xx/3xx: redirects are never followed


__all__ = ["send"]
