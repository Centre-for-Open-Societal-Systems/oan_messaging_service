"""SMS rules: a text must fit one SMS part, and a recipient must be a valid mobile number."""

import re
from collections.abc import Iterable
from typing import Any

import frappe
import phonenumbers
from frappe.utils import cint

GSM7_BASIC = frozenset(
	"@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
	"¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXTENSION = frozenset("^{}\\[~]|€\f")


def fits_one_sms(text: str) -> bool:
	"""One part holds 160 GSM-7 septets (extension characters count 2), or 70 UTF-16 units
	when any character is outside GSM-7. 8028's multi-part limits are unconfirmed, so a longer
	text is refused."""
	if all(c in GSM7_BASIC or c in GSM7_EXTENSION for c in text):
		return sum(2 if c in GSM7_EXTENSION else 1 for c in text) <= 160
	return sum(len(c.encode("utf-16-le")) // 2 for c in text) <= 70


def clean_mobile(raw: str | None) -> str | None:
	"""``raw`` in E.164 form if it is a valid mobile number, else None.

	A number without a country code is read in the country set in System Settings.
	"""
	country = frappe.get_system_settings("country")
	region = (frappe.db.get_value("Country", country, "code") or "").upper() or None
	try:
		number = phonenumbers.parse(raw or "", region)
	except phonenumbers.NumberParseException:
		return None
	mobile = (phonenumbers.PhoneNumberType.MOBILE, phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE)
	if not phonenumbers.is_valid_number(number) or phonenumbers.number_type(number) not in mobile:
		return None
	return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def parse_allowed_recipients(raw: str | Iterable[str] | None) -> set[str]:
	"""Normalize comma/newline/semicolon-separated numbers (or an iterable) to E.164."""
	if not raw:
		return set()
	items = re.split(r"[\s,;]+", raw) if isinstance(raw, str) else raw
	allowed: set[str] = set()
	for item in items:
		cleaned = clean_mobile(str(item).strip())
		if cleaned:
			allowed.add(cleaned)
	return allowed


def is_recipient_allowed(e164: str, cfg: dict[str, Any]) -> bool:
	"""True when ``send_to_all_numbers`` is on, or ``e164`` is in ``allowed_recipients``."""
	if cint(cfg.get("send_to_all_numbers")):
		return True
	return e164 in parse_allowed_recipients(cfg.get("allowed_recipients"))
