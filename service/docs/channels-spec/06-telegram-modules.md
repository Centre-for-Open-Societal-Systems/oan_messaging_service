# 6 Telegram channel: modules

## 6.1 MOD-02: Broadcast channels and onboarding

Channel broadcasts need no bot code: DA Communications Officers post to official
read-only Telegram channels. Broadcasts from the DA web app, to the linked farmers or the
Development Agents of a region, zone, woreda or kebele, go through the bot (§6.8). A bot cannot
send the first message, so a **welcome SMS** and printed materials bring farmers to it.

**Steps**
1. ATI creates one official account that owns the bot and every channel, with two-step
   verification.
2. Create a read-only channel for each area that has a DA Communications Officer
   (region, zone or woreda), named consistently, for example "ATI Oromia Farmer
   Updates".
3. Posting rights go to the DA Communications Officer for each area; the list comes from
   the DA backend roster, and channel admins change when it changes.
4. Generate QR codes and short links for each channel and for the bot. The bot link may
   carry a start tag (`staff`, `participant` or `farmer`) that opens the matching path
   (§6.5); other start codes (`?start=k_…`, `?start=src_…`) are ignored and show the main
   menu.
5. Development Agents share the links at Farmer Training Centres and kebele meetings.
6. **Welcome SMS.** Every registered farmer with a phone receives one SMS announcing
   OpenAgriNet with the bot link, for example "OpenAgriNet ተጀምሯል። ዝማኔዎችን፣ ዋጋዎችን
   በቴሌግራም ያግኙ፦ t.me/<bot>". It must fit **one SMS part in English and in Amharic**
   (160 GSM-7 characters, or 70 with Amharic); the fuller welcome is shown in the bot.
   The link is the same for everyone (no personal token). It is sent from the DA web
   app's Broadcast screen, woreda by woreda over about two weeks, as SMS purpose
   `broadcast`, so it waits for the SMS-03 fix (§8.2).
7. Deferred: an "Official updates" button that opens the most local channel. In this
   release the channel links are shared directly.

**On `/start`:** language, privacy notice, then the main menu: **Link my Farmer ID**, **I
am OAN staff**, **I am an OAN partner**, **Updates on/off**, **Stop updates** (§5.4). There are no location menus:
a linked farmer's area comes from the registry (§6.6). Linked farmers receive their
area's broadcasts unless they turn updates off; a farmer who has not linked receives
nothing on Telegram.

**Acceptance:** the welcome SMS fits one part in English and in Amharic; `/start` reaches
the main menu after the language and the notice; only the area's Communications Officer
can post in a channel.

## 6.2 MOD-01: Market prices

> **Deferred, not supported in this release** (TG-36). Kept as the design for a later
> release; nothing in this section is built or tested now.

A farmer reaches today's price for one commodity at nearby markets in three taps, served
from the Marketplace backend (prices from NMIS).

**Steps**
1. The Marketplace team publishes the price API; the adapter follows it. Until then,
   build against a stub shaped like the table below.
2. Commodity menu: the 8 most-requested commodities first, then More (cached 24 hours).
3. Market menu: markets in the farmer's woreda first, then neighbouring woredas; or
   "Share my location" to sort by distance (used for the sort, not stored).
4. Price card with Another market, Another crop and Main menu. Compare: up to 5 markets
   for one commodity in one message.

| Call | Request | Response fields |
|---|---|---|
| List commodities | language | `commodity_id`, `name_am`, `name_en`, `unit` |
| List markets | woreda code, or latitude and longitude | `market_id`, `name_am`, `name_en`, `woreda_code` |
| Latest price | `commodity_id`, `market_id`(s) | `market_id`, `price_etb`, `unit`, `price_date`, `source` |

**Rules:** always show the price date; hide prices older than the age agreed with ATI
("There is no recent price for this market"); cache each price 15 minutes, never past its
source date; no personal data goes to the Marketplace backend.

**Acceptance:** three taps from Main menu; date on every card; Marketplace down gives the
fallback message within 6 seconds and Main menu still works.

## 6.3 MOD-03 and MOD-04: Development Agent handover and pest escalation

> **Deferred, not supported in this release** (TG-36). Kept as the design for a later
> release; nothing in this section is built or tested now.

The farmer sends a question with photos or a voice note; OAN Bot Services passes it to a
Development Agent for the farmer's kebele and relays the reply. Pest and disease cases
go on from the Development Agent to the Crop Subject Matter Specialist, outside the
system.

![Handover sequence](diagrams/t3-handover-sequence.png)

**Steps**
0. Coverage check when the farmer opens "Ask a Development Agent" (§6.4.1). If the
   kebele is not covered, the farmer sees the "coming soon" message and no question is
   taken.
1. Topic menu: Crops, Livestock, Pests and diseases, Seed and fertilizer, Soil, water
   and forests, Other (mapped to specialisations in §6.4.2).
2. Intake: "Send your question as a voice note, photos or text. Tap Done when finished."
   Up to 5 items within 10 minutes; other file types refused politely.
3. Confirm: show who receives it ("the Development Agent for Kebele X") with Send and
   Cancel; remind the farmer not to send ID numbers.
4. OAN Bot Services reads the roster again and chooses the receiver under the kebele's
   routing mode (§6.4). If no one is eligible, the farmer is told kindly and offered Main
   menu.
5. It creates the question record, delivers it to the Development Agent's chat with the
   bot (a header with the question number, kebele, topic and the farmer's name under
   RP-D4: registered name and Farmer ID if linked, otherwise the Telegram first name
   marked "not verified"; media as attachments), and
   acknowledges: "Your question has reached your Development Agent. Your question number
   is {handover_no}. You will get a reply here."
6. The Development Agent's reply (text, voice note or photo) is relayed to the farmer with
   the question number. Development Agents reply in the same bot. A reply goes to the
   agent's only open question; an agent with several open questions first picks the
   question number from a reply keyboard.
7. MOD-04: the Development Agent taps "Sent to Crop Specialist"; the farmer is told once:
   "Your Development Agent has asked a Crop Subject Matter Specialist to look at your
   photos." One reminder to the Development Agent if no reply by the region's reminder
   time.
8. Reminders, reassignment and the Woreda Officer follow the no-answer chain (§6.4.3).
   All alerts and reminders are Telegram messages; there is no SMS alert.

**Delivery port:** one interface, two implementations. Phase 1 builds Option A
(Development Agent's Telegram). Option B (DA app inbox, media in Garage with short-lived
links) follows when the DA backend inbox is ready.

**Question lifecycle**

| Status | Set when | Next |
|---|---|---|
| `created` | Farmer taps Send | `delivered`, or `unavailable` |
| `delivered` | Sent to the assigned agent, or offered in kebele-inbox mode | `claimed` (inbox only), `replied`, `with_officer` |
| `claimed` | "I will answer" in kebele-inbox mode | `replied`, `with_officer` |
| `with_officer` | The no-answer chain reached the woreda's Supervisors (§6.4.3) | `delivered` (an officer assigns an agent), `replied`, `closed` |
| `waiting` | Nobody at woreda level can take it (§6.4.3) | `with_officer` when a Supervisor or cover becomes eligible; `closed` |
| `replied` | First reply relayed | stays `replied`; or `escalated`, `visit_planned`, `closed` |
| `escalated` | "Sent to Crop Specialist" | `replied`, `closed` |
| `visit_planned` | "Visit planned" | `replied`, `closed` |
| `closed` | The farmer taps "Thank you, that answers it"; the agent or officer taps "Mark as answered"; **2 working days after the last reply with no follow-up** (configurable); or the farmer stops | none; a new message starts a new question, sent first to the agent who answered (§6.4.2) |
| `unavailable` | No one could receive it | none (farmer told kindly) |

Each reply reaches the farmer with **"Thank you, that answers it"** and **"I have a
follow-up"**. Thank you closes the question at once. A follow-up while the question is open
goes to **whoever holds it now** (the agent who replied, or the agent or officer it was
passed to) under the same number, and restarts the no-answer waits. With no response the
question closes 2 working days after the last reply. When closed, the farmer is told
"Question {handover_no} is now closed. Send a new question any time." The weekly report
counts a question as answered when the first reply is sent, not when it closes.

**Question store** (OAN Bot Services PostgreSQL; message content and media are never
stored there; routing additions in §6.4.6)

| Table | Columns |
|---|---|
| `handovers` | `handover_id` (UUID), `handover_no`, `contact_ref`, `kebele_code`, `topic`, `language`, `routing_mode`, `assigned_da_ref`, `answered_da_ref`, `status`, `close_reason`, `created_at`, `delivered_at`, `claimed_at`, `first_reply_at`, `escalated_at`, `closed_at` |
| `handover_messages` | `id`, `handover_id`, `direction`, farmer and agent message references, `da_chat_ref`, `created_at` |
| `routing_state` | `kebele_code`, `specialism`, `last_da_ref`, `updated_at` |

A daily job deletes closed questions 90 days after closing (default). Migrations run as a
Helm pre-upgrade job.

## 6.4 Kebele routing

> **Deferred, not supported in this release** (TG-36). Kept as the design for a later
> release; nothing in this section is built or tested now.

How a farmer's question reaches a Development Agent in the farmer's kebele, what happens
when nobody answers, and what the bot needs from the DA backend. Grievance routing is
out of scope (parked; the same roster and officer chain are candidates for it later).

### 6.4.1 Which kebele, and is it covered?

**Routing key.** Every question is routed on a Master Data **kebele code**, never a name.
The bot holds no list of farmers per Development Agent.

| Farmer | Kebele used |
|---|---|
| Not linked | The kebele chosen in the bot (location menus or a `k_` QR code) |
| Linked (§6.6), registry returns a kebele code equal to the chosen one | That kebele |
| Linked, registry kebele code differs from the chosen one | The bot asks once: "Your registration says Kebele X. Send your questions there, or to Kebele Y?" and routes on the answer, remembered until the farmer changes kebele |
| Linked, registry returns no kebele code | The chosen kebele (the gap is logged for the registry team) |

The beneficiary API must return the Master Data kebele code, not only a name: kebele
names are not unique (2,675 seeded kebeles share a name with another).

**Coverage check** when the farmer opens "Ask a Development Agent": read the kebele's
roster (R1, cached). The kebele is **covered** when at least one Development Agent is
eligible.

* **Eligible Development Agent:** listed for the kebele in R1, status `active`, Telegram
  linked, not marked unavailable in the bot (§6.4.7), and not already passed over on
  this question.
* If the kebele has Development Agents but every one is unavailable, the kebele still
  counts as covered and new questions go straight to the Woreda Officer (§6.4.3).
* **Not covered:** the menu item still shows. Tapping it shows "The Development Agent
  service is coming soon to Kebele {kebele}. Meanwhile you can see market prices and
  official channels." with Market prices, Channels and Main menu. No question is taken.
* **Covered:** topic, intake and confirm as in §6.3. The roster is read again just
  before delivery, so transfers since the menu opened are respected.

### 6.4.2 Routing modes

Set per kebele by an administrator in the DA backend (D5).

| Mode | How the receiver is chosen |
|---|---|
| `specialism` (default) | Map the topic to an ordered list of specialisation codes (table below). **(a) Same Development Agent first:** the agent who last *answered* this farmer (same `contact_ref`, kebele and topic, within the retention period) gets it if eligible; the turn pointer does not move. **(b)** Otherwise the next eligible agent in turn for the first code in the list that has one (pointer per kebele and code); a kebele may have several agents with the same specialisation (the Dev DA Registry already does), and they take turns. **(c)** If no code in the list has one, the next eligible agent in turn across the kebele. |
| `kebele_inbox` | **Private-chat inbox.** The question is offered to every eligible Development Agent of the kebele, each in their own chat with the bot, with a reply-keyboard button "I will answer Q-123". The first tap claims it; the others are sent "Q-123 is being answered by {name}." No Telegram groups are used. |

**Topic to specialisation** (codes from the DA registry list `DA_SPECIALISATION`; the
mapping is Bot Services configuration, changed without a release):

| Topic | Specialisation codes, in order |
|---|---|
| Crops | `CROP_PRODUCTION`, `AGRONOMY`, `HORTICULTURE` |
| Pests and diseases | `CROP_PRODUCTION`, `AGRONOMY` |
| Seed and fertilizer | `AGRONOMY`, `CROP_PRODUCTION` |
| Livestock | `LIVESTOCK` |
| Soil, water and forests | `NATURAL_RESOURCES` |
| Other | any |

* Follow-ups to an open question go to whoever holds it now, also after it has been passed
  on; the question closes on "Thank you", on "Mark as answered" or 2 working days after the
  last reply (§6.3).
* An agent who is transferred, made inactive or unlinks while holding a question counts
  as passed over. The bot finds this when it next reads the roster: before every
  delivery and timer step, and in a **sweep every 8 hours** of the kebeles that have
  open questions. Their unanswered questions then move under the same rule (within 8
  hours). The DA backend publishes no change events for postings, so the sweep stays. A reply from the old holder before the sweep is
  still relayed.
* An agent who marks themselves unavailable (§6.4.7) is handled at the start of the
  window.

### 6.4.3 When nobody answers

A question is never left with a silent Development Agent. The **Extension Department
Woreda Officer** is the end of the chain. In the DA app this is the **Supervisor** role
with a woreda scope (D6), taken from DA app roles, not from the registry's `position`
or `reports_to`. A woreda may have **several Supervisors**: an escalation is offered to
every linked, available one, each in their own chat; the first "I will answer" or
"Assign to a Development Agent" claims it and the others are told it is taken. An
unavailable Supervisor is replaced by the Development Agents they named (§6.4.7).

![No-answer chain](diagrams/t5-no-answer-chain.png)

**Waits are counted in working time:** one wait is **one working day** (9 working hours),
working hours Monday to Friday 08:30–17:30 East Africa Time, excluding public holidays
from a configured calendar. Hours, days and calendars are configurable per region. A
question sent outside working hours starts its wait at the next working hour.

| Situation | After | The bot |
|---|---|---|
| Specialism mode: assigned agent has not replied | 1 working day | Reminds the agent once; tells the farmer the question is still with their Development Agent |
| Still no reply | 1 more working day | Marks the agent as passed over and tells them "Question {no} has been passed to a colleague."; assigns the next eligible agent in turn; tells the farmer once: "Your question {no} has been passed to another Development Agent, who will reply here." |
| **2 agents passed over**, or no eligible agent left | Immediately | Offers the question to every eligible Supervisor of the woreda (or their cover) with **Assign to a Development Agent** and **I will answer**; tells the farmer: "Your question {no} has been passed to the Extension Department Woreda Officer, who will make sure it is answered." |
| Nobody at woreda level can take it (no linked Supervisor, all unavailable with no cover) | Immediately | Status `waiting`; tells the farmer once that it may take longer than usual and that they can also visit their kebele office; every 8-hour sweep tries the woreda again; shown in the weekly report. No escalation above the woreda |
| Inbox mode: nobody has tapped "I will answer" | 1 working day | One reminder to every offered agent |
| Still unclaimed | 1 more working day | To the Woreda Officer, as above |
| Inbox mode: claimed, but the claimer has not replied | 1 working day after the claim | Reminds the claimer once |
| Still no reply | 1 more working day | Releases the claim (the claimer counts as passed over) and sends the question to the Woreda Officer |
| Offered to Supervisors, nobody has claimed it | 1 working day | One reminder to every offered Supervisor or cover; then it stays offered and counts as unanswered |
| Claimed by an officer who has not acted | 1 working day | Reminds that officer once; the question stays with them |

**Rules**
* A reply at any step ends the chain.
* **Assign to a Development Agent** shows the kebele's eligible agents by display name
  (from R1) on a reply keyboard. The chosen agent gets the question with fresh timers; if
  they stay silent through both waits, it returns to the officer.
* A reply from a passed-over agent is **not relayed**; they are told "This question has
  moved to a colleague." This prevents two answers.
* "Same Development Agent" (§6.4.2) means the one who answered, never one who was passed
  over.
* Every move is recorded (who held it, from when, why it moved) for the weekly report
  and audit.

### 6.4.4 Weekly report of unanswered questions (Reports Central)

The weekly summary is an **executive report, emailed through Reports Central** (the OAN
Report Center, category **DA**). It is not a Telegram message.

* **Snapshot.** Every **Friday at 16:00 East Africa Time** (configurable), Bot Services
  freezes the week's figures into `weekly_da_summary` (counts per kebele, no farmer
  data). The emailed report and the on-screen report show the same numbers, and past
  weeks stay comparable after the 90-day purge.
* **Data source.** Bot Services is an upstream chart service for Reports Central
  (`UPSTREAM_DA_BASE_URL`): `GET /api/v1/charts/{key}?level=woreda|zone|region&code=…&week=YYYY-Www`.
  Charts: unanswered by kebele, by woreda and by zone (count, working days the oldest
  waited, question numbers at woreda level); questions now with the officer; Development
  Agents unavailable and officers covered during the week.
* **Unanswered** = no reply from a Development Agent or officer one working day after the
  question was sent. It includes questions now with the Woreda Officer, questions
  `waiting` with nobody at woreda level (their own heading) and questions closed as
  unavailable during the week. A question counts as answered when the first reply is
  sent.

| Recipient (DA app role and scope) | Rows | Each row shows |
|---|---|---|
| Supervisor with a woreda scope (Woreda Officer) | One per kebele in the woreda | Unanswered count, working days the oldest has waited, question numbers |
| Executive with a zone scope | One per woreda in the zone | Unanswered count, working days the oldest has waited |
| Executive with only a region scope | One per zone, then per woreda | Unanswered count, working days the oldest has waited |

* Never included: farmer names, chat ids, phone numbers or message content.
* A week with nothing unanswered shows one line: "No unanswered questions this week".
* Reports Central schedules the report, resolves recipients and their scopes from DA RBAC
  Assignment and sends the email. Its current specification lists scheduled email and
  role-scoped delivery as out of scope, so these are dependencies on that team (ID-08).
  If Reports Central is not ready when Ask a Development Agent goes live, the emailed report waits:
  snapshots keep accumulating and past weeks can be sent later. Bot Services sends no
  interim email.

### 6.4.5 What the DA backend must provide

The **DA backend** (`oan_da_app_services`) owns every fact routing depends on and is the
bot's only source for them; it takes the agents' details from the **DA Registry**
(OpenG2P, register `DA`) and keeps the postings the registry cannot hold yet.
OAN Bot Services only reads them and caches them. Until every route
exists, the bot is built and tested against a stub with exactly these fields.

| # | Data | Requirement |
|---|---|---|
| D1 | Development Agent ↔ kebele posting | DA backend `DA Kebele Assignment`, state `Effective`: one posting in force per agent, on a Master Data kebele code (for example `ET01010805`). Created from the registry's `kebele_code` when the agent's account is made; transfers and postings by hand are kept here, because the registry has no API for them yet. The same rows decide Development Agent broadcast recipients in the DA backend. |
| D2 | Specialisation | DA Registry `specialisation`, read through the DA backend; required for positions `DEVELOPMENT_AGENT` and `SENIOR_DA`, from `DA_SPECIALISATION`: `CROP_PRODUCTION`, `LIVESTOCK`, `NATURAL_RESOURCES`, `AGRONOMY`, `HORTICULTURE`, `OTHER`. Codes, not display labels. |
| D3 | Status | An active Development Agent grant in the DA backend (`DA RBAC Assignment`, within its effective dates). Agents without one are not eligible. |
| D4 | Telegram link | **No longer used.** Links are kept by Bot Services only, in its `staff_links` table (§6.5); the DA backend stores no chat |
| D5 | Routing mode per kebele | `specialism` (default) or `kebele_inbox`, set by an administrator |
| D6 | Extension Department Woreda Officer | The DA app role **Supervisor** with a woreda scope (`DA RBAC Assignment`, with effective dates); their Telegram link is kept by Bot Services |
| D7 | Executives above the woreda | The DA app role **Executive** with a zone scope, or with only a region scope; used as report recipients (§6.4.4) |

| # | Route (behind APISIX; bot service account scoped to these only) | In → out |
|---|---|---|
| R1 | Roster for kebele | DA backend route: one or more kebele codes → per kebele the routing mode (D5) and its agents with an `Effective` posting and an active Development Agent grant: `da_ref` (registry DA-ID), display name, specialisation and Telegram linked yes/no. Same rule the DA backend uses for broadcast recipients. Unknown kebele → empty roster, not an error. |
| R4 | Officers for area | woreda, zone or region code → Supervisor or Executive: ref, role, display name, linked yes/no, delivery address |
| R5 | Staff lookup by phone | the phone the person shared or typed in Telegram → a **list** of matches, one per record (one phone may be in several records, for example a Development Agent who is also a Grievance nodal officer). Each match: ref, register, position, role, specialisation, area codes, display name, registered mobile number and preferred language. An empty list means not found. Matches the registered mobile or Telegram number in the staff registers; only active people in positions that receive work messages on Telegram are listed (§6.5). |
| R6 | Staff by area (read-only) | area level (region, zone, woreda or kebele) and code, optional position filter, page and page size (at most 500) → one page of active people in positions that link on Telegram, inside that area: ref, display name, position, register, area codes, registered mobile number (E.164) and preferred language (`en`, `am` or another code), with the next page number. Used for invitation waves by the OAN Campaigns app, through its own service account (§6.5). |

There is no route to store a staff link or to report an unreachable chat: links are kept
by Bot Services, which marks its own link inactive. The DA backend's part in staff linking
is read-only (R5 and R6).

Checked 19 Nov 2026 against `oan_da_app_services` (`develop`, `2ae3d13`) and the
Development DA Registry: D1–D3 exist in the DA backend (postings and role grants); D6
and D7 exist as DA app roles; **D5 and routes R1, R4 and R5 do not exist yet** (ID-03);
R6 is a new request. D4, R2 and R3 are no longer used. R1 and R4 belong to a later wave
and their fields are unchanged here. When the roster wave is built, Bot Services fills
"Telegram linked" and the delivery address from its own `staff_links`, not the DA backend. The
bot does not call the registry. The registry's own `telegram_number` (optional, unverified, mostly
empty) is used only to find a person in R5, never to send the code; `reports_to` is not used. There is no individual agent–farmer link: every
Development Agent of a kebele serves every farmer in it (KR-18), so `DA Farmer Link` is
not used.

* **Freshness:** R1 and R4 are cached 5 minutes for menus and coverage checks. Deliveries,
  timer steps, broadcasts and the 8-hour sweep (§6.4.2) **bypass the cache** and read
  the DA backend directly, falling back to the cached copy only when it is down. There is no
  bulk copy of the roster. The DA register publishes no change events
  (`outgest_applicable` is off), so the 8-hour sweep stays.
* **Outage:** if the DA backend is down, the last roster is used for up to 24 hours,
  then the kebele is treated as not covered.
* **Privacy:** the bot never sends the DA backend a farmer's chat id, phone number or
  name.

### 6.4.6 Inside OAN Bot Services

Timers and assignment history live in PostgreSQL, so a restart loses no deadline; caches
are only caches.

| Store | Addition |
|---|---|
| Cache | Roster per kebele (R1) and officer per area (R4): 5 minutes fresh; last copy kept 24 hours for outages |
| `handovers` (new columns) | `holder_ref`, `holder_role`, `next_timer_at`, `timer_kind` (`reminder`, `reassign`, `claim_reminder`, `officer_reminder`, `auto_close`), `pass_count`, `routing_kebele_code`, `last_reply_at` |
| `handover_assignments` (new) | `handover_id`, `ref`, `role` (`development_agent`, `officer`, `officer_cover`), `assigned_at`, `reminded_at`, `ended_at`, `end_reason` (`answered`, `passed_over`, `claim_released`, `unavailable`, `transferred`, `unlinked`, `claimed_by_colleague`, `assigned_by_officer`) |
| `handover_offers` (new, inbox mode and officer cover) | `handover_id`, `ref`, `offered_at`, `outcome` (`claimed`, `claimed_by_colleague`, `expired`) |
| `staff_unavailability` (new) | `ref`, `from`, `until`, `set_at`, `cancelled_at` |
| `officer_cover` (new) | `officer_ref`, `woreda_code`, `covering_refs`, `from`, `until` |
| `outbound_queue` (new) | `contact`, `text_key`, `params`, `created_at`, `released_at` (§5.8) |
| `weekly_da_summary` (new) | `week`, `kebele_code`, `woreda_code`, `zone_code`, counts, oldest wait, question numbers (§6.4.4) |
| `working_calendar` (new) | region code, working hours, public holidays; loaded at start from a YAML file in the Helm values, maintained by ATI DevOps from ATI's yearly holiday list |

* **Worker:** one deployment, separate from the API pods, one active replica holding a
  PostgreSQL advisory lock (a second copy stays passive). It runs:
  * the **timer job** once a minute: picks questions whose `next_timer_at` has passed and
    applies §6.4.3; each step is idempotent, so a crash or a second run does no harm;
    `next_timer_at` is computed from the working calendar;
  * the **queue retry** once a minute (§5.8);
  * the **roster sweep** every 8 hours (§6.4.2);
  * the **weekly snapshot** on Friday at 16:00 EAT (§6.4.4);
  * the **retention purge** daily.
* **Lifecycle:** two new statuses, `with_officer` (next: `delivered` when an officer
  assigns an agent, `replied`, or `closed`) and `waiting` (nobody at woreda level; next:
  `with_officer` or `closed`); replied questions auto-close through the `auto_close`
  timer (§6.3). Passing a question between agents is an
  assignment change, not a status change.
* Logs, metrics and audit events use `contact_ref` only; officer and agent refs may
  appear, chat ids never.

### 6.4.7 Availability and officer cover

Development Agents and officers mark their own unavailability in the bot. It is stored in Bot Services
only and nothing is written to the DA backend.

**Development Agents**
* The staff menu has "Set unavailable": from (today, tomorrow or a date), until (return
  date, at most 60 days), confirm; plus "View or cancel" and "I'm back early".
* During the window the agent is not eligible for new questions, inbox offers, "same
  Development Agent first" or Development Agent broadcasts (§6.8).
* Questions the agent holds when the window starts move at once to the next eligible
  agent (`end_reason = unavailable`; this does not count towards the 2 passed over); the
  farmer is told once.
* If every agent of a kebele is unavailable, new questions go straight to the Woreda
  Officer.
* The window ends on the return date; the agent is told "Welcome back, you will receive
  questions again."
* An agent who is away without saying so is handled by the no-answer chain (KR-07).

**Woreda Officers**
* "Set unavailable" adds a step: choose the covering Development Agents from the
  woreda's agents (Master Data kebeles of the woreda → R1 for each; active and linked
  only; pages of 8). At least one is required.
* During the window, questions that reach the end of the chain are **offered to every
  covering agent**, each in their own chat, with "I will take Q-123"; the first tap
  claims it and the others are told. The claimer has the officer's buttons for that
  question (Assign to a Development Agent, I will answer).
* Questions the officer holds when the window starts are offered to the covering agents
  at once.
* Silent cover: one reminder after 1 working day, then it stays (as KR-10). If no
  covering agent is still eligible, the question waits and goes to the officer on the
  return date.
* Moves are recorded with `role = officer_cover` and who named them.

### 6.4.8 Acceptance criteria

Tested against the DA backend stub, with a fake clock and a test working calendar.

* A kebele with no eligible agent shows "coming soon" and takes no question; it becomes
  covered within 5 minutes of an agent linking.
* A linked farmer whose registry kebele differs from the chosen one is asked once, and
  the answer is used for routing.
* Specialism mode: a Livestock question goes to a livestock agent; successive questions
  from different farmers take turns; a kebele with no agent of that specialism takes
  turns across all.
* A farmer's new question goes to the agent who last answered them when eligible, and to
  the next in turn when that agent is unavailable, unlinked or transferred.
* A "Soil, water and forests" question goes to the `NATURAL_RESOURCES` agent; a "Seed and
  fertilizer" question with no `AGRONOMY` agent goes to the `CROP_PRODUCTION` agent.
* An agent who sets themselves unavailable gets no new questions in the window; their
  held questions move at the start without counting as passed over; they get questions
  again after the return date.
* A transferred agent's unanswered questions move at the next 8-hour sweep.
* A transfer made in the DA app (a new `Effective` posting) changes the roster even if
  the DA Registry still shows the old kebele.
* An officer who is unavailable: escalations are offered to all covering agents and the
  first tap claims; with no eligible covering agent the question waits for the officer's
  return date.
* A message queued for a contact who is in a flow is delivered when the flow ends, in
  order, and the working-day wait starts at delivery.
* No reply: reminder after 1 working day; reassignment after 2 with the farmer told once;
  after 2 agents are passed over the question reaches the Woreda Officer; a passed-over
  agent's late reply is not relayed.
* A question sent on Friday at 17:00 is reminded on Monday at 17:00 (a working day later),
  not on Saturday; public holidays are skipped.
* Inbox mode: the first "I will answer" claims it and the others are told; unclaimed after
  1 working day gets one reminder; after 2 it goes to the Woreda Officer. A silent
  claimer is reminded after 1 working day and released to the officer after 2.
* The officer can assign or answer; the officer is reminded once after 1 working day.
* DA backend unavailable: routing continues on the cached roster for 24 hours, then the
  kebele shows "coming soon".
* Weekly snapshot on Friday 16:00: correct counts per kebele, woreda and zone for a seeded
  week; the chart API returns the same figures for that week afterwards; no farmer name,
  chat id or message text in any chart response or log line.
* Restart during a wait: the timer still fires once, at the right time.
* "Thank you, that answers it" closes the question; with no response it closes 2 working
  days after the last reply; a follow-up after the question was passed on reaches the
  current holder.
* A woreda with two linked Supervisors: both are offered the escalation, the first tap
  claims it and the other is told.
* No linked Supervisor and no cover: the question is `waiting`, the farmer is told once,
  the next sweep after a Supervisor links offers it, and it appears in the weekly report.
* Two agents with the same specialisation in one kebele take turns.

## 6.5 Linking staff and partners

Linking a staff member's chat lets DA broadcasts reach them on Telegram (§6.8.1). The person
shares their Telegram phone number; when it is their **registered mobile number** they are
linked at once, otherwise they prove the registered mobile with a code sent to it by SMS.
Nothing is issued in the DA app.

**Where links live.** Links are kept **only in Bot Services**, in its `staff_links` table.
The DA backend stores nothing for linking; its part is read-only: R5 (who has this phone)
and R6 (staff by area) (§6.4.5). Bot Services marks its own link inactive when a chat is
blocked or deleted.

**Who links.** Everyone in the DA Registry's staff registers whose position receives work
messages: Development agent, Senior development agent, Supervisor and Executive officer.
Communication officers send from the DA web app (§6.8) and administrators run the system;
neither links. Staff of other departments will be in a Staff Register in the DA Registry
(not built yet); R5 answers for every register, so a new register needs no change in the
bot.

**Partners.** OAN partners will come from a future **OAN Participant Registry**. The bot
already shows **I am an OAN partner** next to **I am OAN staff**; both buttons run the same
phone flow below. Today R5 answers only for DA Registry staff, so a partner who is not in a
staff register gets the not-found answer.

**Invitation.** Invitation SMS are sent by a separate **OAN Campaigns** app, not by the DA
backend. It reads the people to invite through R6 (area, optional position, paging) and
sends in waves, area by area, through OAN Messaging, so other SMS keep flowing (pacing and
broadcast ageing, §3.4). The DA app does not change.

**Bot link and start tag.** The public bot link may carry a start tag
(`t.me/<bot>?start=<tag>`): `staff` opens the **I am OAN staff** path, `participant` opens
the **I am an OAN partner** path and `farmer` opens **Link my Farmer ID**. No tag, or any
other tag, shows the main menu. A tagged link opens its path after the language and the
privacy notice when the chat has not seen them yet. The tag holds no personal data and is
the same for everyone.

1. The person opens the bot (from an invitation link, a tagged link or by searching), taps
   **I am OAN staff** or **I am an OAN partner**, then **Share my phone number**. Only their
   own contact is accepted (the shared contact's user id must be the sender's).
2. OAN Bot Services calls R5 with that phone. R5 returns a list of matches, one per record.
   An empty list: "We could not find this number in the staff directory. Enter the correct
   number registered in your profile." The step stays open: the person can type the number
   registered in their profile (any Ethiopian mobile format), and Bot Services calls R5
   with it. A code still goes only to the registered mobile R5 returns, so typing
   someone else's number links no one. A typed number that is not found counts toward the
   lockout in step 5, so the directory cannot be probed number by number.
3. Matches whose registered mobile **is** the shared number: Telegram has already verified
   that the account holds this number, so no code is needed. Bot Services stores one
   staff link per matching record in `staff_links` and names each role ("You are linked
   as …").
4. Matches found through a typed number, or through the registry's Telegram number: Bot
   Services asks **Auth** to send a code to the **registered mobile number** from R5
   (`staff_ref` instead of `farmer_id`); Auth sends it through OAN Messaging as its own OTP
   caller, and the bot says which number it went to (last two digits only). The person
   types the code; Auth checks it (a valid code works once), then Bot Services stores the
   links as in step 3. **Matches with different registered mobiles:** Bot Services sends
   one code, to the registered mobile that equals the typed or shared number; if none
   equals it, to the registered mobile of the first match. After the code it links only
   the records whose registered mobile is that mobile. Records with a different
   registered mobile are not linked, and the bot tells the person to update the mobile in
   their profile.
5. A wrong code is refused kindly; 5 wrong codes in an hour lock staff linking for that chat
   for an hour (the lockout stays in the bot). An expired code means starting again.
6. **Several links per chat.** One chat may hold several staff links, one per record (for
   example a Development Agent who is also a Grievance nodal officer). Linking again
   refreshes the chat's links. A new phone or account repeats this; the new chat's links
   replace the old chat's links for the same records.
7. **Staff and farmer links stay separate.** A chat may be linked as a farmer (§6.6) and as
   staff. **Stop** on farmer updates (TG-44) stops farmer updates only; work messages stay
   on, and the bot replies that their supervisor or the DA app can unlink the account.
8. A person who blocks the bot or deletes the chat: Bot Services marks that chat's staff
   links inactive until the person links again. Nothing is sent to the DA backend.
9. **Link counts.** `GET /links/counts?since=<date>` gives, per woreda code, the farmer
   links and staff links created since that date, for the OAN Campaigns app's statistics.
   It holds no names, phone numbers or chat ids. Its caller authenticates as for
   `POST /broadcasts`.

**Acceptance:** a shared number equal to the registered mobile links the chat at once and
the bot names the role; a phone in two records gives two staff links on the same chat; a
typed number or a Telegram-number match gets a code at the registered mobile and links
after the code; when the matches hold different registered mobiles, one code goes to the
mobile chosen in step 4 and only the records with that mobile are linked, while the person
is told to update the mobile in the others; an unknown number (empty R5 list) is refused without a code with the
not-found text above; a wrong code is refused and five lock linking for an hour; **I am an
OAN partner** runs the same flow; a `staff`, `participant` or `farmer` start tag opens its
path and no tag shows the main menu; Stop from a chat that is both farmer and staff stops
farmer updates and leaves work messages on; a blocked chat's staff links become inactive
with no call to the DA backend; link counts per woreda match the links created since the
date and carry no personal data; the DA backend is only read (R5, R6).

## 6.6 MOD-08: Farmer linking (OTP to the registered phone)

Linking tells the bot which registered farmer it is talking to. It is offered in the main
menu (**Link my Farmer ID**). **Broadcasts on Telegram (§6.8)** need it, and MOD-06/07
later. It is built in this release, with broadcasts (§8.1).

![Farmer linking](diagrams/t4-farmer-linking.png)

**Steps**
1. The farmer taps Link my Farmer ID and types their Farmer ID.
2. The farmer taps Share my phone number (Telegram's contact button). OAN Bot Services
   accepts it only if the shared contact's user id equals the sender's.
3. OAN Bot Services gets the registered phone and the registered **kebele code** for the
   Farmer ID from the beneficiary API. An unknown ID and a missing phone give the same
   kind message (visit the kebele office).
4. OAN Bot Services asks the Auth service to send an OTP to the **registered** phone.
   Auth sends it through OAN Messaging as its own OTP caller. The bot shows only the last
   two digits of the number.
5. The farmer types the code; OAN Bot Services asks Auth to verify it.
6. On success OAN Bot Services stores the link (contact, Farmer ID, a fingerprint of the
   registered phone, the registry area codes, time) and creates the subscription row with
   updates on (§6.8.1). Broadcasts always use the registry area.
   * **Same number:** the Telegram number equals the registered phone.
   * **Alternate number:** the Telegram number differs; the OTP to the registered phone
     approves it. It is used only for Telegram-specific updates, never written to the
     registry, never given to SMS senders and never logged.
7. **Stop** turns updates off; the link is deleted 90 days later unless updates are
   turned on again (§5.4). A new link from another Telegram account replaces the old one.
   If the registered phone changes, the link must be approved again.

| Call | Inputs and outputs |
|---|---|
| Beneficiary API: registered phone and area | Farmer ID → phone and Master Data area codes, or not found (new lookup) |
| Auth: issue linking OTP | Farmer ID, registered phone, link request id → sent, or rate-limited (new service-client route) |
| Auth: verify linking OTP | link request id, code → valid, invalid or expired |

**Acceptance:** the OTP always goes to the registered phone; someone else's contact is
refused; 5 wrong codes in an hour lock linking for an hour; OTP expiry is set by Auth
(at most 30 minutes); the alternate number never reaches the registry, SMS senders or
logs; linking makes no call to OAN Messaging (Auth sends the OTP). The code the farmer
types lives only in the sealed update until it is handled, and is never logged.

## 6.7 MOD-06 and MOD-07: Verified status checks (deferred)

> **Deferred, not supported in this release** (TG-36). Kept as the design for a later
> release; nothing in this section is built or tested now.

Do not build in Phase 1; reserve the menu slot and the adapter interface. Verification
is decided (TG-30): linked Farmer ID only.

* Interface: `check_status(reference, farmer_id) -> {status_label, updated_date} | not_verified`.
* The farmer must be linked (§6.6); the check uses the Farmer ID from the link.
* The comparison happens in the Grievance service or A2C backend, never in the bot. A
  failed check returns the same message as an unknown reference; lock out after 3
  failures in an hour.
* Needs new bot-only routes in both backends, behind the APISIX gateway.

## 6.8 Area broadcasts through the bot

The **DA web app** is the design: its Broadcast screen (`oan_da_app_ui`, `/broadcast`,
FR-10) and its Knowledge Base "Send to farmers" (FR-11). Senders write, choose the area,
recipients and channels there; the bot only delivers the Telegram copy, as OAN Messaging
delivers the SMS copy. Bot Services adds no rule the app does not have; a change to the app's behaviour is a decision for the DA team and ATI,
not for this specification.

| Sender (role in the DA app) | Recipients | Area |
|---|---|---|
| Communications Officer, OAN Administrator | All farmers | A whole region, zone or woreda the sender may read (region allowed, TG-42) |
| Anyone with DA Broadcast `create` (Communications Officer, Development Agent, OAN Administrator) | All Development Agents | An area the sender may read, under the DA backend's own rule since `656985b` |
| Knowledge Base "Send to farmers" | Farmers | One woreda; English or Amharic (not wired yet) |

Farmer broadcasts belong to the Communications Officer (the FSD; checked with the user 20
November 2026). The DA app offered "All farmers" to every sender; the DA broadcast kit
limits it (`integrations/kits/oan_da_app_services/broadcast-channels/`, VALIDATION-REPORT
V-01).

**What a broadcast carries (from the app):** signal source (Knowledge, Emergency, Weather,
Informational), title (3–140 characters), one message, optional evidence files (PDF, JPG
or PNG up to 5 MB each), the channels ticked (In-app, SMS, Telegram) and the app's
`client_op_id`. There is no approval step and no priority field.

**Language.** The message is sent **as written**, in one language, to every recipient,
and the SMS copy is the same text (TG-46). It is not translated; the farmer's chosen bot
language applies to the bot's own texts only. A text per language is a later enhancement
that needs DA app changes.

### 6.8.1 Who receives it

* **Farmers: linked farmers only** (§6.6), by their **registry area**, whose updates are on
  and whose subscription is active. A farmer who has not linked gets no broadcasts on
  Telegram. The privacy notice says that linked farmers receive official updates for their
  area; **Updates on/off** turns them off and on again.
* Bot Services keeps one subscription row per linked farmer: `contact_ref`, Farmer ID,
  registry region, zone, woreda and kebele codes, language, updates on or off, state
  (`active`, `stopped`, `unreachable`) and the Telegram chat id (needed to send the copy
  through OAN Messaging; never logged). No name or phone. There is **no inactivity
  expiry**: the row stays while the chat is reachable, and a stopped, blocked or deleted
  chat is deleted 90 days after it stopped (TG-40).
* **Development Agents:** the roster (R1) of every kebele in the area: active agents who
  have an active link in Bot Services' own `staff_links` (§6.5), minus the sender. The DA
  backend stores no link.

### 6.8.2 `POST /broadcasts`

Caller: the DA backend with its Keycloak service account, only when Telegram is ticked.
The contract follows OAN Messaging's (§3.1–3.4) wherever it can, so one client handles
both channels.

| Field | Notes |
|---|---|
| `Idempotency-Key` (header) | The app's `client_op_id`. First request `202`; the same key and body returns the original (`200`); the same key with a different body is `409 idempotency_conflict`. Bindings kept at least 30 days; compared by keyed HMAC fingerprint |
| `recipients` | `farmers` or `das` |
| `scope` | `{level: region, zone, woreda or kebele, code}` (Master Data codes) |
| `sender_ref`, `sender_role` | The DA web app has already checked the role and area; Bot Services records both in the audit |
| `source` | `Knowledge`, `Emergency`, `Weather` or `Informational` |
| `source_reference` | Names the business event (for example `da_broadcast:BC-2210`); never personal data |
| `title`, `body` | Sent as one plain-text Telegram message: the title on its own first line, then the message (no bold in Phase 1, TG-34); `language` when the app sends one (Knowledge Base), recorded for reporting only |
| `evidence` | Optional files. **Not sent on Telegram in Phase 1** (TG-34); accepted and recorded so the app's request stays valid |
| `expires_at` | Optional, RFC 3339 with an offset, at most 7 days ahead, set by the caller and never extended (as for SMS) |

* Response `202`: `broadcast_id`, `recipients`, and `not_on_telegram` (refs of Development
  Agents not linked to the bot).
* `GET /broadcasts/{id}`: counts per status, with OAN Messaging's names: `accepted`,
  `sending`, `sent`, `failed`, `expired`, `unknown`. Telegram gives no delivery receipt,
  so a successful send ends at `sent` (TG-46); there is no "delivered" or "read" for
  Telegram. A copy no longer eligible when its turn comes is `failed` (`not_eligible`); one
  cancelled in OAN Messaging is `failed` (`cancelled`).
* `GET /broadcasts/{id}/telegram-recipients`: the Farmer IDs whose Telegram copy is `sent`.
  Still served, but the DA kit no longer uses it (§6.8.3).
* Errors are `application/problem+json` with OAN Messaging's `code` values
  (`unauthenticated`, `forbidden`, `not_found`, `validation_failed` with `errors[{field,
  code}]`, `idempotency_conflict`, `payload_too_large`, `unsupported_media_type`,
  `service_unavailable`). No `429`; unknown fields are rejected; submitted values are
  never echoed.

### 6.8.3 SMS copy: sent independently

Decided 24 November 2026 (TG-45); this replaces "Telegram first". When both channels are
ticked, the DA backend submits the SMS copy and the Telegram copy **independently**, each
in its own background job. The SMS goes at once and neither waits for the other. Every
registered farmer of the area with a phone gets the SMS, and every Development Agent of
the area (minus the sender); someone on both channels may get both copies.

The farmers of the area, with their registered phones, come from the farmer registry's
**beneficiary API** by Master Data area code (`GET /api/v1/farmers?level=&code=`, cursor
paging; ID-01 and ID-04, and the kit's `docs/BENEFICIARY-API-REQUIREMENTS.md`). The SMS
copy is the message as written and may take up to 3 SMS parts (SMS-09).

SMS purpose (§3.1): `Emergency` and `Weather` go as `alert`; `Knowledge` and
`Informational` as `broadcast` (SMS-03 revised, §8.2). The DA backend's caller is allowed
both.

### 6.8.4 Delivery

* **OAN Messaging sends each Telegram message** (SMS-02 revised, TG-04). Bot Services
  chooses the recipients, then submits one `POST /api/v1/messages/telegram` per recipient
  as its own OAN caller, with the recipient's chat id (from the subscription row, or for
  Development Agents from Bot Services' `staff_links`, never from the DA backend), the text (TG-34), `expires_at` from the request, a
  `source_reference` naming the broadcast (never personal data) and one idempotency key per
  recipient, so a retry is never a second message.
* **Re-check and cancel** (TG-41): just before handing each copy to OAN Messaging, Bot
  Services checks again that the farmer's updates are on and the subscription is active;
  if not, the copy is `failed` (`not_eligible`) and is not sent. When a farmer turns
  updates off or stops, copies still waiting in OAN Messaging are cancelled
  (`POST /api/v1/messages/{id}/cancel`). A copy a worker has already taken is not recalled.
* Purpose as for the SMS copy (SMS-06): `Emergency` and `Weather` go as `alert`,
  `Knowledge` and `Informational` as `broadcast`, so an `Emergency` broadcast goes ahead of
  other broadcasts. The bot's replies go through OAN Messaging too, as `transactional`,
  and are claimed before waiting broadcasts, so a broadcast never holds them up.
* Bot Services submits recipients interleaved across woredas (TG-35), so a zone sent as
  many woredas makes progress in every woreda.
* Pace: OAN Messaging's one bot-wide Telegram limit, **default 20 a second** (TG-08), for
  replies and broadcasts together, under Telegram's 30 for the bot; `retry_after` is
  honoured. The SMS copy is paced by OAN Messaging's SMS limit.
* OAN Messaging's rules apply unchanged (§3): `expires_at` is checked before every send
  (recipients not reached are `expired` and get the SMS copy); an attempt whose outcome
  cannot be proven is `unknown` and **never resent**; temporary errors (429 with `retry_after`, network before the request left) are
  retried, then `failed`.
* Bot Services reads each message's status from OAN Messaging to build the counts of
  `GET /broadcasts/{id}` (TG-20). A farmer who blocked
  the bot or deleted their account comes back as `failed` with that reason: Bot Services
  marks the subscription so later broadcasts skip them, and never retries (TG-09).
* Link previews off for farmers (OAN Messaging's Telegram adapter sets this).

**Acceptance:** a broadcast with Telegram ticked reaches the linked farmers (or the
Development Agents) of that region, zone, woreda or kebele whose updates are on, and
nobody else; an unlinked farmer of the area gets nothing on Telegram; a repeat
`Idempotency-Key` sends nothing twice and returns `200`; `GET /broadcasts/{id}` shows the
counts the app's history shows, ending at `sent`; the SMS copy goes at once to every
farmer of the area with a phone, whatever happens on Telegram; a farmer who turns updates
off during a broadcast gets no further copy; an expired broadcast stops sending; an
`unknown` send is never repeated; an Emergency broadcast overtakes a running
Informational one; bot replies stay under 5 seconds during a running broadcast; a
Development Agent broadcast skips the sender and returns agents not on Telegram.
