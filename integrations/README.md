# Lead Orbit integrations (Zapier and Make)

Both apps use the public REST API (`/api/public/v1`, Pro plan) with an API key the customer creates in
**Settings > API & webhooks** (read and write). Triggers are REST hooks: when a Zap or scenario is switched on, the
app calls `POST /hooks {target_url, event, source}`, and `DELETE /hooks/{id}` when it is switched off. The
subscriptions appear in the application's webhook list as "[hook] Zapier" / "[hook] Make" and get the same signed
payloads as any webhook. `GET /hooks/samples/{event}` returns recent real payloads for setting up a Zap.

Events: `contact.created`, `contact.updated`, `form.submitted`, `lead.received`, `booking.created`,
`booking.rescheduled`, `booking.cancelled`, `deal.created`, `deal.stage_changed`, `deal.won`, `deal.lost`,
`quote.accepted`, `payment.received`.

## Zapier (`zapier/`)

A Zapier CLI app (zapier-platform-core). Nothing here is part of the web app build.

1. `npm install -g zapier-platform-cli`, then in `integrations/zapier`: `npm install` and `zapier login`
   (the Zapier account that will own the app).
2. `zapier register "Lead Orbit"` (first time only), then `zapier validate` and `zapier push`.
3. To test against a server other than production set the environment variable for the version:
   `zapier env:set 1.0.0 LEAD_ORBIT_API_URL=https://staging.example.com/api/public/v1`.
4. In the Zapier developer platform fill in the app's logo, description, category (CRM) and support email, invite
   a few customers to the private version, and when it has live users submit it for the public directory
   (Zapier reviews it; it needs a handful of active users and a working test account for the reviewers).

Triggers: New Contact, Updated Contact, New Form Submission, New Lead from a Lead Source, New / Rescheduled /
Cancelled Booking, New Deal, Deal Stage Changed, Deal Won, Deal Lost, Quote Accepted, Payment Received.
Actions: Create or Update Contact, Add Contact to List, Create Deal, Create Task, Add Note to Contact.
Search: Find Contact (and Find or Create Contact).

## Make (`make/`)

Make custom apps are built in the Make web UI (or with the Make Apps Editor for VS Code); the files here are the
JSON blocks to paste in:

1. make.com > **Custom Apps** > Create a new app "Lead Orbit".
2. **Base**: `base.json`. **Connections** > new connection "Lead Orbit API key": `connection.json`.
3. **Webhooks** > new **dedicated** webhook "Lead Orbit event" using that connection: `webhook.json`
   (attach / detach are the REST hooks above).
4. **Remote procedures**: `listLists` and `listPipelines` from `rpcs.json`.
5. **Modules**:
   - Watch events: type *Instant trigger*, webhook "Lead Orbit event": `modules/watch_events.json`.
   - Create or update a contact, Create a deal, Add a contact to a list: type *Action*: `modules/*.json`.
   - Search contacts: type *Search*: `modules/find_contact.json`.
6. Test with your own API key, then share the app with customers by its invite link, or request review for the
   public Make app directory.
