# Lead Orbit: technical overview

Lead Orbit (internal name `signalcraft`, still used for the Python package, Celery app, database and Docker project)
is a multi-tenant SaaS for lead generation and sales, built India-first with the US (and, behind switches, the UAE)
as further markets. This document describes how it is built, for engineers and technical reviewers. Every claim
points at the code; where something is partial or switched off, it says so.

Related documents: [ARCHITECTURE.md](ARCHITECTURE.md) (original design and ER diagram),
[SERVER_SETUP.md](SERVER_SETUP.md) (step-by-step production install), [DEPLOYMENT.md](DEPLOYMENT.md),
[../DEVELOPMENT_STATUS.md](../DEVELOPMENT_STATUS.md).

---

## 1. Purpose and users

Small and mid-sized businesses (agencies, B2B sellers, clinics, education, IndiaMART/JustDial sellers) use one
workspace to **capture** leads, **work** them, and **convert** them:

| Stage | Modules |
| --- | --- |
| Capture | Lead forms (embeddable), lead sources (IndiaMART push/pull, JustDial, Google Ads lead forms, generic webhooks), website AI chatbot, booking pages, prospect finder (open data), AI receptionist (inbound calls) |
| Work | Contacts/audience (import, segments, consent), CRM (companies, pipelines, deals, tasks, notes, timeline, scoring, assignment, SLA), unified inbox, live chat, Lead Orbit Meet video calls, quotes and UPI payment requests |
| Convert / nurture | Email campaigns (A/B subject tests), cold email outreach sequences from the customer's own mailboxes, AI voice calls (outbound and inbound) on the customer's own Exotel, Plivo or Twilio numbers, automation workflows, AI Team (assistant + agents + Slack) |
| Platform | Organizations, applications, RBAC and custom roles, prepaid wallet and Starter/Pro plans, developer API + webhooks, Google Sheets / Zapier / Make, DPDP privacy tooling, Help and support tickets, the leadorbit.si website assistant, platform admin console |

Users are: **organization members** (owner, admin, application manager, campaign manager, analyst, viewer, sales
rep, or a custom role), **their leads** (who only ever see public pages: forms, booking pages, chat widget, quote
pages, meeting links, the "Manage my data" portal) and **platform staff** (super admin, and support staff who answer tickets and are read-only elsewhere).

Scale of the codebase today: ~78k lines of Python in `backend/app`, ~67k lines of TypeScript in `frontend/src`,
~181 SQLAlchemy tables, ~750 route handlers, 59 Alembic migrations, ~770 pytest tests and 25 Playwright specs.

## 2. Architecture

```mermaid
flowchart LR
  subgraph Clients
    SPA[React SPA<br/>app users]
    PUB[Public pages & embeds<br/>forms, booking, chat widget,<br/>quotes, /m/ meeting links]
    API3[API-key clients<br/>Zapier, Make, scripts]
  end

  subgraph VPS["Single VPS (Docker Compose)"]
    CADDY[Caddy<br/>TLS, Let's Encrypt]
    NGINX[nginx container<br/>static SPA + proxy /api /embed]
    BE[FastAPI backend<br/>uvicorn x2 workers]
    WK[Celery worker<br/>queues: default, email, campaigns,<br/>imports, webhooks, prospects]
    BEAT[Celery beat<br/>exactly one]
    DB[(MySQL 8.4)]
    RD[(Redis 7<br/>broker, rate limits,<br/>Meet pub/sub)]
    BK[backup container<br/>nightly mysqldump]
  end

  SPA & PUB & API3 --> CADDY --> NGINX --> BE
  BE --> DB
  BE <--> RD
  WK --> DB
  WK <--> RD
  BEAT --> RD
  BK --> DB

  BE & WK --> EXT
  subgraph EXT[External providers]
    TEL[Customer's Exotel / Plivo / Twilio, or numbers bought via Vobiz<br/>+ Sarvam AI speech-to-text and text-to-speech]
    OR[OpenRouter<br/>LLM, embeddings, STT]
    PAY[Cashfree / Razorpay]
    MAIL[SES / SMTP<br/>customer SMTP/IMAP, Gmail, Graph]
    OAUTH[Google, Microsoft, Zoom,<br/>Slack OAuth]
    CF[Cloudflare TURN]
    S3[S3-compatible storage<br/>files + off-site backups]
  end
  TEL -- webhooks / WebSocket --> BE
  PAY -- webhooks --> BE
```

Layering inside the backend (`backend/app`):

| Layer | Path | Rule |
| --- | --- | --- |
| Routers | `api/v1/*.py` (assembled in `api/v1/router.py`), `api/public_api.py`, `api/embed_*.py` | HTTP only: validate input with Pydantic, resolve the tenant context, call a service, commit. |
| Dependencies | `api/deps.py` | JWT auth, active-session check, `OrgCtx` / `AppCtx` resolution. |
| Services | `services/<domain>/` | All business rules and permission checks. |
| Providers | `providers/email`, `providers/voice/` (exotel, plivo, twilio, codec), `providers/payments.py` | One adapter per external system, each with a simulation twin. |
| Models | `models/*.py` | SQLAlchemy 2 declarative models. |
| Tasks | `tasks/*.py`, `workers/celery_app.py`, `workers/dispatch.py` | Celery jobs and the beat schedule. |
| Core | `core/` | Settings, security, crypto, permissions, rate limiting, errors, logging, metrics. |

The frontend (`frontend/src`) mirrors this: `api/client.ts` (Axios + token handling), `api/<domain>.ts` (typed
calls), `api/queries.ts` (TanStack Query hooks), `modules/<domain>/` (pages), `routes/` (router and guards). The
frontend holds no business rules; the API is authoritative.

## 3. Tech stack and why

| Choice | Why |
| --- | --- |
| **FastAPI + Pydantic v2** | Typed request/response models, automatic OpenAPI (`/docs`), dependency injection that fits tenant resolution well, native WebSockets for Meet signalling and the call audio streams. |
| **SQLAlchemy 2 (sync) + PyMySQL** | Mature ORM with `with_for_update()`, `skip_locked`, savepoints (`begin_nested`) for idempotent inserts. Route handlers are sync and run in FastAPI's thread pool; the few async paths (WebSockets) push DB work to threads (`services/meetings/session.py`, `services/voice/relay.py`). |
| **MySQL 8 (MariaDB 10.4+ locally)** | Cheap, well understood to operate on one box, FULLTEXT search used for chatbot knowledge retrieval. SQLite support was removed on purpose (`core/database.py` refuses non-MySQL URLs) so dev, tests and prod behave the same. |
| **Alembic** | Versioned migrations, run by a one-shot `migrate` container before the API starts. |
| **Celery + Redis** | Background sends, imports, webhooks, crawling and a beat schedule. Redis also backs rate limiting and Meet pub/sub. |
| **React 19 + Vite + TypeScript** | Fast builds, strict typing (`tsc -b` gates the production build). |
| **TanStack Query** | Server-state caching and invalidation; no global client store for server data. |
| **Tailwind + Radix primitives** | Accessible components (dialogs, menus, selects) without a heavy UI kit. |
| **React Flow (`@xyflow/react`)**, **GrapesJS**, **Recharts** | Automation builder canvas, drag-and-drop email editor, analytics charts. |
| **OpenRouter** (via the `openai` SDK as HTTP client) | One key and one bill for every AI feature; models are config strings (`AI_MODEL`, `AI_MODEL_FAST`, `EMBEDDING_MODEL`, `MEET_TRANSCRIBE_MODEL`). |
| **Bring your own number** | Customers buy numbers from Exotel, Plivo or Twilio and connect their account; Lead Orbit holds no numbers and sells only the speech and AI (₹4.99 a minute in India). All three stream call audio both ways over a WebSocket, so one bridge serves them. |
| **Sarvam AI speech** | Streaming speech-to-text (saaras) and text-to-speech (bulbul) WebSockets used for the conversation on every provider's calls (`services/voice/speech.py`); built for Indian languages and Indian English. |
| **Docker Compose on one VPS + Caddy** | Lowest operational cost for an early product; Caddy handles certificates automatically. |

## 4. Multi-tenancy model

```
User ──< OrganizationMember (role_key, custom_role_id) >── Organization (wallet, plan, country)
                                                              └── Application ──< ApplicationMember (role_key) >── User
                                                                    └── all tenant data (contacts, deals, forms, …)
```

* **Organization** is the billing and membership boundary (one wallet, one subscription).
* **Application** is the data boundary: a workspace for one brand or business unit with its own contacts,
  settings, timezone and country.
* **`TenantMixin`** (`models/audience.py`) adds `organization_id` and `application_id` (both FK, `ON DELETE
  CASCADE`) to every tenant-owned table; about 130 models use it. Services always filter by the ids taken from the
  resolved context, never from the request body; ids inside bodies are validated against the caller's
  organization before use.
* **Context resolution** (`services/tenancy.py`): `resolve_org_context` and `resolve_app_context` join the
  target row with the caller's membership in one query. No membership means **404**, not 403, so the existence of
  other tenants' records is never confirmed. Suspended organizations get `403 ORG_SUSPENDED`.
* **Isolation is tested**: `tests/test_isolation.py` and per-module tests assert that another organization (and
  another application in the same organization) gets 404 on every resource.

## 5. RBAC, custom roles and record-level visibility

* **Built-in roles and permissions** live in code (`core/permissions.py`): 8 roles (`owner`, `admin`,
  `application_manager`, `campaign_manager`, `analyst`, `viewer`, `sales_rep`, internal `platform_support`) and 57
  permissions such as `audience.export`, `campaigns.launch`, `crm.manage`, `privacy.manage`, `ai.manage`.
  Each module has its own: `whatsapp.*`, `social.*` (Messenger/Instagram), `voice.*` (AI calls and receptionist),
  `bookings.*` (booking pages, Meet), `lead_sources.*`, `quotes.*`, `prospects.*`, `outreach.*`. They were split
  from the shared `chat/campaigns/forms/crm` ones; `MODULE_SPLIT` gives every built-in role the module permissions
  its shared ones used to cover, and migration 0074 did the same for custom roles saved before the split. The
  mapping is mirrored into `roles`/`permissions`/`role_permissions` tables (`core/rbac_sync.py`) for display only;
  enforcement reads the code.
* **Rank rule**: `can_assign()` lets people grant only roles strictly below their own (owners grant anything); an
  organization always keeps an owner.
* **Org-wide vs app-scoped**: owners/admins see every application; other roles need an `ApplicationMember` row.
  An application-level role can narrow but never widen the organization role (`effective_app_role`).
* **Custom roles (Pro)** (`services/custom_roles.py`): an org builds a role from `GRANTABLE_PERMS` (application
  work only; never member management, billing or data-subject requests), grouped per module in the picker; `IMPLIES`
  adds what a permission needs (edit includes view, quotes need deals). The member keeps a built-in base role
  (`viewer` or `sales_rep`) that decides application access and visibility. If the org drops to Starter, the
  member silently falls back to the base role.
* **Record-level visibility** (`services/visibility.py`): `sales_rep` (and own-records custom roles) see only the
  contacts, deals, tasks, chats, inbox threads and bookings they own or are assigned. Services pass queries
  through `scoped()` / `ensure_visible()`, so a hidden record is a 404 like another tenant's.
* **MFA gate**: if an org requires 2FA for owners/admins, those without it lose `MFA_GATED_PERMS` (org update,
  members, billing, privacy) until they enrol (`tenancy.mfa_gate`). TOTP with encrypted secrets and single-use
  recovery codes lives in `services/mfa_service.py` and `core/totp.py`.
* **Support access**: platform staff open a time-limited read-only `SupportGrant` (15 min to 4 h, with a reason);
  it is written to the customer's audit log and their admins are notified.

## 6. Request lifecycle

1. **Edge**: Caddy terminates TLS and forwards to the `frontend` nginx container on `127.0.0.1:8090`; nginx serves
   the SPA and proxies `/api` and `/embed` to `backend:8000` with WebSocket upgrade, `proxy_buffering off` (for
   server-sent events) and a friendly `503 UPDATING` during deploys (`frontend/nginx.conf`).
2. **Middleware** (`app/main.py`): request id (`X-Request-ID`), structlog context, security headers
   (`X-Content-Type-Options`, `X-Frame-Options: DENY` except on embeddable pages, `Referrer-Policy`,
   `Cache-Control: no-store` on API responses), Prometheus timing, and a separate CORS layer for embed endpoints
   that customers' websites call.
3. **Authentication** (`api/deps.py:get_current_user`): an HS256 JWT access token (15 minutes) in the
   `Authorization` header. The token carries a session id (`sid`), and every request checks that the
   `user_sessions` row is still active, so logout, password change and suspension take effect immediately.
4. **Tenant context**: `OrgCtx` / `AppCtx` dependencies resolve membership, effective role and permissions.
5. **Authorization**: services call `ctx.require(Perm.X)`, plan checks (`plans.require_feature`,
   `plans.check_limit`) and, for sales reps, visibility scoping.
6. **Errors** use one envelope: `{"error": {"code", "message", "details", "request_id"}}` (`core/errors.py`).

**Token handling in the browser** (`frontend/src/api/client.ts`): the access token lives only in a JS variable
(never `localStorage`), so XSS cannot read a long-lived credential from storage. The refresh token is 48 random
bytes in an `httpOnly`, `SameSite=Strict`, `Secure` cookie scoped to `/api/v1/auth`; only its SHA-256 hash is
stored. Refresh is single-flight (parallel 401s cause one rotation). **Rotation with reuse detection**
(`services/auth_service.py:refresh`): presenting an already-rotated token revokes the whole session family, with
a 30-second grace window for the "response lost during a page reload" case, as long as the successor token was
never used.

Other auth paths: "Continue with Google" (OIDC with PKCE, state JWT bound to a browser cookie,
`services/google_login.py`), and API keys for the public API (`lo_live_…`, SHA-256 hashed, scoped to one
application, rate limited per key, `services/developers/api_keys.py`).

**Claude connector (MCP).** `POST /mcp` is a remote MCP server (`api/connector.py`, `services/connector/`):
hand-written, stateless JSON-RPC over Streamable HTTP with plain JSON responses (initialize, ping, tools/list,
tools/call). People add `https://<host>/mcp` as a custom connector in Claude; Claude finds the OAuth server through
`/.well-known/oauth-protected-resource` (the 401 carries `WWW-Authenticate: Bearer resource_metadata=...`), registers
itself (RFC 7591, public client), and sends the person to the app's `/oauth/authorize` consent page (pick a workspace,
"Allow changes" on or off). Codes are single-use with PKCE S256; access tokens (`lo_oat_`, 1 hour) and refresh tokens
(`lo_ort_`, 30 days, rotated on every use) are stored as SHA-256 hashes in `connector_grants`. A request runs as the
person (`resolve_app_context`) with permissions narrowed to the API-key scopes (read, or read and write), so sales
reps see only their own records and leaving the workspace ends the connection. API keys (`lo_live_`, Pro) also work
on `/mcp`; OAuth connections work on every plan. Tools read contacts, deals, tasks, pipelines, forms, bookings and
quotes with their payment status, and make safe CRM edits (save a contact, tags, notes, tasks, create and move deals)
through the app's own services; none sends anything, deletes, or spends wallet money. Each change is in the audit log
as `connector.change` ("... via Claude"). Connections are listed and disconnected in Settings → Integrations, where an
admin can also turn AI connectors off for the workspace (`application_settings.extra.ai_connectors_enabled`; off
blocks new connections and every `/mcp` request, API keys included). Hardening: a rotated refresh token used again
after 30 seconds ends the connection (`prev_refresh_hash`); `/mcp` checks the `Origin` and `MCP-Protocol-Version`
headers; a `resource` (RFC 8707) other than this server's `/mcp` is refused; ended connections, expired codes and
unused clients are purged by `purge_expired_auth_records`.

## 7. Data model overview

Conventions (`models/base.py`): UUID string primary keys generated in Python; `created_at`/`updated_at` on every
table; `UTCDateTime` stores naive UTC `DATETIME(6)` and returns aware datetimes; a fixed constraint naming
convention so migrations are deterministic; `JSONText` (LONGTEXT) for deeply nested documents that MariaDB's JSON
check rejects; soft deletes on users, organizations and applications.

| Area | Main tables (models file) |
| --- | --- |
| Identity | `users`, `user_sessions`, `email_verifications`, `password_resets` (`user.py`) |
| Tenancy | `organizations`, `organization_members`, `custom_roles`, `invitations`, `applications`, `application_members`, `application_settings` |
| Audience | `contacts` (generated `email_key`/`phone_key` with per-app unique indexes for dedupe), custom attributes, lists, tags, segments (JSON rules compiled to parameterised SQL), imports, consent records, suppression entries (hashed, survive erasure) |
| CRM | companies, pipelines, stages, deals, tasks, notes, activities, `crm_events` (event log that drives automations, webhooks and agents) (`crm.py`), quotes and UPI payment requests (`quotes.py`) |
| Channels | email campaigns/messages/events, `webhook_events` (raw provider callbacks, unique per provider+event id), voice campaigns/calls/agents/numbers, chat bots/conversations/knowledge chunks, inbox threads, outreach mailboxes/sequences/enrollments, prospects |
| Scheduling | booking pages, bookings, calendar connections, OAuth state rows, busy cache, meetings, participants, recordings (`booking.py`, `calendar.py`, `meetings.py`) |
| Billing | `wallets`, `wallet_transactions` (append-only, unique `(wallet_id, idempotency_key)`), `wallet_holds`, `subscriptions`, `usage_settlements`, `payments`, `invoices`, `invoice_sequences`, `payment_mandates`, `payment_refunds` |
| Platform | audit logs, notifications, API keys, webhook endpoints and deliveries, Slack connections, AI conversations/agents/runs/steps/pending actions, privacy requests, breach register, consent ledger |

## 8. Background jobs

`workers/celery_app.py` defines one Celery app (Redis broker and result backend, JSON only). Reliability settings:
`task_acks_late=True`, `task_reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`, so a crashed worker's job
is redelivered; jobs are written to be idempotent for that reason.

**Queues** (routed by task module): `default` (CRM, chat, booking, AI Team, billing, ops), `email` (platform
emails), `campaigns` (email/SMS/voice sends, automation), `imports`, `webhooks` (inbound provider events, payments,
outbound webhook retries), `prospects` (crawling, outreach). In production one worker consumes all six with
`--concurrency=4`; the split exists so they can be separated onto dedicated workers later.

**Beat schedule** (exactly one `scheduler` container): ops heartbeat (60 s) and backup upload/check (15 min);
automation tick (20 s); voice campaign dispatch (30 s); every minute: email and SMS dispatch, email A/B decisions,
usage settlement, CRM tick (assignment, SLA, rotting deals, reminders, scoring), chat tick, AI Team tick, prospects
tick, outreach tick, outbound-webhook retries, IndiaMART pull tick; every 2 min: Meet no-show/attendance sweep;
every 5 min: booking reminders, outreach mailbox polling, payment reconciliation, stalled import resume, AI call
sweep; 10 min: subscription renewals; twice an hour: UPI AutoPay; hourly: DPDP retention and deadlines; daily:
sender-domain DNS checks, purge of old import row data; every 6 h: expired auth records.

**Dispatch abstraction** (`workers/dispatch.py`): production uses `apply_async`; Docker-less development
(`CELERY_TASK_ALWAYS_EAGER=true`) runs jobs on a bounded local thread pool and a 20-second local scheduler thread
in `main.py`; tests run tasks synchronously so assertions see the result.

**Patterns used by the engines** (`services/email/engine.py`, `services/voice/engine.py`,
`services/automation/engine.py`, `services/outreach/sender.py`):

* Recipients are materialised once, unique per (campaign, contact).
* A message or call is **claimed** (`queued → sending`/`placing`) and committed before the provider call. If a
  worker dies after claiming, it is marked failed rather than resent: at-most-once is the safe default for
  marketing messages and phone calls.
* Eligibility (consent, suppression, quiet hours, calling windows) is re-checked right before each send.
* Outreach picks due enrollments with `SELECT … FOR UPDATE SKIP LOCKED` so parallel workers never take the same row.
* Automation and AI-agent triggers are found by scanning since a per-workflow cursor; enrollment/run is unique per
  (workflow or agent, contact or event), so overlapping scans never double-enroll.

**Ops alerts**: a `task_failure` signal emails platform admins (throttled), the worker writes a heartbeat the API
watches, and `/api/v1/health/deep` returns 503 when the DB, queue, worker heartbeat or newest backup is unhealthy
(meant for an external uptime monitor).

## 9. Integrations and external providers

| Provider | Used for | Where | Notes |
| --- | --- | --- | --- |
| **Exotel / Plivo / Twilio** (the customer's own account) | Outbound AI campaign calls and inbound answering on the customer's numbers | `services/voice/connections.py`, `numbers.py`, `wire.py`, `exotel_stream.py`, `status_flow.py`, `providers/voice/{exotel,plivo,twilio,codec}.py`, `api/v1/public_voice.py` | Each workspace connects up to 5 accounts (credentials encrypted, checked with the provider, numbers imported). `pick_caller` chooses one of the workspace's outbound numbers whose kind fits the call (India: 140-series promotional, 160-series or regular for service), stable per contact. Calls stream audio over `/public/voice/stream/{provider}/{call}/{token}/ws`; `wire.py` turns each provider's messages into one event shape (Twilio/Plivo μ-law, Exotel raw PCM) and `ExotelBridge` runs the same `RelaySession` for all three, with Sarvam speech. Status callbacks carry the connection's random `webhook_token` in the path; Twilio's are also HMAC-verified. Inbound: Twilio/Plivo numbers are pointed at `/public/voice/{provider}/{token}/incoming` automatically; Exotel needs a Voicebot applet with the `exotel-in` WebSocket address. Turn-taking ideas from Bolna (MIT). |
| **Vobiz** (Lead Orbit's master account) | Numbers bought in the app: one `customer_use` sub-account per workspace (a managed `VoiceConnection`, provider `vobiz`), hosted KYC (DigiLocker), inventory search, purchase and assign, release | `services/voice/shop.py`, `providers/voice/vobiz.py` | Needs `VOBIZ_AUTH_ID` and `VOBIZ_AUTH_TOKEN` (env or Admin > Keys); without them, or while calls are simulated, buying is simulated. Rent is Vobiz's fee x `VOICE_NUMBER_MARKUP` (rounded up to x99) charged every 30 days (`renew_bought_numbers`, hourly), paused when unpaid and released after `VOICE_NUMBER_GRACE_DAYS`; calls add `VOICE_NUMBER_MINUTE_INR` a minute (`rules.call_price`). Calls use the Plivo-style API and stream. |
| **Sarvam AI** | Speech only (speech-to-text and text-to-speech for every call) | `services/voice/speech.py` | Needs `SARVAM_API_KEY` (env or Admin > Keys); readiness shows a "speech" check when live calling is on without it. Supports English (India; US English uses it too), Hindi, Tamil and Telugu: Spanish and Arabic agents can't take live calls (readiness shows "Call language"). Telnyx, the old Call Control path and the platform number pool are removed. |
| **OpenRouter** | Chatbot, AI calling agents, AI Team, embeddings, Meet transcription | `services/ai_client.py`, `ai_team/llm.py`, `rag.py`, `meetings/notes.py` | Responses API with `store=False`; stable prompt blocks first so provider prompt caching works; without `OPENROUTER_API_KEY` a deterministic simulator answers and results are labelled "Simulated". |
| **Cashfree** (live), **Razorpay** (off by default), Stripe ("coming soon") | Wallet top-ups, UPI AutoPay mandates, refunds | `providers/payments.py`, `services/billing/payments.py`, `autopay.py`, `refunds.py` | Hosted checkout only. Webhooks verified by HMAC (`verify_cashfree`, `verify_razorpay`, `verify_stripe`). The wallet is credited only after the amount and currency match, once per payment, and AutoPay debits only after Cashfree's API reports SUCCESS. A 5-minute job reconciles pending payments with the provider API. |
| **SES / SMTP** | Campaign and platform email | `providers/email/` | SES events arrive through SNS with signature and certificate-host checks. Replies route back through `r+<token>@INBOUND_EMAIL_DOMAIN` with an HMAC token (`services/inbox/inbound.py`). |
| **Customer mailboxes** (SMTP/IMAP, Gmail send-only OAuth, Microsoft Graph) | Cold email outreach | `services/outreach/` | Cold email never uses the shared sending infrastructure, so one tenant can't damage everyone's reputation. Warm-up, daily caps, random spacing, bounce-rate auto-pause. |
| **Google / Microsoft / Zoom OAuth** | Calendar busy times and events, Meet/Teams/Zoom links per booking, Google Sheets feeds, Google sign-in | `services/calendar/*`, `services/integrations/sheets.py`, `services/google_login.py` | Authorization code + PKCE (S256); state is a signed JWT with a single-use nonce row and a browser-binding cookie; tokens encrypted at rest; `invalid_grant` marks the connection revoked and tells the host. |
| **Slack** | AI agent notifications and Approve/Reject buttons | `services/ai_team/slack.py` | Request signatures verified (HMAC with timestamp). |
| **Cloudflare TURN** | Relay for Meet calls that can't connect directly | `services/meetings/ice.py` | Short-lived credentials generated per join; STUN only when unset. |
| **S3-compatible storage** | Uploads (recordings, attachments), off-site backups | `integrations/storage.py`, `services/ops/backups.py` | `S3_ENDPOINT_URL` lets it target AWS S3 or another S3-compatible store; keys are always generated server-side. |
| **Lead portals** | IndiaMART push and Pull API, JustDial, Google Ads lead forms, generic webhooks | `services/lead_sources/` | Pull uses a cursor with an overlap window and dedupes on IndiaMART's `UNIQUE_QUERY_ID`. |
| **Meta (WhatsApp Cloud API)** | WhatsApp inbox, templates, broadcasts, automation step | `providers/whatsapp/client.py`, `services/whatsapp/*`, `api/v1/whatsapp.py` | Lead Orbit is a Meta Tech Provider: businesses connect their own number through Embedded Signup (redirect flow, so no Facebook JS and the CSP stays strict; same signed-state + browser-cookie pattern as Google OAuth). Each business pays Meta directly; Lead Orbit adds `WHATSAPP_FEE` per template message from the wallet (broadcasts hold and settle like other campaigns). The webhook (`/api/v1/public/meta/webhook`) checks `X-Hub-Signature-256` with the app secret, stores each body once and processes it in Celery: messages in, delivery receipts (forward-only), template approvals scoped to the sending WABA, quality and account updates. Template headers can be text or a photo, MP4 video or PDF: the file is kept in storage, sent to Meta's Resumable Upload API as the review example on submit, and uploaded once as WhatsApp media on send (the media id is reused for 25 days, so a broadcast uploads it once). Free replies only inside the 24-hour window; marketing templates need `whatsapp_consent`; STOP/START keywords. Test numbers (`connect-test`) simulate everything locally. Off unless `WHATSAPP_ENABLED`. |
| **Meta (Facebook & Instagram lead ads)** | A lead source connected to a Facebook Page | `providers/meta_leads.py`, `services/lead_sources/facebook.py` | Facebook Login (same signed state + cookie pattern), the person picks a Page, which is subscribed to `leadgen`. Meta's webhook (same signed endpoint as WhatsApp, object `page`) carries only the lead id; the lead is read with the encrypted Page token and goes through the normal lead-source intake, deduplicated on Meta's lead id. A 15-minute poll picks up missed leads. Instagram lead ads come through the linked Page. Test Pages before Meta approval (`LEAD_ADS_MODE`). |
| **Meta (Messenger & Instagram DMs)** | DMs in the unified inbox (channel "Social") | `providers/meta_social.py`, `services/social/*`, `api/v1/social.py` | Facebook Login (same signed state + cookie pattern); the person picks a Page and the Instagram professional account linked to it comes along. The Page is subscribed to message events; the same signed webhook routes `entry.messaging` by Page id (object `page`) or Instagram account id (object `instagram`): messages, echoes from Meta Business Suite, delivery and read receipts, each stored once by Meta's message id. Files people send are copied from Meta's CDN (host allowlist, no redirects, 25 MB cap). Replies are free-form for 24 hours, tagged `HUMAN_AGENT` up to 7 days, then refused; the reply row is committed before Meta is called. People become new leads when they share an email or phone no contact has yet; a match with an existing contact is only linked when a team member confirms it with "Save as contact" (anyone can type a customer's email). Erasure deletes the conversations and blanks the raw webhook payloads for that person. No Meta charge and no Lead Orbit fee. Test Pages before Meta approval (`SOCIAL_DMS_MODE`). |
| **Claude (MCP)** | Claude and other MCP clients read and update the CRM | `api/connector.py`, `services/connector/` | OAuth 2.1 with Dynamic Client Registration and PKCE; nginx sends `/mcp` and `/.well-known/oauth-*` to the backend. See section 6. |
| **Zapier / Make** | No-code automation | `integrations/zapier`, `integrations/make` | Built on the public REST API with REST hooks that reuse the outbound webhook system. |

**SMS** (Amazon SNS with India DLT and US 10DLC rules) is fully built but switched off (`SMS_ENABLED=false`) and
hidden from the product. **WhatsApp** (phase 1) is on by default and promoted on the marketing site (`/products/whatsapp`,
with its fee in `/public/pricing`); `WHATSAPP_ENABLED=false` is its kill switch. Facebook/Instagram lead ads (phase 2,
`LEAD_ADS_ENABLED`) and Messenger/Instagram DMs in the unified inbox (phase 3, `SOCIAL_DMS_ENABLED`) are built too and
default to off. A switched-off module shows as **coming soon**: the sidebar lists them in its "Coming soon" group, the Facebook lead source
can't be picked, the inbox leaves out the social channel, every write is refused (`WHATSAPP_DISABLED`,
`LEAD_ADS_COMING_SOON`, `SOCIAL_DMS_COMING_SOON`) and Meta's webhooks and the lead-ads poll do nothing. The WhatsApp inbox sends and shows photos, documents, video and audio;
1:1 and automation sends are committed before Meta is called and automation steps carry an idempotency key, so a
retry never messages someone twice.

## 10. Billing

The model (`services/billing/plans.py`, `wallet.py`, `subscriptions.py`):

* **Prepaid wallet per organization**, in INR, USD or AED by the organization's country. Every usage charge and
  the Pro fee is debited from it. Top-ups go through Cashfree; INR top-ups are charged amount + 18% GST and a tax
  invoice with a gap-free number is issued in the same transaction (`billing/gst.py`, `invoices.py`).
  `GST_REGISTERED=false` switches to plain receipts.
* **Plans**: Starter (free, modest limits) and Pro (₹4,999 / $49 / AED 179 a month, debited from the wallet; 20%
  off usage except calls; Pro-only features such as custom roles, API access, lead scoring, AI agents, Meet
  recording with AI notes, paid booking pages and Google Sheets sync; Starter gets 10 quotes a month). `plans.py`
  is the single contract: `current_plan`, `limit`, `check_limit`, `require_feature`, `usage_multiplier`.
  Failed renewals go `past_due`, are retried each run, and drop to Starter after 7 days.
* **Ledger**: `wallet_transactions` is append-only. `wallet.post()` checks the idempotency key, re-reads the
  wallet row `FOR UPDATE`, writes the entry with `balance_after`, and updates the cached balance in the same
  transaction; a savepoint catches the unique-key race so a concurrent retry returns `None` instead of charging
  twice.
* **Holds**: launching a campaign places a `wallet_hold` for its estimated cost and fails if available balance
  (balance − open holds) can't cover it.
* **Usage settlement** (`settle_usage`, every minute): reads cumulative cost from the channel records themselves
  (accepted emails, call minutes), applies the plan multiplier to the cumulative total, and debits only the
  difference from `usage_settlements.charged`. The idempotency key embeds the cumulative amount, so the job can run
  any number of times.
* **Pricing rule**: about 3× provider cost for AI (`AI_MARKUP=3.0`, with a minimum charge, metered from real
  token usage in `ai_team/metering.py`) and chatbot replies; AI call minutes are a flat price for the speech and AI
  (`VOICE_AI_PRICING`: ₹4.99 in India, $0.06 in the US; the customer's provider bills the line) and are excluded
  from plan discounts so a discounted minute is never sold below cost.
* **UPI AutoPay** (`billing/autopay.py`): a Cashfree on-demand mandate that tops up before a Pro renewal the
  wallet can't cover, or when the balance falls below a chosen level, respecting the 24-hour pre-debit notice.
* **Referrals** (`services/referrals.py`, Refer & earn page `/orgs/:id/referrals`): every organization has a
  link `/?ref=CODE`. The browser keeps the code for 30 days and sends it when the person creates their first
  organization; self-referrals, people who already own an organization and accounts older than 30 days don't
  count. A first top-up of at least ₹1,000 (converted) within 90 days qualifies it; 14 days later a daily job
  credits ₹500 to the referrer and ₹250 to the new business as `referral_credit` (non-refundable, never cash), or
  voids it if that top-up was refunded. At most 20 rewards per referrer a month. All amounts and windows are
  `REFERRAL_*` settings; `REFERRALS_ENABLED` switches it off. Hidden on white label.
  Before any credit, `referral_checks.py` compares the two businesses: their people's emails (Gmail dots and
  `+tags` ignored), PAN (inside the GSTIN) or TRN, billing email and address, how they paid (UPI ID, card brand and
  last 4, payer email and phone) and their sign-in networks. A strong match (PAN/TRN, email, UPI ID, phone) ends the
  referral as "Linked to the referring business"; a weak one (network, company domain, website, card, address)
  holds it in `review`. Super admins decide in Platform admin > Referrals (approve gives the credit at once, reject
  ends it; a strong match can still be approved); matches are stored masked. Refunding a qualifying top-up after
  the reward takes both credits back.

## 11. Security

| Concern | Implementation |
| --- | --- |
| Passwords | Argon2id (`core/security.py`), rehash on login when parameters change, timing equalised for unknown emails, forgot-password always answers 202. |
| Sessions | Short-lived JWT + rotating refresh cookie with reuse detection; server-side session check on every request (section 6). |
| Rate limiting | Fixed-window counters in Redis with in-memory fallback (`core/rate_limit.py`): per IP on auth (`RATE_LIMIT_AUTH_PER_MINUTE`), per key on the public API (`PUBLIC_API_RATE_LIMIT_PER_MINUTE`), per endpoint on public pages (forms, Meet join). |
| Secrets at rest | OAuth tokens, provider credentials, TOTP secrets and PKCE verifiers are Fernet-encrypted with a key derived from `ENCRYPTION_KEY` (`core/crypto.py`). API keys, refresh tokens and one-time tokens are stored only as SHA-256 hashes. |
| Production guards | `Settings._production_guards` refuses to start with a default or short `SECRET_KEY`, a missing `ENCRYPTION_KEY`, the dev mailbox on, or non-secure cookies. |
| Webhook signatures | Voice status callbacks by the connection's random token in the path (Twilio also HMAC-SHA1; unsigned Plivo/Exotel inbound calls are confirmed with the provider API); Cashfree/Razorpay/Stripe/Slack HMAC with constant-time compare; SES via SNS signature and certificate host; simulation hooks are HMAC-signed too. Raw events are stored first (`webhook_events`, unique per provider+event id) and processed asynchronously, which gives dedupe and replayability. |
| Outbound webhooks | Signed `X-LeadOrbit-Signature: t=…,v1=HMAC(t.body)`, retries with backoff (1 min to 6 h), auto-disable after repeated failures (`services/developers/webhooks.py`). |
| SSRF | Every server-side fetch of a user-supplied URL (webhook endpoints, chatbot website training, prospect crawling, outreach transport, AI tools) resolves the host and refuses private, loopback, link-local (cloud metadata), CGNAT, multicast and reserved addresses, again on every redirect hop and before every webhook attempt. |
| OAuth | Authorization code with PKCE S256, signed short-lived `state`, single-use nonce row, browser-binding cookie hash, login-session binding (`services/calendar/connections.py`). |
| Content-Security-Policy | Set on the server-rendered embeddable pages (forms, booking, chat iframe) with `frame-ancestors` derived from each form's allowed domains (`api/embed_*.py`). The SPA itself relies on `X-Frame-Options: DENY` and React's escaping; a strict app-wide CSP is not yet set. |
| Injection | SQL only through SQLAlchemy with bound parameters; segment rules are validated JSON compiled to parameterised queries; email personalisation never evaluates code and HTML-escapes values; CSV/Sheets exports neutralise formula injection; public form rich text uses an allowlist sanitiser. |
| Open redirects | Email click tracking only redirects to links frozen at launch. |
| Abuse | Optional Cloudflare Turnstile on lead forms; signed visitor tokens for chat; signed tokens for meeting joins, recording URLs, quote and guardian links. |
| Audit | Sensitive actions (exports, role changes, wallet adjustments, AI-executed actions, support sessions) go to the audit log. |

## 12. Compliance (India first)

* **DPDP Act 2023 / DPDP Rules 2025** (`services/dpdp/`, `services/privacy.py`, `services/consent_ledger.py`):
  * **Consent ledger**: append-only record per contact and purpose with notice version and exact wording shown,
    source, keyed IP hash and actor. On erasure the contact reference becomes a keyed pseudonym, so evidence of
    consent and withdrawal survives without identifying the person.
  * **Data-principal requests** (access, correction, erasure, grievance, nomination, withdrawal) from a public
    "Manage my data" portal, with due dates and reminders at 14 days, 3 days and overdue.
  * **Export and erasure**: ZIP export of everything held about a contact; erasure hard-deletes or irreversibly
    anonymises every copy (messages, transcripts, form submissions, raw webhooks), keeping hashed suppression so
    the person is never re-imported and messaged.
  * **Breach register** with the 72-hour Board report deadline, reminders, and drafted notices.
  * **Children's data**: an "Age check" form field marks minors; marketing on every channel is blocked until a
    guardian confirms through an HMAC-signed email link.
  * **Optional retention policy**: inactive leads are erased after notice at least 48 hours ahead.
* **TRAI** rules for calls: promotional calling only 09:00–21:00 in the person's time zone, 140-series numbers for
  promotional and 160-series for service calls, press-9 opt-out, and a 7-day post-inquiry call window filter for
  Indian contacts. DLT rules for SMS are built (SMS is off).
* **US**: TCPA calling windows (08:00–21:00 local), written consent evidence for calls, CAN-SPAM postal address and
  one-click unsubscribe (RFC 8058) on email.
* Regional defaults live in `services/regions.py` and the UI marks them as product defaults, not legal advice.

## 13. Testing strategy

* **Backend (pytest, ~770 tests, `backend/tests`)**: `conftest.py` points at a dedicated MySQL/MariaDB database
  (refuses to run unless its name contains `test`), wipes it, and builds it with the **real Alembic migrations**,
  so every run also tests the migration chain. Celery runs eagerly; the email provider writes to a temp mailbox.
* **Simulation everywhere**: `COMMUNICATION_MODE=simulation` (with per-area overrides `VOICE_MODE`,
  `PAYMENTS_MODE`, `SYSTEM_EMAIL_MODE`) swaps every provider for a local twin: emails in `var/mailbox` and
  `/dev/mailbox`, calls in a local call log where the last digits choose the outcome (0000 no answer, 2222 busy,
  3333 voicemail, 9999 answers and presses 9), simulated payments and AI. `conftest.py` force-blanks real keys
  (`OPENROUTER_API_KEY`, payment keys, SMTP password) so a developer's `.env` can never make a test call a real
  provider. HTTP adapters expose a `transport` hook so tests install `httpx.MockTransport`.
* **What is tested**: tenant isolation, RBAC and sales-rep visibility, idempotent ledger posts and settlement,
  payment webhooks (signature, amount mismatch, duplicates), refresh-token reuse, SSRF refusal, import crash
  recovery, voice flows on the customer's own provider accounts, Meet signalling via the in-memory hub, OAuth state/PKCE.
* **End-to-end (Playwright, `frontend/e2e`, 25 specs)**: drive the real SPA against the real API in simulation
  mode (auth, onboarding, audience, CRM, forms, chat, voice, billing, outreach, prospects, Meet, security).
  Currently `workers: 1`.
* **Static checks**: `ruff` on the backend; `tsc -b` and ESLint on the frontend (the production build runs
  `tsc -b`, so a type error fails the deploy build). There is no hosted CI pipeline in the repository yet; checks
  are run locally before pushing.

## 14. Deployment and migrations

* `docker-compose.prod.yml` defines: `mysql` (8.4, healthchecked), `redis` (7.4, AOF on), `migrate` (one-shot
  `wait_for_db.py && alembic upgrade head`), `backend` (uvicorn, 2 workers, `--proxy-headers`, healthchecked),
  `worker`, `scheduler` (exactly one beat), `backup` (nightly `mysqldump` + uploaded files), and `frontend`
  (multi-stage Node build → nginx, bound to `127.0.0.1:8090`). The API, worker and scheduler wait for
  `migrate` to complete successfully.
* Caddy on the host terminates TLS for `leadorbit.si` (the previous domain is kept serving) and reverse-proxies
  to nginx (`docs/SERVER_SETUP.md`, step 9). Recommended size: 2 vCPU / 4 GB minimum.
* **Deploy** = `git pull && docker compose … up -d --build`; migrations apply automatically. During the short API
  restart nginx answers `503 UPDATING` and the SPA's client retries for ~25 seconds instead of signing the user out.
* **Migrations**: 59 Alembic revisions, all compile to MySQL DDL and respect index key-size limits; they upgrade
  and downgrade on MariaDB too. Offline SQL generation is supported for review.
* **Backups**: nightly dump to a volume (7 days local), uploaded by the worker to S3 with server-side encryption,
  keeping 30 daily and 12 weekly copies; alerts on late or failed backups.
* **Observability**: structlog (JSON optional), `/api/v1/metrics` Prometheus endpoint behind a bearer token,
  optional Sentry with personal data scrubbed, `/api/v1/health` and `/health/deep`.

## 15. Notable design decisions and trade-offs

1. **Peer-to-peer Lead Orbit Meet** (`services/meetings/`, `frontend/src/modules/meet/MeetingRoom.tsx`). 1:1 calls
   (`MAX_PEOPLE = 2`) send audio and video directly between browsers; the server only relays signalling (offers,
   answers, ICE candidates, chat, mute state) over a WebSocket. Cost is close to zero: no media server, and
   Cloudflare TURN ($0.05/GB) only for calls that can't connect directly. Trade-off: no group calls and no
   server-side recording. Recording (Pro) captures each participant's own microphone in the browser, needs
   everyone's consent, and uploads ~1-minute pieces; after the call they're transcribed through OpenRouter and
   summarised into notes, action items, a follow-up email and suggested deal updates (stage, amount, close date),
   which the team applies one by one (`services/meetings/notes.py`).
2. **Redis pub/sub for signalling across workers** (`services/meetings/hub.py`). With `uvicorn --workers 2`, two
   participants can land on different processes. Presence is a Redis hash (`meet:{room}:who`) with heartbeats
   (entries older than 75 s ignored) and messages go over a per-room channel. Tests and single-process dev use an
   in-memory hub behind the same interface.
3. **Idempotency keys everywhere money moves**: ledger entries (`payment:{id}`, `usage:{channel}:{campaign}:{due}`,
   `sub:{org}:{period}`, `ai:msg:{id}`), admin adjustments, test credit. Combined with unique constraints and
   savepoints, retries, duplicate webhooks and concurrent workers can't double-charge or double-credit.
4. **Simulation mode as a first-class provider**: every external integration has a simulation twin, so the whole
   product can be demoed and tested offline at zero cost, and live mode can be switched on per area.
5. **At-most-once sending**: a send whose outcome is unknown is never retried. A missed marketing email is far
   cheaper than a duplicate email or a second phone call to the same person.
6. **Store raw, process async** for inbound webhooks: fast 2xx to the provider, dedupe by provider event id, and
   events can be inspected and retried from the admin console.
7. **One AI provider (OpenRouter)**: one key, one bill, model choice in config, and a simulator when the key is
   absent. Prompts put stable blocks first so provider prompt caching cuts cost; RAG uses MariaDB FULLTEXT plus
   in-process cosine similarity over embeddings with reciprocal rank fusion (`services/rag.py`) instead of a vector
   database, because one knowledge base is at most ~1,500 chunks.
8. **Human in the loop for AI writes** (`services/ai_team/actions.py`): write tools become confirmation cards;
   deciding is a single conditional `UPDATE … WHERE status='pending'`, so double clicks or Slack retries can't run
   an action twice, and the action runs with the decider's own permissions.
9. **Cold email isolated from shared sending**: outreach uses only the customer's own mailboxes, protecting the
   platform's sending reputation and respecting provider terms.
10. **Free data only for prospecting**: OpenStreetMap/Nominatim/Overpass, GeoNames, Overture, Wikidata and a polite
    robots.txt-respecting crawler; values are either found with provenance or shown as "Not Found", never invented.
11. **Single VPS** for now: the cheapest reliable setup at this stage. The code is already shaped for scale-out
    (stateless API with Redis-backed hub and rate limits, separate queues, `SKIP LOCKED`, idempotent jobs); the
    database and Redis are the single points of failure (see DEPLOYMENT.md for the scaling path).

### Known gaps (honest list)

* No app-wide CSP header on the SPA yet; no hosted CI pipeline.
* Single MySQL and Redis instance; backups are nightly (RPO up to a day unless binlogs are shipped).
* Analytics uses the timezone's current UTC offset for day boundaries (DST days can be off by an hour).
* Automation segment triggers rescan the segment (capped at 5,000 contacts per scan).
* National Do-Not-Call registry checks are not automated; consent records are the gate.
* Live calls on the customer's own Exotel, Plivo or Twilio account are built and tested against recorded message shapes but not yet against a real account; Exotel inbound needs the customer to add a Voicebot applet by hand. Speech runs on Sarvam AI, tested against recorded message shapes but not yet against the live API.
* Playwright runs with one worker.
