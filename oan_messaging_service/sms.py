"""SMS rules: a text must fit the allowed number of SMS parts, and a recipient must be a valid mobile number."""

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


#: Longest SMS 8028 is asked to carry: parts joined on the phone into one message.
MAX_PARTS = 3


def sms_parts(text: str) -> int:
	"""How many SMS parts ``text`` takes: one part holds 160 GSM-7 septets (extension characters
	count 2) or 70 UTF-16 units when any character is outside GSM-7; a longer text is split into
	parts of 153 or 67."""
	if all(c in GSM7_BASIC or c in GSM7_EXTENSION for c in text):
		sizes = [2 if c in GSM7_EXTENSION else 1 for c in text]
		single, per_part = 160, 153
	else:
		sizes = [len(c.encode("utf-16-le")) // 2 for c in text]
		single, per_part = 70, 67
	if sum(sizes) <= single:
		return 1
	parts, room = 1, per_part
	for size in sizes:
		if size > room:
			parts, room = parts + 1, per_part
		room -= size
	return parts


def fits_one_sms(text: str) -> bool:
	"""Whether ``text`` fits one SMS part. For OTPs, which are kept to a single part."""
	return sms_parts(text) == 1


def fits_sms(text: str) -> bool:
	"""Whether ``text`` takes at most ``MAX_PARTS`` parts."""
	return sms_parts(text) <= MAX_PARTS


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
