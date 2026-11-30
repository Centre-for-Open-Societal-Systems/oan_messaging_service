"""Farmer linking (§6.6) and staff linking (§6.5), shared by both runtimes.

Every function takes the caller's database session, so the webhook worker can handle one
update in one transaction (a crash leaves nothing half done), and the RapidPro flow
routes call the same rules. Upstream calls raise ``Unavailable``; the caller decides the
answer. Nothing here calls RapidPro or OAN Messaging; Auth sends the OTP SMS itself, to
the **registered** phone, never to the shared one.

Logging: only ``contact_ref``, generated ids and fixed words. Never the chat id, Farmer
ID, phone, code or text.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from oan_bot_services import logs
from oan_bot_services import text_keys as tk
from oan_bot_services.crypto import masked_last_two, normalise_phone
from oan_bot_services.deps import Deps
from oan_bot_services.schema import (
    contacts,
    farmer_links,
    link_failures,
    link_locks,
    link_requests,
    staff_link_requests,
    staff_links,
    subscriptions,
)

log = logs.get(__name__)

LOCK_AFTER = 5
LOCK_WINDOW = timedelta(hours=1)
#: Auth sets the OTP expiry (at most 30 minutes, §6.6); this is the fallback.
DEFAULT_OTP_SECONDS = 600

Out = dict[str, Any]


async def locked(s: AsyncSession, scope: str, ref: str, now: datetime) -> bool:
    until = (
        await s.execute(
            select(link_locks.c.locked_until).where(
                link_locks.c.scope == scope, link_locks.c.contact_ref == ref
            )
        )
    ).scalar_one_or_none()
    return until is not None and until > now


async def record_failure(s: AsyncSession, scope: str, ref: str, now: datetime) -> bool:
    """Records one failure; True when this one locks linking for the chat (5 in an hour)."""
    await s.execute(insert(link_failures).values(scope=scope, contact_ref=ref, at=now))
    recent = (
        await s.execute(
            select(func.count()).where(
                link_failures.c.scope == scope,
                link_failures.c.contact_ref == ref,
                link_failures.c.at > now - LOCK_WINDOW,
            )
        )
    ).scalar_one()
    if recent < LOCK_AFTER:
        return False
    until = now + LOCK_WINDOW
    stmt = pg_insert(link_locks).values(scope=scope, contact_ref=ref, locked_until=until)
    await s.execute(
        stmt.on_conflict_do_update(
            index_elements=["scope", "contact_ref"], set_={"locked_until": now + LOCK_WINDOW}
        )
    )
    await s.execute(
        delete(link_failures).where(
            link_failures.c.scope == scope, link_failures.c.contact_ref == ref
        )
    )
    log.info("linking locked scope=%s contact_ref=%s", scope, ref)
    return True


async def _clear_failures(s: AsyncSession, scope: str, ref: str) -> None:
    await s.execute(
        delete(link_failures).where(
            link_failures.c.scope == scope, link_failures.c.contact_ref == ref
        )
    )


# ------------------------------------------------------------------- farmers


async def farmer_start(
    deps: Deps,
    s: AsyncSession,
    ref: str,
    now: datetime,
    *,
    sender_id: int,
    farmer_id: str,
    shared_user_id: int,
    shared_phone: str,
    link_request_id: uuid.UUID | None = None,
) -> Out:
    """Steps 2-4: own contact, registry lookup, OTP to the registered phone.

    ``link_request_id``: the webhook worker passes one derived from the update, so a redo
    after a crash asks Auth again with the same id (Auth answers ``sent`` once)."""
    if await locked(s, "farmer", ref, now):
        return {"result": "locked", "text_key": tk.LINK_LOCKED}
    if int(shared_user_id) != int(sender_id):
        return {"result": "not_own_contact", "text_key": tk.LINK_NOT_OWN_CONTACT}
    farmer = await deps.beneficiary.farmer(farmer_id)
    # Unknown ID, inactive record and missing phone give the same answer (§6.6 step 3).
    if farmer is None or farmer.record_status != "ACTIVE" or not farmer.primary_phone:
        log.info("farmer link not found contact_ref=%s", ref)
        return {"result": "not_found", "text_key": tk.LINK_NOT_FOUND}
    registered = farmer.primary_phone
    telegram_phone = normalise_phone(str(shared_phone))
    same = telegram_phone is not None and telegram_phone == registered
    lr_id = link_request_id or uuid.uuid4()
    result, expires_in = await deps.auth.issue(lr_id, farmer.farmer_id, registered)
    if result == "rate_limited":
        return {"result": "rate_limited", "text_key": tk.LINK_RATE_LIMITED}
    stmt = pg_insert(link_requests).values(
        link_request_id=lr_id,
        contact_ref=ref,
        farmer_id=farmer.farmer_id,
        registered_phone_fp=deps.keys.fingerprint("phone", registered),
        linked_phone=(
            None if same or telegram_phone is None
            else deps.keys.seal(telegram_phone, "linked_phone")
        ),
        same_number=same,
        kebele_code=farmer.kebele_code,
        woreda_code=farmer.woreda_code,
        zone_code=farmer.zone_code,
        region_code=farmer.region_code,
        kebele_name_en=farmer.kebele_name,
        kebele_name_am=None,
        created_at=now,
        expires_at=now + timedelta(seconds=expires_in or DEFAULT_OTP_SECONDS),
    )
    await s.execute(stmt.on_conflict_do_nothing(index_elements=["link_request_id"]))
    log.info("farmer link code sent contact_ref=%s link_request_id=%s", ref, lr_id)
    return {
        "result": "code_sent",
        "link_request_id": str(lr_id),
        "text_key": tk.LINK_CODE_SENT,
        "params": {"masked_phone": masked_last_two(registered)},
    }


@dataclass(frozen=True)
class Verified:
    out: Out
    #: The link request (on success), for the RapidPro route's registry-kebele question.
    request: dict[str, Any] | None = None
    chosen_kebele: str | None = None


async def farmer_verify(
    deps: Deps,
    s: AsyncSession,
    ref: str,
    now: datetime,
    *,
    chat_id: int,
    contact_uuid: uuid.UUID | None,
    link_request_id: uuid.UUID,
    code: str,
) -> Verified:
    """Steps 5-7: verify with Auth; on success the link and the subscription (updates on).
    One link per Farmer ID and per chat: a new link replaces both."""
    if await locked(s, "farmer", ref, now):
        return Verified({"result": "locked", "text_key": tk.LINK_LOCKED})
    req = (
        await s.execute(
            select(link_requests).where(
                link_requests.c.link_request_id == link_request_id,
                link_requests.c.contact_ref == ref,
            )
        )
    ).mappings().first()
    if req is None or req["used"]:
        return Verified(await _wrong_code(s, ref, now))
    if req["expires_at"] <= now:
        return Verified({"result": "expired", "text_key": tk.LINK_CODE_EXPIRED})
    verdict = await deps.auth.verify(link_request_id, code)
    if verdict == "expired":
        return Verified({"result": "expired", "text_key": tk.LINK_CODE_EXPIRED})
    if verdict != "valid":
        return Verified(await _wrong_code(s, ref, now))
    chosen = (
        await s.execute(select(contacts).where(contacts.c.contact_ref == ref))
    ).mappings().first()
    await s.execute(
        update(link_requests).where(link_requests.c.link_request_id == link_request_id)
        .values(used=True)
    )
    for table in (farmer_links, subscriptions):
        await s.execute(
            delete(table).where(
                (table.c.farmer_id == req["farmer_id"]) | (table.c.contact_ref == ref)
            )
        )
    area = {k: req[k] for k in ("kebele_code", "woreda_code", "zone_code", "region_code")}
    await s.execute(
        insert(farmer_links).values(
            contact_ref=ref, contact_uuid=contact_uuid, farmer_id=req["farmer_id"],
            linked_phone=req["linked_phone"], registered_phone_fp=req["registered_phone_fp"],
            same_number=req["same_number"], rapidpro_synced=False, linked_at=now, **area,
        )
    )
    await s.execute(
        insert(subscriptions).values(
            contact_ref=ref, contact_uuid=contact_uuid, farmer_id=req["farmer_id"],
            language=chosen["language"] if chosen else None, updates_on=True,
            chat_id=chat_id, state="active", stopped_at=None, last_activity_at=now, **area,
        )
    )
    await _clear_failures(s, "farmer", ref)
    log.info("farmer linked contact_ref=%s same_number=%s", ref, req["same_number"])
    return Verified(
        {"result": "linked", "text_key": tk.LINK_DONE},
        request=dict(req),
        chosen_kebele=chosen["kebele_code"] if chosen else None,
    )


async def _wrong_code(s: AsyncSession, ref: str, now: datetime) -> Out:
    if await record_failure(s, "farmer", ref, now):
        return {"result": "locked", "text_key": tk.LINK_LOCKED}
    return {"result": "invalid", "text_key": tk.LINK_CODE_INVALID}


# --------------------------------------------------------------------- staff


async def staff_start(
    deps: Deps,
    s: AsyncSession,
    ref: str,
    now: datetime,
    *,
    sender_id: int,
    shared_user_id: int | None = None,
    shared_phone: str | None = None,
    typed_phone: str | None = None,
    link_request_id: uuid.UUID | None = None,
    chat_id: int | None = None,
    contact_uuid: uuid.UUID | None = None,
) -> Out:
    """§6.5 steps 1-3: own contact or a typed number, R5 lookup.

    Shared own contact equal to the registered mobile: Telegram has verified that number,
    so the chat is linked at once locally, with no code. Otherwise (a typed number, or a match
    on the registry's Telegram number) a code goes to the registered mobile, never to the
    shared or typed number, so typing someone else's number gets no one linked.

    A typed number that is not found counts as a failure: five in an hour lock staff
    linking for the chat, so the directory cannot be probed number by number.

    ``link_request_id``: as for farmers, derived from the update so a redo asks Auth again
    with the same id (Auth answers ``sent`` once)."""
    if await locked(s, "staff", ref, now):
        return {"result": "locked", "text_key": tk.STAFF_LOCKED}
    typed = typed_phone is not None
    if not typed and int(shared_user_id if shared_user_id is not None else -1) != int(sender_id):
        return {"result": "not_own_contact", "text_key": tk.LINK_NOT_OWN_CONTACT}
    phone = normalise_phone(str(typed_phone if typed else shared_phone))
    matches = await deps.da.staff_lookup(phone) if phone is not None else []
    matches = [m for m in matches if m.role in tk.ROLE_KEYS and normalise_phone(m.mobile)]
    if not matches:
        log.info("staff link not found contact_ref=%s typed=%s", ref, typed)
        if typed and await record_failure(s, "staff", ref, now):
            return {"result": "locked", "text_key": tk.STAFF_LOCKED}
        return {"result": "not_found", "text_key": tk.STAFF_NOT_FOUND}
    match = next((m for m in matches if normalise_phone(m.mobile) == phone), matches[0])
    registered = normalise_phone(match.mobile)
    assert registered is not None
    selected = [{"ref": m.ref, "role": m.role, "area": m.area} for m in matches
                if normalise_phone(m.mobile) == registered]
    other_mobiles = len(selected) != len(matches)
    if not typed and phone == registered and chat_id is not None:
        return await _store_staff_link(deps, s, ref, now, matches=selected,
                                       other_mobiles=other_mobiles,
                                       chat_id=chat_id, contact_uuid=contact_uuid)
    lr_id = link_request_id or uuid.uuid4()
    result, expires_in = await deps.auth.issue(lr_id, match.ref, registered, kind="staff")
    if result == "rate_limited":
        return {"result": "rate_limited", "text_key": tk.STAFF_RATE_LIMITED}
    stmt = pg_insert(staff_link_requests).values(
        link_request_id=lr_id,
        contact_ref=ref,
        da_ref=match.ref,
        role=match.role,
        register=match.register,
        position=match.position,
        matches=selected,
        other_mobiles=other_mobiles,
        registered_phone_fp=deps.keys.fingerprint("phone", registered),
        created_at=now,
        expires_at=now + timedelta(seconds=expires_in or DEFAULT_OTP_SECONDS),
    )
    await s.execute(stmt.on_conflict_do_nothing(index_elements=["link_request_id"]))
    log.info("staff link code sent contact_ref=%s link_request_id=%s", ref, lr_id)
    return {
        "result": "code_sent",
        "link_request_id": str(lr_id),
        "text_key": tk.STAFF_CODE_SENT,
        "params": {"masked_phone": masked_last_two(registered)},
    }


async def staff_verify(
    deps: Deps,
    s: AsyncSession,
    ref: str,
    now: datetime,
    *,
    chat_id: int,
    contact_uuid: uuid.UUID | None,
    link_request_id: uuid.UUID,
    code: str,
) -> Out:
    """Auth checks the code; then the bot stores the staff links.

    Five wrong codes in an hour lock staff linking for the chat.
    """
    if await locked(s, "staff", ref, now):
        return {"result": "locked", "text_key": tk.STAFF_LOCKED}
    req = (
        await s.execute(
            select(staff_link_requests).where(
                staff_link_requests.c.link_request_id == link_request_id,
                staff_link_requests.c.contact_ref == ref,
            )
        )
    ).mappings().first()
    if req is None or req["used"]:
        return await _wrong_staff_code(s, ref, now)
    if req["expires_at"] <= now:
        return {"result": "expired", "text_key": tk.STAFF_CODE_EXPIRED}
    verdict = await deps.auth.verify(link_request_id, code)
    if verdict == "expired":
        return {"result": "expired", "text_key": tk.STAFF_CODE_EXPIRED}
    if verdict != "valid":
        return await _wrong_staff_code(s, ref, now)
    await s.execute(
        update(staff_link_requests)
        .where(staff_link_requests.c.link_request_id == link_request_id)
        .values(used=True)
    )
    matches = req["matches"] or [{"ref": req["da_ref"], "role": req["role"], "area": {}}]
    return await _store_staff_link(deps, s, ref, now, matches=matches,
                                   other_mobiles=req["other_mobiles"],
                                   chat_id=chat_id, contact_uuid=contact_uuid)


async def _store_staff_link(
    deps: Deps,
    s: AsyncSession,
    ref: str,
    now: datetime,
    *,
    matches: list[dict[str, Any]],
    other_mobiles: bool,
    chat_id: int,
    contact_uuid: uuid.UUID | None,
) -> Out:
    """Store one link per verified record. A new chat replaces its old chat's link."""
    for match in matches:
        await s.execute(delete(staff_links).where(staff_links.c.da_ref == match["ref"],
                                                 staff_links.c.contact_ref != ref))
        values = dict(contact_uuid=contact_uuid, chat_id=chat_id,
                      role=match["role"], area=match["area"],
                      active=True, group_added=False, linked_at=now)
        stmt = pg_insert(staff_links).values(contact_ref=ref, da_ref=match["ref"], **values)
        await s.execute(stmt.on_conflict_do_update(index_elements=["contact_ref", "da_ref"],
                                                   set_=values))
    await _clear_failures(s, "staff", ref)
    roles = [tk.ROLE_KEYS[m["role"]] for m in matches]
    return {
        "result": "linked",
        "role": matches[0]["role"],
        "roles": [m["role"] for m in matches],
        "text_key": tk.STAFF_LINKED_OTHER_MOBILES if other_mobiles else tk.STAFF_LINKED,
        "params": {"role_name": roles[0] if len(roles) == 1 else roles},
    }


async def _wrong_staff_code(s: AsyncSession, ref: str, now: datetime) -> Out:
    if await record_failure(s, "staff", ref, now):
        return {"result": "locked", "text_key": tk.STAFF_LOCKED}
    return {"result": "invalid", "text_key": tk.STAFF_CODE_INVALID}
