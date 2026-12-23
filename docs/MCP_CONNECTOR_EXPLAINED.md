# The Lead Orbit MCP server (Claude connector), end to end

This document explains how Lead Orbit lets people connect their CRM to Claude (and other AI apps) through the
Model Context Protocol (MCP): what MCP is, how a request travels through the system, how sign-in works, how
permissions are kept, and why it was built this way.

---

## 1. In one paragraph

Lead Orbit runs an MCP server at `https://leadorbit.si/mcp`. A customer adds that URL in Claude as a custom
connector, signs in to Lead Orbit, picks a workspace and chooses **read only** or **allow changes**. From then
on Claude can search contacts, read deals, tasks, the pipeline, form submissions and bookings, and (if allowed)
save contacts, add tags, notes and tasks, and create or move deals. Every call runs **as that person, with
their own permissions**, through the same services the web app uses. The connector can never send messages,
delete anything or spend wallet money. The protocol and OAuth are hand-written in FastAPI (no MCP SDK), about
1,200 lines in total.

---

## 2. What MCP is

MCP is an open standard that lets an AI application call **tools** on an outside server.

- **Format:** JSON-RPC 2.0 messages.
- **Transport:** "Streamable HTTP": the client POSTs each message to one URL, and the server answers with JSON
  (or a stream; we always answer with plain JSON).
- **Roles:** the *host* (Claude) runs the model; the *client* inside it talks to our *server*.
- **The three methods that matter:**

| Method | What it does |
|---|---|
| `initialize` | Client and server agree on a protocol version and say what they support. |
| `tools/list` | Server returns each tool: name, description and a JSON Schema for its arguments. |
| `tools/call` | Client sends a tool name and arguments; server runs it and returns the result. |

The model only ever sees the tool descriptions and tool results. It never sees the database, SQL, or tokens.

Example call and answer:

```json
// request
{"jsonrpc": "2.0", "id": 7, "method": "tools/call",
 "params": {"name": "search_contacts", "arguments": {"query": "priya"}}}

// response
{"jsonrpc": "2.0", "id": 7, "result": {
  "content": [{"type": "text", "text": "{\"items\": [...], \"total\": 2}"}],
  "structuredContent": {"items": [...], "total": 2},
  "isError": false}}
```

---

## 3. The pieces and where they live

| Layer | File | Job |
|---|---|---|
| Models | `backend/app/models/connector.py` | `OAuthClient`, `OAuthCode`, `ConnectorGrant` tables |
| Migration | `backend/migrations/versions/0085_claude_connector.py` | Creates those tables |
| HTTP endpoints | `backend/app/api/connector.py` | `/mcp`, `/.well-known/*`, `/api/v1/oauth/*`, settings endpoints |
| OAuth logic | `backend/app/services/connector/oauth.py` | Register, authorize, tokens, refresh, revoke, `authenticate()` |
| MCP logic | `backend/app/services/connector/mcp.py` | JSON-RPC dispatcher and the 20 tools |
| Consent page | `frontend/src/modules/connector/AuthorizePage.tsx` | "Allow Claude to access Lead Orbit?" screen |
| Settings | `frontend/src/modules/integrations/IntegrationsPage.tsx` | Connector URL, who is connected, Disconnect |
| Proxy | `frontend/nginx.conf`, `frontend/vite.config.ts` | Send `/mcp` and `/.well-known/oauth-*` to the API |
| Tests | `backend/tests/test_claude_connector.py` | Full flow, scopes, isolation, every tool |

The code follows the project's normal layering: **routes are thin → services hold the logic → models**.

### The three tables

- **`oauth_clients`**: apps that registered themselves (Claude, Claude Code...). Client id, name, allowed
  redirect URIs. Public clients: no client secret.
- **`oauth_codes`**: one-time authorization codes. Stored as a hash, with the PKCE challenge, the workspace,
  the user, the scopes, a 10-minute expiry and `used_at`.
- **`connector_grants`**: one row per live connection (person + workspace + client). Holds the **hashes** of
  the current access and refresh tokens, their expiry times, the scopes, `last_used_at` and `revoked_at`.

---

## 4. End-to-end flow: from "Add connector" to the first tool call

```
 Person          Claude                    Lead Orbit API                    Lead Orbit web app
   │  adds URL     │                              │                                   │
   │──────────────►│ POST /mcp (no token)         │                                   │
   │               │─────────────────────────────►│ 401 + WWW-Authenticate            │
   │               │◄─────────────────────────────│   resource_metadata=...           │
   │               │ GET /.well-known/oauth-protected-resource                        │
   │               │ GET /.well-known/oauth-authorization-server                      │
   │               │ POST /api/v1/oauth/register  │ → client_id                       │
   │               │ (makes PKCE verifier + challenge)                                │
   │◄──────────────│ opens browser: /oauth/authorize?client_id&redirect_uri&code_challenge&state
   │  logs in, picks workspace, read-only / allow changes ──────────────────────────►│
   │               │                              │◄── POST /api/v1/oauth/authorize ──│
   │               │◄──── redirect to claude.ai/...?code=lo_oac_...&state=... ────────│
   │               │ POST /api/v1/oauth/token (code + code_verifier)                  │
   │               │─────────────────────────────►│ → access lo_oat_ (1 h)            │
   │               │                              │   refresh lo_ort_ (30 days)       │
   │               │ POST /mcp  Authorization: Bearer lo_oat_...                      │
   │               │   initialize → tools/list → tools/call ...                       │
```

### Step 1: Discovery

Claude first calls `/mcp` with no token. We answer **401** with

```
WWW-Authenticate: Bearer resource_metadata="https://leadorbit.si/.well-known/oauth-protected-resource"
```

That document says which authorization server protects `/mcp`. The second document,
`/.well-known/oauth-authorization-server`, lists the endpoints (`authorize`, `token`, `register`, `revoke`),
that PKCE `S256` is required, and the scopes (`read`, `write`).

### Step 2: Dynamic Client Registration (RFC 7591)

Claude calls `POST /api/v1/oauth/register` with its name and redirect URIs. `register_client()` checks every
redirect URI with `valid_redirect_uri()`:

- must be `https://` on an allowed host (`CONNECTOR_REDIRECT_HOSTS`, default `claude.ai` and `claude.com`), or
  a loopback address (`localhost`, `127.0.0.1`, `[::1]`) for desktop tools like Claude Code;
- non-ASCII host names are rejected, so look-alike domains can't sneak in;
- at most 10 redirect URIs.

It returns a `client_id`. There is no client secret: these are **public clients**, which is why PKCE matters.

### Step 3: Authorize and consent (with PKCE)

Claude creates a random **code verifier** and sends its SHA-256 hash, the **code challenge**, in the browser
link to `/oauth/authorize`. That page is in our React app, behind normal login (MFA included):

1. `GET /api/v1/oauth/authorize-info` checks the client and redirect URI and lists the person's workspaces.
2. The person picks a workspace and leaves **Allow changes** off (the default) or turns it on.
3. `POST /api/v1/oauth/authorize` calls `approve()`, which:
   - requires `code_challenge_method == "S256"`;
   - resolves the person's real role in that workspace (`resolve_app_context`); support sessions can't connect;
   - grants `read`, and adds `write` **only if** the person asked for it **and** their role can edit;
   - stores a one-time code `lo_oac_...` (hashed) for 10 minutes;
   - sends the browser back to Claude's redirect URI with `code` and `state`.

### Step 4: Token exchange

Claude calls `POST /api/v1/oauth/token` with the code and the original verifier. `exchange_code()`:

1. Finds the code by its hash and checks client, expiry and `used_at`.
2. **Claims the code atomically**:
   `UPDATE oauth_codes SET used_at = now WHERE id = :id AND used_at IS NULL`. If `rowcount != 1`, another
   request won the race, so this one fails. A code can never be used twice.
3. Checks the redirect URI matches, and **verifies PKCE**: `base64url(sha256(verifier)) == challenge`,
   compared in constant time.
4. Checks the user is still active.
5. Revokes this person's older connection of the same client to the same workspace (one live grant each).
6. Creates a `connector_grants` row and issues:
   - access token `lo_oat_...`, valid **1 hour**;
   - refresh token `lo_ort_...`, valid **30 days**.
7. Writes an audit-log entry ("Connected Claude (read, write)").

Only SHA-256 hashes of the tokens are saved. The raw values exist only in the response.

### Step 5: Refresh and revoke

- **Refresh** (`grant_type=refresh_token`): issues a new access **and** a new refresh token. The old refresh
  token stops working at once (**rotation**).
- **Revoke** (RFC 7009): revoking either token ends the whole connection.
- **Automatic revocation:** a password change, a password reset or "sign out everywhere" calls
  `revoke_user_grants()`. Removing someone from a workspace also cuts them off, because every request
  re-checks membership (next step).
- **From the app:** Settings > Integrations lists connections; Disconnect revokes one.

### Step 6: Every MCP request

`POST /mcp` in `api/connector.py`:

1. **Per-IP rate limit** (600/min) as a FastAPI dependency.
2. **Size check from `Content-Length` before reading the body** (1 MB max), then again on the real body.
3. **Authenticate.** `Bearer lo_oat_...` goes to `oauth.authenticate()`; `Bearer lo_live_...` (an API key,
   Pro plan) goes to the API-key path. Bad or expired token: 401 with the discovery header, so Claude knows to
   refresh or sign in again.
4. **Parse JSON**, catching `ValueError` and `RecursionError` (deeply nested JSON) → JSON-RPC `-32700`.
5. **Batches** (older protocol versions): at most 20 messages, and each one counts against the
   per-connection rate limit.
6. `mcp.handle()` answers the message; a notification gets `202 Accepted` with no body.
7. Any unexpected error: roll back, log, return JSON-RPC `-32603 Internal error` (no stack trace leaks).

### Step 7: Building the context (`authenticate()`)

This is the heart of the security model:

```python
ctx = resolve_app_context(db, user, g.application_id)       # the person's real role, every request
allowed = union of SCOPE_PERMS[s] for s in grant.scopes      # what the connection allows
base = replace(ctx, permissions=ctx.permissions & allowed)   # INTERSECTION
return ConnectorContext(**base fields, grant_id, client_name, scopes)
```

- The connection can do **only what the person can do, and only what they allowed Claude to do**: the
  intersection of role permissions and scope permissions.
- Permissions are recomputed **on every request**, so demoting someone or removing them from the workspace
  takes effect immediately; nothing is baked into the token.
- `ConnectorContext` extends the app's normal `AppContext`, so every existing service accepts it unchanged.
  Its `require()` gives a clear "This connection is read-only, reconnect with Allow changes" message.
- `last_used_at` is updated at most once a minute, to avoid a write on every call.

### Step 8: The JSON-RPC dispatcher (`mcp.handle()`)

| Method | Answer |
|---|---|
| `initialize` | The client's protocol version if we support it (2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05), else 2025-06-18; capabilities `{tools: {listChanged: false}}`; server info; short instructions for the model |
| `ping` | `{}` |
| `tools/list` | Only the tools this connection may use (`available(ctx)`) |
| `tools/call` | `call_tool()` |
| `resources/list`, `prompts/list` | Empty lists (we only offer tools) |
| anything else | `-32601 Method not found` |
| a message without `id` | A notification: no answer |

### Step 9: Running a tool (`call_tool()`)

```python
tool = _BY_NAME.get(name)
if tool is None or (tool.write and not can_write(ctx)):  -> error result
data = tool.run(db, ctx, args)    # calls the normal Lead Orbit service
db.commit()                       # reads commit too (see section 8)
return {"content": [text JSON], "structuredContent": data, "isError": False}
```

- Bad input, permission errors (`AppError`) and Pydantic validation errors become **tool results with
  `isError: true`** and a readable message, not protocol errors. That way the model reads the message and can
  correct itself ("a Lost stage needs lost_reason_id").
- Every failure rolls the transaction back, so a half-done change is never saved.

---

## 5. The tools

Each tool is a small function that validates arguments and calls an existing service. Every tool has a JSON
Schema with types, enums, max lengths and required fields, so Claude knows exactly what to send.

**Read tools** (scope `read`, 12):

| Tool | Returns |
|---|---|
| `get_workspace` | Workspace, pipelines and stages, team members, tags, lost reasons (the ids other tools need) |
| `search_contacts` | Contacts by text, tag, status |
| `get_contact` | One contact with deals, tasks, recent notes |
| `list_deals` / `get_deal` | Deals with filters; one deal with stage history |
| `list_tasks` | Open tasks, overdue first |
| `pipeline_summary` | Count, amount and weighted amount per stage |
| `list_forms` / `list_form_submissions` | Lead forms and their answers |
| `list_bookings` | Booked meetings |
| `list_quotes` / `get_quote` | Quotes by status (draft, sent, expired, accepted, declined) and payment (paid, unpaid); one quote with items, GST and its payment requests. Buyer links are left out |

**Write tools** (scope `write`, 8): `save_contact` (create or merge by email/phone, no duplicates),
`update_contact`, `add_tags`, `add_note`, `create_task`, `complete_task`, `create_deal`, `update_deal`
(including moving stages; Won/Lost closes the deal).

**Never offered:** sending email/WhatsApp, deleting, anything that spends wallet money. This rule is written
into `CLAUDE.md` so future changes keep it.

---

## 6. Security, layer by layer

| Threat | Defence |
|---|---|
| Stolen database | Codes and tokens stored only as SHA-256 hashes |
| Intercepted authorization code | PKCE S256: useless without the verifier |
| Code replay or race | Atomic conditional UPDATE; 10-minute expiry |
| Malicious app registering a redirect to itself | Redirect host allow-list, loopback only otherwise, no non-ASCII hosts |
| Long-lived stolen token | 1-hour access tokens; refresh tokens rotate; revoked on password change/reset |
| Seeing other tenants' data | Every query scoped by the context's organization and workspace |
| A sales rep seeing others' deals | Same `visibility.scoped()` filters as the app; form submissions need "all records" |
| AI doing something harmful | Read-only by default; write tools hidden without the scope; no send/delete/spend tools; write tools marked so Claude asks the person first |
| Oversized or hostile input | 1 MB body limit checked before reading; `RecursionError` caught; strings capped; page size max 50; batches max 20 |
| Abuse / flooding | Per-IP limit on `/mcp`, per-connection limits, separate limits on token and revoke |
| Sensitive personal data | Minor/guardian fields removed from `get_contact`; `update_contact` can't change status |
| Leaking internals | Unexpected errors become a generic `-32603`; details only in server logs |

Tool annotations tell Claude how risky each tool is: `readOnlyHint` on reads, `destructiveHint` on tools that
overwrite (`update_contact`, `update_deal`), and `openWorldHint` on write tools because a change can trigger
the workspace's own automations.

---

## 7. Deployment

```
Internet → Apache (TLS, 80/443) → frontend nginx container → backend FastAPI container → MariaDB
```

The nginx location that forwards to the API is

```
location ~ ^/((api|embed)/|mcp/?$|\.well-known/oauth-) { proxy_pass http://backend; }
```

so `/mcp` and the two discovery documents reach FastAPI, and `/oauth/authorize` is served by the React app.
Migration `0085` creates the tables when the container starts. No new environment settings are required
(`CONNECTOR_REDIRECT_HOSTS` has a safe default).

---

## 8. Design decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| Hand-written protocol, no `mcp` SDK | Small surface (3 methods), full control over auth and tenancy, fits our FastAPI app, no new dependency | We follow spec changes ourselves |
| Stateless, JSON responses only (no SSE sessions) | Any API container can answer any request; easy behind proxies; no tool needs streaming | No server-pushed notifications |
| Own OAuth server instead of a third-party identity provider | Users already log in to Lead Orbit; consent needs the workspace picker and our roles | We own the security of it, hence the audit |
| OAuth on every plan, API keys only on Pro | Easy adoption for normal users; key-based integrations stay a paid feature | |
| Tools call existing services | One source of truth for rules, events, automations and permissions | Tools are only as flexible as the services |
| Commit after every tool, reads included | Some reads create data lazily (see below) | One extra commit per read |
| Scope ∩ role, re-checked per request | Least privilege; role changes apply at once | One context lookup per request |

---

## 9. A real bug found while building it

**Symptom:** the test for `update_deal` kept failing with `INVALID_STAGE`.

**First guess:** the test picked the wrong pipeline. Fixed that; it still failed.

**Real cause:** `get_workspace` (a read tool) calls `ensure_defaults`, which creates the default pipeline the
first time a workspace is used. Read tools didn't commit, so that pipeline was rolled back at the end of the
request. Claude (and the test) then used stage ids that no longer existed.

**Fix:** commit after every successful tool call. **Lesson:** a "read" that creates data lazily is a write.

---

## 10. Testing

`backend/tests/test_claude_connector.py` (16 tests) covers:

- the discovery documents and the 401 header;
- registration, including rejected redirect URIs;
- the full authorize → token → `/mcp` flow with PKCE, plus wrong verifier, reused code and expired code;
- refresh rotation (the old refresh token fails) and revocation;
- read-only connections: write tools absent from `tools/list` and refused if called;
- listing connections in Settings and disconnecting one;
- a viewer can only read, and a sales rep sees only their own records;
- other tenants' data is out of reach, and a member who leaves the workspace loses access;
- API keys work on `/mcp`, and the connector works on the Starter plan;
- every tool's happy path.

Tests run against the test database only and never call a real AI.

---

## 11. Hardening added after launch (migration 0086)

- **Refresh-token reuse detection:** each connection remembers the refresh token it last replaced. If that old token
  comes back more than 30 seconds after the swap, two parties hold copies, so the connection ends and the audit log
  says why. Within 30 seconds it is only refused (the client may be retrying a refresh whose answer it lost).
- **"Via Claude" in the audit log:** every successful write tool records `connector.change`, such as "Save a contact
  via Claude", with the record changed and the tool name, but no field values. Bulk sign-outs (password change or
  reset, two-step sign-in turned on) are audited per connection too.
- **Workspace switch:** Settings > Integrations lets an admin turn AI connectors off. Off blocks new connections and
  every `/mcp` request (API keys included) with a clear message; turning it back on restores existing connections.
- **Spec checks:** `/mcp` rejects an unsupported `MCP-Protocol-Version` header (400) and a browser `Origin` that is not
  this app, a trusted client or localhost (403). A `resource` parameter (RFC 8707) other than this server's `/mcp`
  is refused at the token endpoint and on the consent page.
- **Housekeeping:** the existing six-hourly `purge_expired_auth_records` job also deletes expired codes,
  connections ended or expired over 30 days ago, and registered clients that no connection uses and that were
  never used, or not for 90 days.
- **Quotes:** `list_quotes` and `get_quote` (read scope), limited to the deals the person can see.

## 12. What could come next

- Stop duplicates when Claude retries a create after a timeout (an idempotency key on create tools).
- ChatGPT and other clients: add their redirect hosts to `CONNECTOR_REDIRECT_HOSTS` and test.
- Optional MCP resources or prompts (for example a "pipeline review" prompt).

---

## 13. Quick answers to likely questions

- **What is MCP?** A JSON-RPC standard that lets AI apps discover and call tools on external servers.
- **Why PKCE?** Public clients have no secret; PKCE ties the code to the app that started the flow, so a
  stolen code can't be exchanged.
- **Why hash tokens?** A database leak must not hand out working tokens.
- **How do you stop the AI deleting data?** The tool doesn't exist. Safety is enforced in code (scopes,
  permissions, absent tools), not in the prompt.
- **How is multi-tenancy kept?** The token maps to one grant → one workspace → the person's role, rebuilt on
  every request and passed to the same scoped services the app uses.
- **Why stateless?** Horizontal scaling and simple proxying; each POST carries everything needed.
- **How do errors reach the model?** As tool results with `isError: true` and a plain message, so it can
  correct its arguments and retry.
- **What happens when the access token expires?** `/mcp` returns 401; Claude uses the refresh token and
  gets a new pair; the old refresh token dies.
