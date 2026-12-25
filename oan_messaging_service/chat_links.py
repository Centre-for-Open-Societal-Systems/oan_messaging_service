"""Telegram by phone number: the phone-to-chat links, pulled from the OAN Campaigns site that runs the bot.

Campaigns serves them at ``GET /v1/bot/chat-links`` on their API gateway as a phone fingerprint (an
HMAC, never the number) and a chat id. This site keeps them in **OAN Telegram Link** and matches a phone
by the same HMAC. ``sync`` pulls what changed, ``sync_full`` walks every link and drops the ones gone
from the source. A person who stopped, was unlinked or is unreachable has no row.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Any

import frappe
import requests
from frappe.utils import now_datetime
from frappe.utils.password import get_decrypted_password

from .outbox import SETTINGS, settings
from .sms import clean_mobile

DOCTYPE = "OAN Telegram Link"
# The gateway path: APISIX serves /v1/... and rewrites it to Frappe's /api/v1/...
PATH = "/v1/bot/chat-links"
PAGE_SIZE = 500
TIMEOUT = (5, 30)
#: A phone with no link makes at most one extra pull per this many seconds.
MISS_PULL_SECONDS = 60
_MISS_CACHE_KEY = "oan_telegram_link_miss_pull"


def _log(message: str) -> None:
	# Never the URL, a header, a phone number or a chat id.
	frappe.logger("oan_messaging_service").warning("chat links: %s", message)


def _key_bytes(raw: str) -> bytes:
	"""The HMAC key as OAN Campaigns derives it from Bot Contact Ref Key."""
	try:
		decoded = base64.b64decode(raw, validate=True)
		if len(decoded) >= 16:
			return decoded
	except Exception:
		pass
	return raw.encode("utf-8")


def fingerprint(e164: str, key: str) -> str:
	"""The same HMAC-SHA256 of ``phone:<E.164>`` that OAN Campaigns stores as ``registered_phone_fp``."""
	return hmac.new(_key_bytes(key), f"phone:{e164}".encode(), hashlib.sha256).hexdigest()


def _link_key(phone_fp: str, chat_id: str) -> str:
	return hashlib.sha256(f"{phone_fp}:{chat_id}".encode()).hexdigest()


def _source(cfg: dict[str, Any]) -> bool:
	return bool(
		cfg.get("chat_link_source_url") and cfg.get("chat_link_api_key") and cfg.get("chat_link_api_secret")
	)


def _fetch(cfg: dict[str, Any], cursor: str | None) -> dict[str, Any] | None:
	"""One page from campaigns, or None (logged by status or exception type only)."""
	url = cfg["chat_link_source_url"].rstrip("/") + PATH
	params = {"limit": PAGE_SIZE}
	if cursor:
		params["cursor"] = cursor
	headers = {"Authorization": f"token {cfg['chat_link_api_key']}:{cfg['chat_link_api_secret']}"}
	try:
		with requests.Session() as session:
			session.trust_env = False
			response = session.get(
				url, params=params, headers=headers, timeout=TIMEOUT, allow_redirects=False
			)
		if response.status_code != 200:
			_log(f"source answered HTTP {response.status_code}")
			return None
		body = response.json()
	except Exception as exc:
		_log(f"source not reached ({type(exc).__name__})")
		return None
	data = body.get("data", body) if isinstance(body, dict) else None
	return data if isinstance(data, dict) and isinstance(data.get("items"), list) else None


def _store(item: dict[str, Any], pulled_at) -> str | None:
	"""Add or refresh one link, or remove it when the person cannot be messaged. Returns its key."""
	phone_fp, chat_id = item.get("phone_fp"), str(item.get("chat_id") or "")
	if not phone_fp or not chat_id.lstrip("-").isdigit():
		return None
	key = _link_key(phone_fp, chat_id)
	exists = frappe.db.exists(DOCTYPE, key)
	if not item.get("deliverable"):
		if exists:
			frappe.delete_doc(DOCTYPE, key, ignore_permissions=True, force=True)
		return None
	doc = frappe.get_doc(DOCTYPE, key) if exists else frappe.new_doc(DOCTYPE)
	doc.link_key = key
	doc.phone_fp = phone_fp
	doc.chat_id = chat_id
	doc.kind = item.get("kind")
	doc.source_updated_at = item.get("updated_at")
	doc.seen_at = pulled_at
	doc.save(ignore_permissions=True)
	return key


def _pull(full: bool) -> int:
	cfg = settings()
	if not _source(cfg):
		return 0
	cursor = None if full else frappe.db.get_single_value(SETTINGS, "chat_link_cursor")
	started = now_datetime()
	stored = 0
	while True:
		page = _fetch(cfg, cursor)
		if page is None:
			return stored  # keep what was pulled; the cursor only moves past committed pages
		for item in page["items"]:
			if isinstance(item, dict) and _store(item, started):
				stored += 1
		cursor = page.get("next_cursor") or cursor
		frappe.db.set_single_value(SETTINGS, "chat_link_cursor", cursor)
		frappe.db.commit()  # nosemgrep -- a scheduled pull commits each page it stored
		if not page.get("has_more"):
			break
	if full:
		frappe.db.delete(DOCTYPE, {"seen_at": ("<", started)})
		frappe.db.commit()  # nosemgrep -- a scheduled pull commits its own work
	return stored


def sync() -> int:
	"""Pull the links that changed since the last pull. Never raises."""
	try:
		return _pull(full=False)
	except Exception as exc:
		_log(f"pull failed ({type(exc).__name__})")
		return 0


def sync_full() -> int:
	"""Walk every link and drop the ones the source no longer has. Never raises."""
	try:
		return _pull(full=True)
	except Exception as exc:
		_log(f"full pull failed ({type(exc).__name__})")
		return 0


def _lookup(fps: set[str]) -> dict[str, list[str]]:
	found: dict[str, list[str]] = {}
	if not fps:
		return found
	for row in frappe.get_all(DOCTYPE, filters={"phone_fp": ["in", list(fps)]}, fields=["name", "phone_fp"]):
		chat_id = get_decrypted_password(DOCTYPE, row.name, "chat_id", raise_exception=False)
		if chat_id:
			found.setdefault(row.phone_fp, []).append(chat_id)
	return found


def chats_for(phones: list[Any]) -> list[list[str]]:
	"""The chat ids to message for each phone, in order: none when the number is invalid or the person
	is not linked, several when more than one linked chat holds that number.

	A phone with no link makes one extra pull (at most one a minute) so a link made a moment ago works.
	"""
	cfg = settings()
	key = cfg.get("phone_lookup_key")
	if not key:
		_log("Phone Lookup Key is not set")
		return [[] for _ in phones]
	fps = [(fingerprint(e164, key) if (e164 := clean_mobile(str(p))) else None) for p in phones]
	found = _lookup({fp for fp in fps if fp})
	if (
		any(fp and fp not in found for fp in fps)
		and _source(cfg)
		and not frappe.cache.get_value(_MISS_CACHE_KEY)
	):
		frappe.cache.set_value(_MISS_CACHE_KEY, 1, expires_in_sec=MISS_PULL_SECONDS)
		if sync():
			found = _lookup({fp for fp in fps if fp})
	return [list(found.get(fp, [])) if fp else [] for fp in fps]
