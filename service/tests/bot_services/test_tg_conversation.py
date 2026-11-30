"""The bot's conversation without RapidPro: onboarding, farmer and staff linking, Updates
on/off, Stop and everything else. Driven through the webhook and the worker; replies read
from the fake OAN Messaging (contract 3.4.0)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from botenv import Tg
from botsupport import Farmer, sensitive

from oan_bot_services import text_keys as tk


async def test_start_language_privacy_notice_and_main_menu(tg: Tg) -> None:
    chat = 700002001
    r = await tg.say(chat, "/start")
    assert r["text"] == tg.text(tk.ONBOARDING_CHOOSE_LANGUAGE)
    r = await tg.say(chat, tg.label(tk.BTN_LANG_AM))
    st = tg.deps.settings
    assert r["text"] == tg.text(tk.ONBOARDING_PRIVACY_NOTICE, "am", retention_days=90, log_days=30)
    assert st.stopped_retention_days == 90 and st.update_id_days == 30
    assert r["reply_markup"] == {
        "keyboard": [
            [{"text": tg.label(tk.BTN_LINK_FARMER_ID, "am")},
             {"text": tg.label(tk.BTN_STAFF, "am")}],
            [{"text": tg.label(tk.BTN_PARTNER, "am")}],
            [{"text": tg.label(tk.BTN_UPDATES_TOGGLE, "am")},
             {"text": tg.label(tk.BTN_STOP_UPDATES, "am")}],
        ],
        "one_time": True,
        "resize": True,
    }
    assert r["purpose"] == "transactional"
    [(language, subscriber)] = await tg.q("SELECT language, subscriber_id FROM contacts")
    assert language == "am" and subscriber is not None
    # Every reply after that is in Amharic.
    r = await tg.say(chat, "hello?")
    assert r["text"] == tg.text(tk.COMMON_NOT_READ, "am")


async def test_anything_else_gets_the_fixed_reply(tg: Tg) -> None:
    chat = 700002002
    for text in ("When will it rain?", None):
        r = await tg.say(chat, text)
        assert r["text"] == tg.text(tk.COMMON_NOT_READ)
        assert r["reply_markup"]["keyboard"][0][0]["text"] == tg.label(tk.BTN_LINK_FARMER_ID)
    r = await tg.say(chat, "/menu")
    assert r["text"] == tg.text(tk.MENU_MAIN)


async def test_a_step_expires_after_thirty_minutes(tg: Tg) -> None:
    chat = 700002003
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    tg.clock.now += timedelta(minutes=31)
    r = await tg.say(chat, "FR-TEST-2003")
    assert r["text"] == tg.text(tk.COMMON_SESSION_EXPIRED)
    assert await tg.q("SELECT count(*) FROM conversations") == [(0,)]


async def test_farmer_linking_success_creates_link_and_subscription(tg: Tg) -> None:
    chat = 700002004
    await tg.onboard(chat)
    tg.up.farmers["FR-TEST-2004"] = Farmer("FR-TEST-2004", "+251900002004", "ET01010101")
    sensitive("FR-TEST-2004", "+251900002004", "900002004")
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    r = await tg.say(chat, "FR-TEST-2004")
    assert r["reply_markup"]["keyboard"][0] == [
        {"text": tg.label(tk.BTN_SHARE_PHONE), "request_contact": True}
    ]
    # The farmer types instead of tapping: asked again.
    r = await tg.say(chat, "0900002004")
    assert r["text"] == tg.text(tk.LINK_ASK_CONTACT)
    r = await tg.say(chat, contact={"user_id": chat, "phone_number": "0900002099"})
    assert r["text"] == tg.text(tk.LINK_CODE_SENT, masked_phone="04")
    # Auth got the REGISTERED phone; Bot Services sent no SMS and no text to that number.
    [otp] = tg.up.otps.values()
    assert otp["phone"] == "+251900002004"
    assert all(m["body"]["chat_id"] == chat for m in tg.up.oan_messages.values())
    r = await tg.say(chat, tg.up.otp_code)
    assert r["text"] == tg.text(tk.LINK_DONE)
    [(fid, uuid_, same, linked_phone)] = await tg.q(
        "SELECT farmer_id, contact_uuid, same_number, linked_phone FROM farmer_links")
    assert fid == "FR-TEST-2004" and uuid_ is None and same is False and linked_phone
    [(state, on, sub_chat, lang)] = await tg.q(
        "SELECT state, updates_on, chat_id, language FROM subscriptions")
    assert (state, on, sub_chat, lang) == ("active", True, chat, "en")
    # No code is kept anywhere once handled.
    for table in ("telegram_updates", "conversations", "outbox"):
        assert await tg.q(f"SELECT count(*) FROM {table}") == [(0,)], table  # noqa: S608


async def test_someone_elses_contact_is_refused(tg: Tg) -> None:
    chat = 700002005
    tg.up.farmers["FR-TEST-2005"] = Farmer("FR-TEST-2005", "+251900002005", "ET01010101")
    sensitive("FR-TEST-2005", "+251900002005")
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    await tg.say(chat, "FR-TEST-2005")
    r = await tg.say(chat, contact={"user_id": 700002999, "phone_number": "+251900002005"})
    assert r["text"] == tg.text(tk.LINK_NOT_OWN_CONTACT)
    r = await tg.say(chat, contact={"phone_number": "+251900002005"})  # no user id at all
    assert r["text"] == tg.text(tk.LINK_NOT_OWN_CONTACT)
    assert tg.up.otps == {}


async def test_unknown_or_malformed_farmer_id(tg: Tg) -> None:
    chat = 700002006
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    await tg.say(chat, "FR-TEST-NOPE")
    sensitive("FR-TEST-NOPE")
    r = await tg.say(chat, contact={"user_id": chat, "phone_number": "+251900002006"})
    assert r["text"] == tg.text(tk.LINK_NOT_FOUND)
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    r = await tg.say(chat, "not an id!")
    assert r["text"] == tg.text(tk.LINK_NOT_FOUND)
    assert tg.up.otps == {}


async def _to_code_step(tg: Tg, chat: int, fid: str, phone: str) -> None:
    tg.up.farmers[fid] = Farmer(fid, phone, "ET01010101")
    sensitive(fid, phone, phone[-9:])
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    await tg.say(chat, fid)
    r = await tg.say(chat, contact={"user_id": chat, "phone_number": phone})
    assert r["text"] == tg.text(tk.LINK_CODE_SENT, masked_phone=phone[-2:])


async def test_wrong_code_then_right_code(tg: Tg) -> None:
    chat = 700002007
    await _to_code_step(tg, chat, "FR-TEST-2007", "+251900002007")
    r = await tg.say(chat, "000000")
    assert r["text"] == tg.text(tk.LINK_CODE_INVALID)
    r = await tg.say(chat, "abc")  # not a code: not counted
    assert r["text"] == tg.text(tk.LINK_CODE_INVALID)
    assert await tg.q("SELECT count(*) FROM link_failures") == [(1,)]
    r = await tg.say(chat, tg.up.otp_code)
    assert r["text"] == tg.text(tk.LINK_DONE)
    assert await tg.q("SELECT count(*) FROM link_failures") == [(0,)]


async def test_expired_code(tg: Tg) -> None:
    chat = 700002008
    await _to_code_step(tg, chat, "FR-TEST-2008", "+251900002008")
    tg.clock.now += timedelta(minutes=11)  # Auth said 600 s; the step (30 min) still runs
    r = await tg.say(chat, tg.up.otp_code)
    assert r["text"] == tg.text(tk.LINK_CODE_EXPIRED)
    assert await tg.q("SELECT count(*) FROM subscriptions") == [(0,)]
    # Auth itself may also say expired.
    chat2 = 700002018
    await _to_code_step(tg, chat2, "FR-TEST-2018", "+251900002018")
    for otp in tg.up.otps.values():
        otp["expired"] = True
    r = await tg.say(chat2, tg.up.otp_code)
    assert r["text"] == tg.text(tk.LINK_CODE_EXPIRED)


async def test_five_wrong_codes_lock_linking_for_an_hour(tg: Tg) -> None:
    chat = 700002009
    await _to_code_step(tg, chat, "FR-TEST-2009", "+251900002009")
    for _ in range(4):
        assert (await tg.say(chat, "000000"))["text"] == tg.text(tk.LINK_CODE_INVALID)
    assert (await tg.say(chat, "000000"))["text"] == tg.text(tk.LINK_LOCKED)
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    await tg.say(chat, "FR-TEST-2009")
    r = await tg.say(chat, contact={"user_id": chat, "phone_number": "+251900002009"})
    assert r["text"] == tg.text(tk.LINK_LOCKED)
    tg.clock.now += timedelta(hours=1, minutes=1)
    await _to_code_step(tg, chat, "FR-TEST-2009", "+251900002009")


async def test_replacement_links(tg: Tg) -> None:
    a, b = 700002010, 700002011
    await tg.link(a, "FR-TEST-2010", "+251900002010")
    # Same Farmer ID from a new chat: the old chat's link and subscription go.
    await tg.link(b, "FR-TEST-2010", "+251900002010")
    assert await tg.q("SELECT chat_id, farmer_id FROM subscriptions") == [(b, "FR-TEST-2010")]
    assert await tg.q("SELECT contact_ref FROM farmer_links") == [(tg.ref(b),)]
    # Same chat, a new Farmer ID: one link per chat.
    await tg.link(b, "FR-TEST-2011", "+251900002011", onboard=False)
    assert await tg.q("SELECT chat_id, farmer_id FROM subscriptions") == [(b, "FR-TEST-2011")]
    assert await tg.q("SELECT count(*) FROM farmer_links") == [(1,)]


async def test_auth_down_keeps_the_step(tg: Tg) -> None:
    chat = 700002012
    tg.up.farmers["FR-TEST-2012"] = Farmer("FR-TEST-2012", "+251900002012", "ET01010101")
    sensitive("FR-TEST-2012", "+251900002012")
    await tg.say(chat, tg.label(tk.BTN_LINK_FARMER_ID))
    await tg.say(chat, "FR-TEST-2012")
    tg.up.down.add("auth")
    r = await tg.say(chat, contact={"user_id": chat, "phone_number": "+251900002012"})
    assert r["text"] == tg.text(tk.COMMON_UNAVAILABLE)
    tg.up.down.discard("auth")
    r = await tg.say(chat, contact={"user_id": chat, "phone_number": "+251900002012"})
    assert r["text"] == tg.text(tk.LINK_CODE_SENT, masked_phone="12")
    tg.up.down.add("auth")
    r = await tg.say(chat, tg.up.otp_code)
    assert r["text"] == tg.text(tk.COMMON_UNAVAILABLE)
    tg.up.down.discard("auth")
    r = await tg.say(chat, tg.up.otp_code)
    assert r["text"] == tg.text(tk.LINK_DONE)


async def _staff_to_code_step(tg: Tg, chat: int, phone: str) -> dict[str, Any]:
    r = await tg.say(chat, tg.label(tk.BTN_STAFF))
    assert r["text"] == tg.text(tk.STAFF_ASK_CONTACT)
    assert r["reply_markup"]["keyboard"][0][0]["request_contact"] is True
    return await tg.say(chat, contact={"user_id": chat, "phone_number": phone})


async def test_staff_own_number_equal_to_the_registered_mobile_links_without_a_code(
    tg: Tg,
) -> None:
    chat, mobile = 700002013, "+251900002013"
    sensitive(mobile, mobile[-9:])
    tg.up.add_staff("DA-TEST-013", "development_agent", mobile)
    r = await _staff_to_code_step(tg, chat, mobile)
    assert r["text"] == tg.text(tk.STAFF_LINKED, role_name=tk.ROLE_KEYS["development_agent"])
    assert "Development Agent" in r["text"]
    assert tg.up.otps == {}  # no SMS code
    assert tg.up.staff_links_made == []
    assert await tg.q("SELECT da_ref, role, contact_uuid FROM staff_links") == [
        ("DA-TEST-013", "development_agent", None)]
    assert await tg.q("SELECT count(*) FROM staff_link_requests") == [(0,)]


async def test_staff_found_by_telegram_number_gets_the_code_on_the_registered_mobile(
    tg: Tg,
) -> None:
    chat, mobile, telegram_number = 700002020, "+251900002020", "+251900002120"
    tg.up.add_staff("SUP-TEST-020", "supervisor", mobile, telegram_number=telegram_number)
    r = await _staff_to_code_step(tg, chat, telegram_number)
    assert r["text"] == tg.text(tk.STAFF_CODE_SENT, masked_phone=mobile[-2:])
    [otp] = tg.up.otps.values()
    assert otp["phone"] == mobile  # never the shared Telegram number
    r = await tg.say(chat, tg.up.otp_code)
    assert r["text"] == tg.text(tk.STAFF_LINKED, role_name=tk.ROLE_KEYS["supervisor"])
    assert await tg.q("SELECT register, position, used FROM staff_link_requests") == [
        ("DA", "SUPERVISOR", True)]


async def test_staff_unknown_number_gets_no_code(tg: Tg) -> None:
    chat = 700002021
    def lookups() -> int:
        return sum(1 for _m, _h, path in tg.up.calls if path.endswith("/staff-lookup"))

    r = await _staff_to_code_step(tg, chat, "+251900002021")
    assert r["text"] == tg.text(tk.STAFF_NOT_FOUND)
    assert tg.up.otps == {}
    assert lookups() == 1
    # A number outside Ethiopia is not looked up at all.
    r = await _staff_to_code_step(tg, chat, "+15550100")
    assert r["text"] == tg.text(tk.STAFF_NOT_FOUND)
    assert lookups() == 1


async def test_staff_not_found_then_types_the_registered_number(tg: Tg) -> None:
    """A Telegram number outside the directory (here a foreign one): the bot stays in the
    step, the person types their registered number, and the code goes to that registered
    mobile, never to the Telegram number."""
    chat, mobile = 700002024, "+251900002024"
    tg.up.add_staff("DA-TEST-024", "development_agent", mobile)
    r = await _staff_to_code_step(tg, chat, "+919800000024")
    assert r["text"] == tg.text(tk.STAFF_NOT_FOUND)
    assert r["reply_markup"]["keyboard"][0][0]["request_contact"] is True
    r = await tg.say(chat, "0900 002 024")  # typed, with spaces
    assert r["text"] == tg.text(tk.STAFF_CODE_SENT, masked_phone=mobile[-2:])
    [otp] = tg.up.otps.values()
    assert otp["phone"] == mobile
    r = await tg.say(chat, tg.up.otp_code)
    assert r["text"] == tg.text(tk.STAFF_LINKED, role_name=tk.ROLE_KEYS["development_agent"])
    assert await tg.q("SELECT count(*) FROM link_failures") == [(0,)]


async def test_typed_numbers_not_found_lock_after_five_in_an_hour(tg: Tg) -> None:
    chat = 700002025
    tg.up.add_staff("DA-TEST-025", "development_agent", "+251900002025")
    await tg.say(chat, tg.label(tk.BTN_STAFF))
    assert (await tg.say(chat, "hello"))["text"] == tg.text(tk.STAFF_ASK_CONTACT)  # not a number
    for n in range(4):
        r = await tg.say(chat, f"09000099{n:02d}")
        assert r["text"] == tg.text(tk.STAFF_NOT_FOUND)
    assert (await tg.say(chat, "0900009904"))["text"] == tg.text(tk.STAFF_LOCKED)
    await tg.say(chat, tg.label(tk.BTN_STAFF))
    assert (await tg.say(chat, "0900002025"))["text"] == tg.text(tk.STAFF_LOCKED)
    assert tg.up.otps == {}
    tg.clock.now += timedelta(hours=1, minutes=1)
    await tg.say(chat, tg.label(tk.BTN_STAFF))
    r = await tg.say(chat, "0900002025")
    assert r["text"] == tg.text(tk.STAFF_CODE_SENT, masked_phone="25")


async def test_staff_must_share_their_own_contact(tg: Tg) -> None:
    chat = 700002022
    tg.up.add_staff("DA-TEST-022", "development_agent", "+251900002022")
    await tg.say(chat, tg.label(tk.BTN_STAFF))
    r = await tg.say(chat, contact={"user_id": 700009999, "phone_number": "+251900002022"})
    assert r["text"] == tg.text(tk.LINK_NOT_OWN_CONTACT)
    assert tg.up.otps == {}


async def test_staff_wrong_codes_then_lockout_and_expired_code(tg: Tg) -> None:
    chat, mobile, telegram_number = 700002014, "+251900002014", "+251900002114"
    tg.up.add_staff("DA-TEST-014", "development_agent", mobile, telegram_number=telegram_number)
    await _staff_to_code_step(tg, chat, telegram_number)
    assert (await tg.say(chat, "abc"))["text"] == tg.text(tk.STAFF_CODE_INVALID)  # not counted
    for _ in range(4):
        assert (await tg.say(chat, "000000"))["text"] == tg.text(tk.STAFF_CODE_INVALID)
    assert (await tg.say(chat, "000000"))["text"] == tg.text(tk.STAFF_LOCKED)
    r = await _staff_to_code_step(tg, chat, telegram_number)
    assert r["text"] == tg.text(tk.STAFF_LOCKED)
    tg.clock.now += timedelta(hours=1, minutes=1)
    await _staff_to_code_step(tg, chat, telegram_number)
    tg.clock.now += timedelta(minutes=11)  # Auth said 600 s
    assert (await tg.say(chat, tg.up.otp_code))["text"] == tg.text(tk.STAFF_CODE_EXPIRED)
    assert await tg.q("SELECT count(*) FROM staff_links") == [(0,)]


async def test_staff_code_requests_are_rate_limited_by_auth(tg: Tg) -> None:
    chat, mobile = 700002023, "+251900002023"
    tg.up.add_staff("DA-TEST-023", "development_agent", mobile)

    async def type_number() -> dict[str, Any]:
        await tg.say(chat, tg.label(tk.BTN_STAFF))
        return await tg.say(chat, "0900002023")  # typed: a code is needed

    for _ in range(3):
        r = await type_number()
        assert r["text"] == tg.text(tk.STAFF_CODE_SENT, masked_phone=mobile[-2:])
    assert (await type_number())["text"] == tg.text(tk.STAFF_RATE_LIMITED)


async def test_staff_link_when_the_da_backend_is_down(tg: Tg) -> None:
    chat = 700002015
    tg.up.add_staff("DA-TEST-015", "development_agent", "+251900002015")
    await tg.say(chat, tg.label(tk.BTN_STAFF))
    tg.up.down.add("da")
    r = await tg.say(chat, contact={"user_id": chat, "phone_number": "+251900002015"})
    assert r["text"] == tg.text(tk.COMMON_UNAVAILABLE)
    assert await tg.q("SELECT count(*) FROM link_failures") == [(0,)]


async def test_updates_toggle_needs_a_link(tg: Tg) -> None:
    chat = 700002016
    assert (await tg.say(chat, tg.label(tk.BTN_UPDATES_TOGGLE)))["text"] == tg.text(tk.LINK_INVITE)
    await tg.link(chat, "FR-TEST-2016", "+251900002016")
    assert (await tg.say(chat, tg.label(tk.BTN_UPDATES_TOGGLE)))["text"] == tg.text(tk.UPDATES_OFF)
    assert await tg.q("SELECT updates_on, state, stopped_at FROM subscriptions") == [
        (False, "active", None)]  # kept while reachable, no deletion clock
    assert (await tg.say(chat, tg.label(tk.BTN_UPDATES_TOGGLE)))["text"] == tg.text(tk.UPDATES_ON)
    assert await tg.q("SELECT updates_on FROM subscriptions") == [(True,)]


async def test_farmer_stop_turns_updates_off_and_keeps_the_link(tg: Tg) -> None:
    chat = 700002017
    await tg.link(chat, "FR-TEST-2017", "+251900002017")
    r = await tg.say(chat, tg.label(tk.BTN_STOP_UPDATES))
    assert r["text"] == tg.text(tk.STOP_UPDATES_STOPPED, retention_days=90)
    assert r["reply_markup"] == {"remove_keyboard": True}
    [(on, state, stopped_at)] = await tg.q(
        "SELECT updates_on, state, stopped_at FROM subscriptions")
    assert (on, state, stopped_at) == (False, "stopped", tg.clock.now)
    assert await tg.q("SELECT count(*) FROM farmer_links") == [(1,)]
    # /stop again keeps the first time (the retention clock does not restart).
    tg.clock.now += timedelta(days=1)
    await tg.say(chat, "/stop")
    assert (await tg.q("SELECT stopped_at FROM subscriptions"))[0][0] == stopped_at


async def test_staff_stop_keeps_work_messages(tg: Tg) -> None:
    chat, mobile = 700002019, "+251900002019"
    tg.up.add_staff("DA-TEST-019", "development_agent", mobile)
    await _staff_to_code_step(tg, chat, mobile)  # own number: linked at once
    r = await tg.say(chat, "/stop")
    assert r["text"] == tg.text(tk.STOP_STAFF)
    assert len(tg.up.replies(chat)) == 3  # ask contact, linked, the staff Stop reply
    assert await tg.q("SELECT count(*) FROM staff_links") == [(1,)]


async def test_stop_without_a_link_marks_the_chat_for_deletion(tg: Tg) -> None:
    chat = 700002020
    await tg.onboard(chat)
    r = await tg.say(chat, "/stop")
    assert r["text"] == tg.text(tk.STOP_UPDATES_STOPPED, retention_days=90)
    assert await tg.q("SELECT stopped_at FROM contacts") == [(tg.clock.now,)]
    await tg.say(chat, "/start")  # the chat came back
    assert await tg.q("SELECT stopped_at FROM contacts") == [(None,)]
