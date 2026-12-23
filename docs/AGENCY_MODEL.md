# Lead Orbit for agencies: design and build plan

Status: approved 2026-12-19. Phase 1 built 2026-12-19 (migration 0080, `AGENCY_ENABLED` turns buying on;
tests in `backend/tests/test_agency.py`, including a sweep of every GET route as a client login). Phase 2 built
2026-12-19 (migration 0081 also holds the Phase 3 and 4 tables): client templates (`services/agency/templates.py`,
`tests/test_agency_templates.py`) and client reports (`services/agency/reports.py`, hourly beat
`send-client-reports`, public page `/r/:token`, `tests/test_agency_reports.py`), with the Clients page UI.
Phase 3 built 2026-12-19: the brand profile with logo, dark logo and favicon uploads (`services/agency/brand.py`),
custom domains verified over DNS with Caddy's on-demand TLS `ask` URL and an hourly beat recheck
(`services/agency/domains.py`, docs/SERVER_SETUP.md), the brand served by host (`/public/brand`) and the app branded
there (`frontend/src/lib/brand.ts`), an agency's address open only to its own members and invitees
(`core/host_org.py`), links in emails and pages built on the agency's address (`brand.frontend_base`/`backend_base`),
system emails in the agency's name, colour and support address (`mail_templates.branded`), no "Powered by" for
agencies, and Google sign-in from the agency's address through a signed hop on Lead Orbit's (`google_login.go`).
Connecting a mailbox (Gmail, Outlook), a calendar (Google, Outlook, Zoom) or Google Sheets from the agency's address:
Lead Orbit's OAuth callback forwards the browser to `/oauth/finish` on the agency's address, which checks the
browser cookie there and lands the person back on it (`services/agency/oauth_hop.py`).
On a server where Apache owns ports 80/443, `infrastructure/scripts/agency-domain.sh sync` (cron, every 5 minutes)
sets up verified addresses with certbot and reports back (`python -m app.cli agency-domains served`, migration 0082);
the agency sees "Verified, going live" until then (`AGENCY_DOMAIN_SERVING`, default `sync`; `on_demand` for Caddy).
Page: Brand & domain (`/orgs/:orgId/white-label`). Tests: `tests/test_agency_white_label.py`.
Phase 4 built 2026-12-19: hand a client over and join an agency (`services/agency/transfers.py`: every table with
`organization_id` and `application_id` moves unless listed in STAY or DROP; `tests/test_agency_transfers.py` fails if
one is left behind; accept page `/transfer/:token`), "Bill client" with markup and retainer into a UPI quote in the
agency's own workspace (`services/agency/rebilling.py`), the "I run an agency" sign-up path to the Agency plan
picker, `/agencies` and the Agency card on `/pricing` (shown when `AGENCY_ENABLED`), and the super admin Agencies
view with domain suspension (`services/agency/admin_view.py`). After a hand-over the client lands on Billing to choose a
plan (the new organization is on Starter until then). Decisions taken (section 11): ₹9,999 with 10 clients and ₹699
per extra client; white label included; one agency wallet with budgets per client, clients never pay Lead Orbit;
only the agency starts a hand-over (a client can ask for one); sell to a first agency after Phase 1.

## 1. What an agency gets

A marketing agency (Meta/Google ads, lead generation, clinic or real-estate marketing, web studios) runs its
clients' lead handling in Lead Orbit from one account:

- **One login, every client.** A Clients dashboard shows each client's leads, replies, bookings, calls, spend and
  problems on one screen. Clicking a client opens that client's workspace.
- **New client in two minutes.** "Add client" creates the workspace from a saved template (pipeline, fields,
  forms, workflows, chatbot, booking page, email sequence, AI calling agent), then lists what still needs
  connecting (calendar, sender domain, ad account).
- **Client logins.** The business owner gets their own login and sees only their own business: leads, inbox,
  bookings, deals and reports. No settings, billing or other clients.
- **Spend control per client.** One agency wallet pays for everything, with a monthly budget per client and a
  statement of what each client used, so the agency can bill it on.
- **Reports clients read.** A monthly (or weekly) report per client by email and as a share link: leads by
  source, response time, bookings, calls, deals won.
- **Their own brand (white label).** The agency's name, logo and colours, on its own address
  (`crm.agencyname.com`), in emails, forms, chat, booking pages and meetings. Clients never see "Lead Orbit".
- **Clients can leave cleanly.** A client can be handed over to their own Lead Orbit account with all their
  data, and an existing Lead Orbit customer can join an agency.

What Lead Orbit gets: one agency brings 10–50 businesses, and the agency does the selling, onboarding and
first-line support.

## 2. How it fits the current structure

The existing tenancy already matches the agency shape, so this is an extension, not a rebuild.

| Today | For an agency |
| --- | --- |
| Organization (owner, members, wallet, plan) | The agency |
| Application (its own contacts, forms, campaigns, agents) | One client, plus the agency's own "house" workspace |
| Org-wide roles (owner, admin) | Agency owner and admins: see every client |
| Application-scoped roles via `ApplicationMember` | Account managers (only their clients) and client logins |
| `wallet_transactions.application_id`, `wallet_holds.application_id` | Spend per client |
| Setup packs (`services/onboarding`) | Built-in client templates |
| `remove_branding` feature | Part of white label |
| Host split (`lib/hosts.ts`, `core/cookie_domain.py`) | Base for custom agency domains |
| Quotes with UPI straight to the business | How the agency bills its clients (Lead Orbit never holds the money) |

**Why not "agency = parent of separate client organizations"** (GoHighLevel style sub-accounts): every request
would need a second access path across organizations, every org-level screen would need an agency view, and
billing would become a hierarchy. Clients-as-applications gets the same result for agencies with a fraction of
the risk. What sub-accounts do better (a client leaving with their data) is covered by the transfer in Phase 4.

## 3. Plan and pricing

A new plan, **Agency** (`plan="agency"` in `subscriptions`), charged monthly from the wallet like Pro and Custom.

- All Pro features, plus the agency features below. Usage at Pro rates (20% off; calls excluded), unchanged
  from today's ~3x cost rule.
- Priced by client workspaces. Org-wide limits scale with the number of clients bought, so the existing
  org-wide usage counters in `plans.py` keep working (no per-application counting).
- Client logins don't count toward the member limit (up to 5 per client), so agencies give every client a login.

**DECIDE: prices.** Recommendation:

| | Price / month | Includes |
| --- | --- | --- |
| Agency | ₹9,999 | 10 client workspaces + the agency's own workspace, client templates, dashboard, reports, budgets |
| Extra client | ₹699 each | Same per-client allowance |
| White label | included | Brand, custom domain, branded emails. (Alternative: a ₹2,999 add-on; see DECIDE below) |

Per-client allowance (added to the org limits for each client bought): 3 chatbots, 3 AI calling agents,
3 pipelines, 5 chat seats, 500 AI Assistant messages and 1,000 AI agent runs a day. Contacts, forms,
workflows and booking pages stay unlimited as on Pro.

Small agencies with fewer than 10 clients can stay on Pro (10 applications); Agency is for those who want the
agency tools. Pro → Agency follows the Custom plan rules: upgrade now with the prorated difference, downgrade
at period end, refused while the org has more client workspaces than the target allows.

**DECIDE: white label included or an add-on.** Including it is the simplest offer and what agencies compare
against (GoHighLevel includes it). An add-on keeps the base price lower. Recommendation: included.

## 4. Who pays for usage

- One agency wallet pays for everything (as today). **Clients never pay Lead Orbit** in this design.
- **Monthly budget per client** (optional): alert at 80%, and either warn-only or hard stop at 100%. A hard stop
  blocks new campaign holds and usage debits for that client only, with a clear error naming the budget.
  Enforced in `billing/wallet.py` (`place_hold`, `post` for `usage`), the one place every charge goes through.
- **Statement per client per month**: usage by channel at the agency's cost, from `wallet_transactions`
  grouped by `application_id`.
- **Rebilling**: the agency sets a markup % and a fixed retainer per client. "Bill client" turns the statement
  into a quote in the agency's own workspace with its UPI ID, sent to the client. Money goes straight to the
  agency. Lead Orbit collecting money for agencies would need a payment aggregator licence (RBI), so this design
  never does that.

## 5. Roles and access

- **Agency owner / admin**: existing org-wide roles. See all clients, the dashboard, billing, templates, brand.
- **Account manager**: existing Application Manager or Campaign Manager, scoped to the clients they're added to.
  The dashboard shows only those clients.
- **Client** (new built-in, application-scoped role, rank between Analyst and Sales rep): contacts and leads,
  inbox (reply), bookings, deals (view, move stages), tasks, quotes (view), reports. No settings, campaigns,
  imports, exports, members, billing or integrations. Agencies on white label can adjust it with custom roles.
- **Isolation audit (must pass before launch)**: a client login must never learn another client exists. Check
  every org-level endpoint an application-scoped user can call: organization overview, application list and
  switcher, member list, notifications, global search, the AI Assistant (cross-application tools), audit log,
  wallet and billing endpoints, Slack/AI Team, support tickets. Each gets a test: a Client user in application A
  sees nothing from application B and no other client's name. Run the `security-auditor` agent on the result.

New permissions: `agency.read` (dashboard), `agency.manage` (templates, brand, domain, budgets),
`clients.create`, `clients.transfer`. Owner and admin get all; Application Manager gets `agency.read`.

## 6. Features in detail

### 6.1 Client workspaces and the dashboard (Phase 1)
- `applications.kind` = `own` | `client` (default `own`), plus `client_company`, `client_contact_email`,
  `client_status` (`active` | `paused` | `archived`) and `budget_monthly`, `budget_mode` (`warn` | `stop`),
  `markup_pct`, `retainer_amount`.
- **Clients page** (`/orgs/:orgId/clients`): one row per client with leads (7/30 days), median first-response
  time, open conversations, bookings, calls, spend this month vs budget, and health flags (sender domain not
  verified, calendar disconnected, campaign failed, lead source erroring, budget reached, no leads in 7 days).
  Sort, filter, search. Figures come from existing tables, cached for 5 minutes per organization.
- **Add client**: name, client contact email, template (or blank or a setup pack), budget, optional "invite the
  client now". Creates the application, applies the template, sends the invite.
- **Pause client**: stops campaigns, sequences and AI calls; forms and chat still collect leads. **Archive**:
  read-only, no longer counted as a client workspace for billing, can be restored or exported, deleted after 90
  days unless restored.

### 6.2 Client templates (Phase 2)
- **Save as template** from any workspace; **apply** when adding a client or into an existing one.
- Copied: pipeline and stages, contact fields, tags, lead forms (design and logic), email templates, email
  sequences and campaign drafts, workflows, chatbot (instructions, appearance, text knowledge; website knowledge
  is crawled again), booking pages (without calendar links), AI calling agents (prompt, voice, settings; no
  phone numbers), quote settings (without UPI ID), saved views, lead source settings (without credentials).
- Never copied: contacts, companies, deals, conversations, messages, files of contacts, secrets and tokens,
  connected accounts (Gmail/Outlook, calendars, WhatsApp, Meta, Slack, Sheets), sending domains, phone numbers.
- **Reference remapping** is the hard part: workflows point at forms, stages, tags, templates, agents and
  sequences by id. The template stores everything with local keys; apply creates items in dependency order and
  rewrites ids in one transaction, then runs the same deep validation that workflow Activate runs. Workflows are
  applied inactive.
- After applying: a checklist of what needs connecting, with links.
- Stored as versioned JSON (`schema_version`), max 2 MB. The built-in setup packs become read-only templates.
- Not in this version: pushing template changes to clients that already used it.

### 6.3 Client reports (Phase 2)
- Per client: weekly or monthly schedule, recipients (client logins and extra emails), sections (leads by
  source and form, first-response time, conversations, bookings and show-ups, AI calls and outcomes, email
  results, deals won and value, optional ad spend entered by the agency for cost per lead).
- Delivered as an email with headline numbers and a link to a read-only report page (signed token, expires in
  90 days, can be revoked). Branded with the agency's brand on white label.
- Reuses the analytics queries behind the existing Reports and Analytics pages.

### 6.4 White label (Phase 3)
- **Brand profile** (`agency_brands`): name, logo (light and dark), favicon, primary colour, support email,
  support URL. Uploads are checked by content and capped like blog images.
- **Custom domain** (`agency_domains`): the agency adds `crm.agencyname.com`, sets a CNAME to
  `domains.leadorbit.si` (an A record on the server), and Lead Orbit verifies it. Caddy issues certificates
  with on-demand TLS and an `ask` URL (`/api/v1/public/domains/allowed?domain=`) that answers yes only for
  verified domains, so nobody can make the server request certificates for random names.
- On a custom domain the frontend loads the brand by host (`/api/v1/public/brand`), shows the agency's login
  page, hides "Lead Orbit" everywhere (app title, favicon, help links, the website assistant, Meet's name, the
  billing menu for client logins) and turns off self sign-up. Cookies stay host-only there (the
  `SharedCookieDomain` middleware already does this for unknown hosts).
- **Links point at the agency's domain**: a single helper (`app_url(org)`, `public_url(org)`) replaces the
  ~40 direct uses of `FRONTEND_URL` / `BACKEND_PUBLIC_URL` in links that clients or their customers see: forms,
  booking pages, meeting links, unsubscribe, privacy requests, invites, password resets, notifications.
- **Emails**: system emails to the agency's users and clients (invites, password reset, notifications,
  reports, booking confirmations) use the agency's name, logo and colours, From "Agency Name" with the agency's
  verified sending domain if it has one, Reply-To the support email.
- **"Powered by Lead Orbit"** removed from forms, chat, booking pages, Meet and reports.
- **Sign in with Google and OAuth connections on a custom domain**: Google, Microsoft and Meta only know the
  leadorbit.si callback. The flow starts on the custom domain, hands over to leadorbit.si with a signed one-use
  token (60 seconds) that sets the state cookie there, and the callback sends the browser back to the custom
  domain stored in the signed state. No change in the Google, Microsoft or Meta consoles.
  Built for Google and Microsoft calendars, Gmail/Outlook mailboxes and, since December 2026, the three Meta
  flows (WhatsApp embedded signup, Facebook/Instagram DMs, Facebook lead ads): each callback forwards to a
  `/finish` route on the agency host (`services/agency/oauth_hop.py`), which completes the connection with the
  browser cookie from that host.
- **Product name in the app**: client-visible text uses `productName()` (`lib/brand.ts`), so it reads as the
  agency's brand on its address. "Lead Orbit" stays only where it is literally true: OAuth consent text, the
  names of the Zapier, Slack and Claude apps, billing and tax text, and "Powered by". On white label, client
  logins see the agency's support email or URL on the Support page instead of Lead Orbit's, and the
  testimonial card is hidden. Slack messages link to the agency's address.

### 6.5 Client lifecycle (Phase 4)
- **Hand a client over**: the agency enters the client's email. The client accepts, chooses a plan (Starter,
  Custom or Pro, checked against what the workspace uses) and gets a new organization. The application and
  every row that belongs to it move in one transaction (all tables with `application_id`, found from the model
  metadata so a new module can't be forgotten; a test fails if a table is missed). Wallet history stays with the
  agency. Connected accounts move with the workspace; agency members lose access.
- **Join an agency**: the owner of an existing organization invites an agency to manage one application. The
  reverse move, with consent from both owners.
- Audit log entries on both sides for every step.
- **Pause, archive, restore** (`services/agency/lifecycle.py`, `POST .../agency/clients/{id}/lifecycle/{action}`,
  owners and admins): *Pause* stops the client's running email, WhatsApp and voice campaigns, outreach
  sequences and workflows (remembered in `paused_items`), holds scheduled sends, and removes launch permissions
  (error `CLIENT_PAUSED`); contacts, forms and the inbox keep working. *Resume* restarts only what the pause
  stopped and is still paused, and lists anything it could not restart. *Archive* also makes the workspace
  read-only (only `*.read` and export remain, `CLIENT_ARCHIVED`), closes public forms, booking pages and chat,
  stops reports, and frees the plan's client slot; a daily job deletes clients archived 90 days ago and reminds
  owners and admins 7 days before. *Restore* needs a free slot. Hand-overs are refused while a client is on hold,
  and a hand-over clears the hold. Clients see a banner explaining the hold.

### 6.6 Agency signup and the website (Phase 4)
- Sign-up asks "Are you an agency?" and starts the Agency setup (brand, first client from a template).
- `/agencies` page on the website and an Agency card on the pricing page.
- Super admin: an Agencies view (clients, spend, domains and their status, suspend a domain).

## 7. Data model (migrations 0080 onward)

- `applications`: `kind`, `client_company`, `client_contact_email`, `client_status`, `budget_monthly`,
  `budget_mode`, `markup_pct`, `retainer_amount`, `paused_at`, `paused_items` (JSON), `archived_at` (0087) (all nullable or with server defaults).
- `subscriptions`: `client_slots` (int, nullable) for the Agency plan.
- `app_templates`: `id`, `organization_id`, `name`, `description`, `source_application_id`, `payload` (JSON),
  `schema_version`, `built_in`, `created_by_id`, timestamps.
- `client_reports`: `id`, `organization_id`, `application_id`, `frequency`, `recipients` (JSON), `sections`
  (JSON), `share_token_hash`, `share_expires_at`, `last_sent_at`, `next_run_at`.
- `agency_brands`: `organization_id` (unique), `name`, `logo_url`, `logo_dark_url`, `favicon_url`,
  `primary_color`, `support_email`, `support_url`.
- `agency_domains`: `id`, `organization_id`, `domain` (unique), `status`, `verify_token`, `verified_at`,
  `last_checked_at`, `error`.
- `client_transfers`: `id`, `application_id`, `from_organization_id`, `to_organization_id`, `email`,
  `direction`, `status`, `token_hash`, `expires_at`, `requested_by_id`, `accepted_by_id`, timestamps.
- Roles: seed `client`; permissions `agency.read`, `agency.manage`, `clients.create`, `clients.transfer`.

## 8. Build order

| Phase | What | Rough size |
| --- | --- | --- |
| 1. Agency core | Agency plan and billing, client workspaces, Clients dashboard, Client role and invite, budgets and statements, isolation audit and tests | 2 weeks |
| 2. Templates and reports | Save and apply templates with remapping, setup packs as templates, scheduled client reports with share links | 2 weeks |
| 3. White label | Brand profile, custom domains with on-demand TLS, branded app and emails, link helper, OAuth handover | 3 weeks |
| 4. Lifecycle and launch | Hand over and join, rebilling to UPI quotes, agency sign-up path, `/agencies` page, super admin view | 1.5 weeks |

Each phase ships on its own and is useful alone. Phase 1 is enough to sign the first agency.

## 9. Done means

- Phase 1: an agency can buy the plan, add 12 clients (10 included + 2 extra, charged correctly with proration),
  invite a client who sees only their workspace (tested against every org-level endpoint), and a client on a
  hard-stop budget can't start a campaign once the budget is spent while other clients can.
- Phase 2: a template saved from a workspace with 3 workflows applies to a new client with every reference
  pointing at the new items, all workflows passing validation, and nothing secret copied (tests compare ids
  and scan the payload for token fields).
- Phase 3: on `crm.testagency.test` the login, app, emails, forms, booking pages and meeting links show only the
  agency's brand; certificates are refused for unverified domains; Google sign-in and a Gmail connection work
  from the custom domain.
- Phase 4: a handed-over client keeps every contact, deal, conversation and setting, the agency loses access,
  and a test fails if any application-scoped table is left behind.

## 10. Risks

- **Data leaks between clients** are the biggest risk: one agency's clients may be competitors. Mitigated by the
  isolation audit, a test per org-level endpoint, and the security-auditor review in every phase.
- **One agency, many clients**: a platform problem hits many businesses at once. Agency features ship behind
  `AGENCY_ENABLED`, and the first agencies are onboarded by hand.
- **Custom domains**: certificate abuse (handled by the ask URL), domains that stop pointing at us (checked
  daily; the brand falls back gracefully), email from agency domains (only verified sending domains).
- **Data protection (DPDP)**: the client is the data fiduciary, the agency a processor and Lead Orbit a
  sub-processor. The agency terms need a data processing clause; hand-over gives clients their data.
- **Support load**: clients contact their agency; Lead Orbit supports the agency only. Support links on white
  label point at the agency.

## 11. Open decisions

1. **Prices**: Agency ₹9,999 with 10 clients and ₹699 per extra client? (Section 3.)
2. **White label**: included in Agency, or a paid add-on?
3. **Budgets**: is "one agency wallet with budgets per client" right for v1, with clients never paying Lead
   Orbit directly?
4. **Leaving**: can a client start a hand-over themselves, or only the agency?
5. **Launch**: build all four phases before selling, or sell after Phase 1 to a first agency?
