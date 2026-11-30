"""3. Staff linking by phone (§6.5): own number equal to the registered mobile links at once;
a typed number or a Telegram-number match gets a code at the registered mobile; unknown
number; wrong code."""

from __future__ import annotations

from conftest import start


def test_staff_link_with_phone_and_code(tg, stubs, new_chat):
    tid = new_chat()
    start(tg, tid)
    ask = tg.say(tid, "I am OAN staff")[0]
    assert ask["text"] == "To link your work account, please tap Share my phone number."
    # DA-TEST-006's registered mobile: Telegram verified it, so no code.
    done = tg.say(tid, contact={"user_id": tid, "phone_number": "+251900000306"})[0]
    assert done["text"] == "You are linked as Development Agent."
    # Staff Stop keeps work messages on.
    stop = tg.say(tid, "Stop updates")[0]
    assert stop["text"] == (
        "Your work messages stay on. Your supervisor or the DA app can unlink this account."
    )


def test_staff_found_by_telegram_number_code_goes_to_the_mobile(tg, stubs, new_chat):
    tid = new_chat()
    start(tg, tid)
    tg.say(tid, "I am OAN staff")
    # DA-TEST-004 uses another SIM for Telegram; the code still goes to the registered mobile.
    up = tg.send(tid, contact={"user_id": tid, "phone_number": "+251900000404"})
    assert tg.wait(tid)[0]["text"].endswith("ending in 04. Please type it here.")
    assert stubs.otp(tid, up["update_id"], staff=True)["phone"] == "+251900000304"


def test_unknown_telegram_number_then_typed_registered_number(tg, stubs, new_chat):
    tid = new_chat()
    start(tg, tid)
    tg.say(tid, "I am OAN staff")
    # A Telegram number that is not Ethiopian is never found...
    unknown = tg.say(tid, contact={"user_id": tid, "phone_number": "+919800000001"})[0]
    assert unknown["text"].startswith("We could not find this number in the staff directory.")
    # ...so the person types the number registered in their profile (DA-TEST-006).
    up = tg.send(tid, "0900000306")
    assert tg.wait(tid)[0]["text"].endswith("ending in 06. Please type it here.")
    rec = stubs.otp(tid, up["update_id"], staff=True)
    assert rec["phone"] == "+251900000306"
    assert tg.say(tid, rec["code"])[0]["text"] == "You are linked as Development Agent."


def test_unknown_staff_number_and_wrong_code(tg, stubs, new_chat):
    tid = new_chat()
    start(tg, tid)
    tg.say(tid, "I am OAN staff")
    unknown = tg.say(tid, contact={"user_id": tid, "phone_number": "+251900000998"})[0]
    assert unknown["text"] == (
        "We could not find this number in the staff directory. "
        "Enter the correct number registered in your profile."
    )
    tg.say(tid, "0900000301")  # typed (the step stays open): a code goes to the mobile
    assert tg.say(tid, "000000")[0]["text"] == "That code is not correct."
    assert tg.say(tid, "abc")[0]["text"] == "That code is not correct."
