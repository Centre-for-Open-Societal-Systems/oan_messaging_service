# OAN Messaging Service (Frappe app)

A reusable Frappe app that sends SMS (straight to the **8028 gateway**) and Telegram messages
from any Frappe service (A2C Credit, Grievance, DA, Auth, ...), with no separate messaging server. It owns the
parts every caller would otherwise rebuild:

- Frappe's core **SMS Log** as the SMS outbox and audit trail: one row per message, with its
  status (_Queued_, _Sent_, _Delivered_, _Failed_ or _Unknown_) in `oan_*` custom fields the app
  adds on install and migrate. Telegram messages keep their own **OAN Message** outbox;
- two kinds of SMS: **confidential** (sent at that moment, text never stored) and
  **non-confidential** (stored in SMS Log, sent by a background job right after commit or left
  _Queued_ for the scheduler, like Email Queue);
- a one-minute scheduler sweep
  (`FOR UPDATE SKIP LOCKED`, one commit per row, so it is safe with several workers);
- 8028 outcome rules: _Sent_ means queued at 8028, never delivered; a message that **may**
  have reached 8028 (timeout, malformed answer, 5xx other than 500, 429) is _Unknown_ and
  never resent, because 8028 has no idempotency key; only a provable non-delivery
  (connection refused, HTTP 500) is retried, with backoff up to `Send Attempts`;
- Telegram through the Bot API: plain text with link previews off, to a chat that has started
  the bot; flood control (429) is retried after the wait Telegram asks for. Telegram never
  reports delivery, so a sent message stays _Sent_;
- the **delivery callback** (`sms_status`): 8028 reports _Delivered_ or _Rejected_ and the row
  is updated;
- the length check: up to three SMS parts for queued SMS (160 GSM-7 characters or 70 in one
  part, 153 or 67 per part when longer; OTPs through the `send_sms` hook stay one part), and a valid mobile number checked with `phonenumbers` and sent in the national form
  8028 expects. A number without a country code is read in the country set in System Settings;
- a daily **purge**: finished rows keep only delivery metadata after a retention period
  (default 7 days); the text is cleared and the recipient masked;
- **OAN Messaging Settings**: gateway URL, client secret, certificate paths, callback secret,
  Telegram bot token.

Status: **trial build, not released**. Licensed under the MIT License (see `LICENSE`).

## Repository layout

- `oan_messaging_service/`: the Frappe app.
- `service/`: the former standalone messaging service, kept only as the reference while its
  Telegram and bot features move into the app. It is removed once they have.

## Use it from a caller app

1. Add `required_apps = [..., "oan_messaging_service"]` to the caller app's `hooks.py`.
2. At each business event, inside the transaction, call (non-confidential):

```python
from oan_messaging_service.api import queue_sms

queue_sms(
	recipient=farmer.mobile_no,
	text=_("Your loan application {0} was received.").format(name),
	purpose="transactional",          # or "alert", "broadcast"
	source_reference=f"loan-app:{name}:received",
	reference_doctype="A2C Loan Application",
	reference_name=name,
	event="received",
	dispatch="background",            # default; or "scheduler"
	queue="short",  # worker queue for "background": "short", "default" or "long"
)
```

`dispatch="background"` enqueues a job right after the transaction commits.
`dispatch="scheduler"` only inserts the _Queued_ SMS Log row; the scheduler sends it within a
minute (like Email Queue). `queue_sms` never raises and returns the `SMS Log` name, or `None`
(disabled, invalid number or text, already expired). `messages_for(doctype, name)` lists the delivery state of
every message about a record.

`queue_telegram(chat_id=..., text=..., purpose=..., source_reference=..., reply_markup=None)`
queues a Telegram message the same way; `reply_markup` is a Bot API reply markup object.

**Confidential SMS** (OTPs, secrets) are never queued, because the queue stores the text. Call
`oan_messaging_service.api.send_confidential_sms(recipient=..., text=...)`: it sends at once, in
your own request or job, raises `SmsNotSent` on any failure, and leaves an SMS Log row with a
masked number, no text and the 8028 id (so the delivery callback still updates it). Modules that
already send through Frappe's sender can register the `send_sms` hook instead, in their
`hooks.py`: `send_sms = "oan_messaging_service.sms_hook.send_sms"`.

## Configure a site

Set **OAN Messaging Settings** in the desk, or from the environment on every deploy with
`oan_messaging_service.site_settings.sync_settings` (`OAN_MESSAGING_SETTINGS` as a JSON map of
field names, plus `OAN_MESSAGING_CLIENT_SECRET`, `OAN_MESSAGING_CLIENT_KEY`, `OAN_MESSAGING_CALLBACK_SECRET`
and `OAN_MESSAGING_TELEGRAM_BOT_TOKEN`).

| Field                                         | Meaning                                                                                                                                                                         |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `enabled`                                     | Nothing is sent while it is off.                                                                                                                                                |
| `base_url`                                    | The https URL of the 8028 SMS API. Required: there is no default, and sending stays off until it is set.                                                                        |
| `client_secret`                               | Issued by 8028. Stored encrypted.                                                                                                                                               |
| `client_cert`                                 | The certificate 8028 registered, as PEM text.                                                                                                                                   |
| `client_key`                                  | Its private key, as PEM text. Stored encrypted.                                                                                                                                 |
| `ca_cert`                                     | Optional CA for 8028's server certificate, as PEM text.                                                                                                                         |
| `callback_secret`, `callback_secret_previous` | What 8028 sends as `clientSecret` in delivery callbacks. While you rotate it, put the old value in `callback_secret_previous` so no update is refused, and clear it afterwards. |
| `send_to_all_numbers`                         | Off by default: only numbers in `allowed_recipients` are sent (empty blocks all SMS). Set to `1` in production to send to all valid numbers.                                    |
| `allowed_recipients`                          | Comma or newline-separated mobile numbers allowed when `send_to_all_numbers` is off.                                                                                            |
| `telegram_bot_token`                          | The bot's token from BotFather. Telegram is off until it is set. Stored encrypted.                                                                                              |
| `telegram_api_url`                            | `https://api.telegram.org`; only change it for a local Bot API server.                                                                                                          |

The certificate and key can be pasted into the form (a one-line field loses the line breaks,
and they are rebuilt) or set through the API, for example
`PUT /api/resource/OAN Messaging Settings/OAN Messaging Settings`. On save the app checks that
the certificate and key belong together. For each send they are written to private temporary
files and deleted straight afterwards.

## Delivery callbacks

Register `/api/method/oan_messaging_service.api.sms_status` (or a path your gateway rewrites to
it) with 8028. The method checks the callback secret in constant time. Mutual TLS is the
gateway's job: expose the method only behind a listener that requires 8028's client certificate.

## Branches, environments and promotion

| Branch    | Purpose                                                              | Deploys to |
| --------- | -------------------------------------------------------------------- | ---------- |
| `develop` | Integration branch. Every change is a pull request into `develop`.   | New Dev    |
| `staging` | What runs on staging. Changes only through a promotion pull request. | staging    |
| `main`    | Released code; release tags are cut here.                            | (release)  |

1. Branch from `develop` (`feat/...`, `fix/...`, `ci/...`, `docs/...`) and open the pull request against `develop`. Merge once the checks are green and the change is reviewed.
2. The merge builds and delivers to New Dev automatically.
3. **Promotion:** a maintainer opens one pull request `develop` → `staging` and merges it with a merge commit (no squash or rebase, so `staging` keeps the commits New Dev ran). The push to `staging` builds and delivers to staging. Staging builds are started only by that push, never by a branch scan.
4. Never commit to `staging` directly. A fix goes into `develop` first and is promoted.
5. Release: pull request `staging` → `main` after staging sign-off, then tag.

Requested protection for `develop` and `staging` (set by an organisation admin): pull request required, checks green, no force push, no deletion. The default branch should be `develop`.

**This repository**

- Jenkins job: Oan Services » Messaging » oan_messaging_service
- `develop`: builds `eoan/oan_messaging_service/oan-messaging` and pins it in oan-helm's dev values (the current `develop` has no Jenkinsfile, so nothing is built until one is restored)
- `staging`: pins the image New Dev ran into oan-helm's staging values when `staging` holds exactly the code it was built from
- Versions: `eoan/<repo>/<image>:<version>-develop.<build>` (the image tag equals the chart version where there is a chart); tags are immutable, so the version is raised whenever the Jenkins job is recreated

### Promote button

Instead of merging the promotion pull request, run **Promote branch** in Actions with its number. It takes only an open
pull request of this repository from `develop` to `staging` or from `staging` to `main`, wants the latest run of every
workflow on its last commit to be green, and then moves the target branch to exactly that commit, without a merge
commit. It never forces.

- It refuses when the target branch has commits that the source branch lacks, and names them. A pull request merged with
  a merge commit leaves such a commit: bring the target branch back into the source branch first.
- It refuses when the commit has no check at all.
- The move starts no GitHub workflow that runs on a push.
- A promotion that GitHub refuses because it changes a workflow file has to be pushed by hand.
- GitHub shows the button only when `promote.yml` is on the default branch.
