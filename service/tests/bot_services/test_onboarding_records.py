"""Several staff records, invitation tags and public link statistics."""

from datetime import timedelta

import pytest
from botenv import BODY, BROADCAST_TOKEN, Tg
from contract import check_response
from sqlalchemy import update

from oan_bot_services import text_keys as tk
from oan_bot_services.schema import staff_links


async def test_direct_link_keeps_all_records_and_replaces_the_old_chat(tg: Tg) -> None:
    mobile = "+251900000701"
    tg.up.add_staff("DA-TEST-701", "development_agent", mobile)
    tg.up.add_staff("SUP-TEST-701", "supervisor", mobile)
    for chat in (700000701, 700000702):
        await tg.say(chat, tg.label(tk.BTN_PARTNER))
        reply = await tg.say(chat, contact={"user_id": chat, "phone_number": mobile})
        assert reply["text"] == "You are linked as Development Agent, Woreda Supervisor."
        assert await tg.q("SELECT contact_ref, da_ref FROM staff_links ORDER BY da_ref") == [
            (tg.ref(chat), "DA-TEST-701"), (tg.ref(chat), "SUP-TEST-701")]
    assert tg.up.otps == {} and tg.up.staff_links_made == []


@pytest.mark.parametrize("typed", [True, False])
@pytest.mark.parametrize("equals_input", [True, False])
async def test_one_code_links_only_records_with_the_verified_mobile(
    tg: Tg, typed: bool, equals_input: bool,
) -> None:
    chat, phone, other = 700000703, "+251900000703", "+251900000704"
    selected = phone if equals_input else "+251900000705"
    # The first match has another mobile. Prefer a later match equal to the input.
    if equals_input:
        tg.up.add_staff("EXE-TEST-703", "executive", other, telegram_number=phone)
    tg.up.add_staff("DA-TEST-703", "development_agent", selected, telegram_number=phone)
    tg.up.add_staff("SUP-TEST-703", "supervisor", selected, telegram_number=phone)
    if not equals_input:
        tg.up.add_staff("EXE-TEST-703", "executive", other, telegram_number=phone)
    await tg.say(chat, tg.label(tk.BTN_STAFF))
    if not typed and equals_input:
        reply = await tg.say(chat, contact={"user_id": chat, "phone_number": phone})
    else:
        if typed:
            reply = await tg.say(chat, phone)
        else:
            reply = await tg.say(chat, contact={"user_id": chat, "phone_number": phone})
        assert reply["text"].endswith(f"ending in {selected[-2:]}. Please type it here.")
        [otp] = tg.up.otps.values()
        assert otp["phone"] == selected
        reply = await tg.say(chat, tg.up.otp_code)
    assert "Development Agent, Woreda Supervisor" in reply["text"]
    assert "profile updated" in reply["text"]
    assert await tg.q("SELECT da_ref FROM staff_links ORDER BY da_ref") == [
        ("DA-TEST-703",), ("SUP-TEST-703",)]


@pytest.mark.parametrize(("tag", "key"), [
    ("staff", tk.STAFF_ASK_CONTACT), ("participant", tk.STAFF_ASK_CONTACT),
    ("farmer", tk.LINK_ASK_FARMER_ID), ("", tk.MENU_MAIN), ("unknown", tk.MENU_MAIN),
])
async def test_start_tags_after_language_and_for_returning_chat(tg: Tg, tag: str, key: str) -> None:
    chat = 700000706
    await tg.say(chat, "/start " + tag)
    reply = await tg.say(chat, tg.label(tk.BTN_LANG_EN))
    assert reply["text"] == tg.text(key if tag in ("staff", "participant", "farmer")
                                   else tk.ONBOARDING_PRIVACY_NOTICE,
                                   **({"retention_days": 90, "log_days": 30}
                                      if key == tk.MENU_MAIN else {}))
    assert any("privacy" in m["body"]["text"].lower() for m in tg.up.oan_messages.values())
    assert (await tg.say(chat, "/start " + tag))["text"] == tg.text(key)


async def test_link_counts_use_registry_area_and_east_africa_midnight(tg: Tg) -> None:
    chat = 700000707
    await tg.link(chat, phone="+251900000707")
    mobile = "+251900000708"
    tg.up.add_staff("DA-TEST-708", "development_agent", mobile)
    tg.up.add_staff("EXE-TEST-708", "executive", mobile)
    tg.up.staff[mobile][1]["area"] = {"level": "region", "code": "ET01", "region_code": "ET01"}
    await tg.say(chat, tg.label(tk.BTN_PARTNER))
    await tg.say(chat, contact={"user_id": chat, "phone_number": mobile})
    start = tg.clock.now.replace(hour=21, minute=0, second=0, microsecond=0)
    async with tg.deps.sf() as s, s.begin():
        await s.execute(update(staff_links).values(linked_at=start))
        from oan_bot_services.schema import farmer_links
        await s.execute(update(farmer_links).values(linked_at=start - timedelta(microseconds=1)))
    since = (start + timedelta(hours=3)).date().isoformat()
    r = await tg.api.get("/links/counts", params={"since": since},
                         headers={"Authorization": f"Bearer {BROADCAST_TOKEN}"})
    assert r.status_code == 200
    assert r.json() == {"since": since, "woredas": [
        {"woreda_code": "ET010101", "farmer_links": 0, "staff_links": 1}],
        "staff_links_above_woreda": 1}
    assert not check_response("bot", "GET", "/links/counts", 200, r.json())
    assert (await tg.api.get("/links/counts")).status_code == 401
    for value in (None, "20261126", "2026-11-26T00:00:00", "bad"):
        bad = await tg.api.get("/links/counts", params={} if value is None else {"since": value},
                               headers={"Authorization": f"Bearer {BROADCAST_TOKEN}"})
        assert bad.status_code == 422


async def test_staff_broadcast_deduplicates_chat_and_survives_farmer_stop(tg: Tg) -> None:
    from oan_bot_services import broadcasts
    from oan_bot_services.jobs import purge

    chat, mobile = 700000709, "+251900000709"
    await tg.link(chat, phone=mobile)
    for ref in ("DA-TEST-709", "DA-TEST-710"):
        tg.up.add_staff(ref, "development_agent", mobile)
    await tg.say(chat, tg.label(tk.BTN_STAFF))
    await tg.say(chat, contact={"user_id": chat, "phone_number": mobile})
    tg.up.roster = {"ET01010101": [
        {"ref": ref, "role": "development_agent", "display_name": "Test",
         "telegram_linked": False} for ref in ("DA-TEST-709", "DA-TEST-710")]}
    rows, missing = await broadcasts._da_recipients(tg.deps, "kebele", "ET01010101", "sender")
    assert len(rows) == 1 and rows[0]["chat_id"] == chat and missing == []
    body = {"recipients": "das", "scope": {"level": "kebele", "code": "ET01010101"}, **BODY}
    response = await tg.bc("POST", "/broadcasts", key="staff-stop-check", body=body)
    assert response.status_code == 202 and response.json()["recipients"] == 1
    await tg.say(chat, "/stop")
    assert await broadcasts.submit_pending(tg.deps) == 1
    assert await tg.q("SELECT status FROM broadcast_recipients") == [("accepted",)]
    tg.clock.now += timedelta(days=91)
    await purge(tg.deps)
    rows, missing = await broadcasts._da_recipients(tg.deps, "kebele", "ET01010101", "sender")
    assert len(rows) == 1 and missing == []
    async with tg.deps.sf() as s, s.begin():
        await s.execute(update(staff_links).values(active=False))
    rows, missing = await broadcasts._da_recipients(tg.deps, "kebele", "ET01010101", "sender")
    assert rows == [] and missing == ["DA-TEST-709", "DA-TEST-710"]
