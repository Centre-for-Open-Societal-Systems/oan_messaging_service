"""Unit tests for SMS part counting (GSM-7, extension characters, and Unicode)."""

from __future__ import annotations

import unittest

from oan_messaging_service import sms


class TestSmsParts(unittest.TestCase):
	def test_gsm7_boundaries(self):
		self.assertEqual(sms.sms_parts(""), 1)
		self.assertEqual(sms.sms_parts("a" * 160), 1)
		self.assertTrue(sms.fits_one_sms("a" * 160))
		self.assertEqual(sms.sms_parts("a" * 161), 2)
		self.assertFalse(sms.fits_one_sms("a" * 161))
		self.assertEqual(sms.sms_parts("a" * 306), 2)
		self.assertEqual(sms.sms_parts("a" * 307), 3)
		self.assertEqual(sms.sms_parts("a" * 459), 3)
		self.assertTrue(sms.fits_sms("a" * 459))
		self.assertEqual(sms.sms_parts("a" * 460), 4)
		self.assertFalse(sms.fits_sms("a" * 460))

	def test_gsm7_extension_characters(self):
		# Extension characters count 2 septets each: 80 * 2 = 160 fits 1 part; 81 * 2 = 162 -> 2 parts.
		self.assertEqual(sms.sms_parts("€" * 80), 1)
		self.assertEqual(sms.sms_parts("€" * 81), 2)
		# Extension character cannot be split across a 153-septet part boundary:
		# 152 basic chars + "€" (2 septets) + 152 basic chars = 306 septets, but "€" starts part 2
		# -> part 1 has 152 septets, part 2 has 2 + 151 = 153 septets, part 3 has 1 septet -> 3 parts!
		text = ("a" * 152) + "€" + ("a" * 152)
		self.assertEqual(sms.sms_parts(text), 3)
		# Whereas 151 basic + "€" (153) + 153 basic = 306 septets fits cleanly in 2 parts.
		self.assertEqual(sms.sms_parts(("a" * 151) + "€" + ("a" * 153)), 2)

	def test_unicode_boundaries(self):
		# Amharic character is outside GSM-7 -> 70 / 67 UTF-16 units per part.
		self.assertEqual(sms.sms_parts("ሰ" * 70), 1)
		self.assertTrue(sms.fits_one_sms("ሰ" * 70))
		self.assertEqual(sms.sms_parts("ሰ" * 71), 2)
		self.assertFalse(sms.fits_one_sms("ሰ" * 71))
		self.assertEqual(sms.sms_parts("ሰ" * 134), 2)
		self.assertEqual(sms.sms_parts("ሰ" * 135), 3)
		self.assertEqual(sms.sms_parts("ሰ" * 201), 3)
		self.assertTrue(sms.fits_sms("ሰ" * 201))
		self.assertEqual(sms.sms_parts("ሰ" * 202), 4)
		self.assertFalse(sms.fits_sms("ሰ" * 202))
		# Surrogate pair (2 UTF-16 units) cannot be split across a 67-unit boundary.
		self.assertEqual(sms.sms_parts(("ሰ" * 66) + "😀" + ("ሰ" * 66)), 3)
