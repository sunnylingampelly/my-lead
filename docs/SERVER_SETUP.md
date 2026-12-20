# Server setup: step by step

This guide takes Lead Orbit from this repository to a live website with HTTPS on one Linux server.
Follow the steps in order. Every command is meant to be copied and pasted.

What you end up with:

```
Internet ──► Caddy (HTTPS, ports 80/443, automatic certificates)
                └─► frontend container (nginx: the React app, forwards /api and /embed)
                       └─► backend container (FastAPI)  ──► MySQL, Redis
                           worker container (Celery: emails, imports, campaigns)
                           scheduler container (Celery Beat: timed jobs, exactly one)
```

> **Before going live:** the Docker files have not yet been run end to end on a real server. Do this
> setup on a test server (or the real one, before you announce it), go through step 11, and only then
> point customers at it.

---

## Step 0. What you need before you start

| Item | Notes |
| --- | --- |
| A server | Ubuntu 24.04 LTS, **2 vCPU, 4 GB RAM, 50 GB SSD** minimum (8 GB RAM is more comfortable). For Indian customers pick a Mumbai region (AWS Lightsail, DigitalOcean BLR, Hetzner, etc.). |
| A domain | e.g. `app.yourdomain.com`. This guide writes `app.yourdomain.com`: replace it everywhere with yours. |
| Access to the GitHub repository | The server needs to download the code (step 6). |
| Your keys | Gmail App Password (have it), OpenRouter API key (have it), Telnyx keys (have them), Razorpay/Stripe keys when you take payments. |

---

## Step 1. Point the domain at the server

In your domain provider's DNS settings, add:

| Type | Name | Value |
| --- | --- | --- |
| `A` | `app` (or `@` for the bare domain) | your server's public IPv4 address |

Check it from your own computer (it can take a few minutes):

```bash
nslookup app.yourdomain.com
```

It must show your server's IP before step 9 (HTTPS) will work.

---

## Step 2. First login and basic security

Log in as root (your provider shows the IP and password or SSH key):

```bash
ssh root@YOUR_SERVER_IP
```

Update the system, set the clock and create a normal user called `deploy`:

```bash
apt update && apt -y upgrade
timedatectl set-timezone UTC
adduser deploy                 # choose a strong password
usermod -aG sudo deploy
# Copy your SSH key to the new user so you can log in as deploy:
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
```

Turn on the firewall (only SSH, HTTP and HTTPS are open):

```bash
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
ufw status
```

Add 2 GB of swap (stops the server crashing if memory runs out during a build):

```bash
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

From now on log in as `deploy`:

```bash
exit
ssh deploy@YOUR_SERVER_IP
```

---

## Step 3. Install Docker

```bash
sudo apt -y install ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker deploy
```

Log out and back in (so the `docker` group applies), then check:

```bash
exit
ssh deploy@YOUR_SERVER_IP
docker --version && docker compose version
```

---

## Step 4. Install Caddy (HTTPS)

Caddy gets and renews free HTTPS certificates (Let's Encrypt) by itself.

```bash
sudo apt -y install debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt -y install caddy
```

(It is configured in step 9.)

---

## Step 5. Folders

```bash
sudo mkdir -p /srv/leadorbit /srv/backups
sudo chown deploy:deploy /srv/leadorbit /srv/backups
```

---

## Step 6. Download the code

The repository is private, so give the server its own read-only key:

```bash
ssh-keygen -t ed25519 -C "leadorbit-server" -f ~/.ssh/github_deploy -N ""
cat ~/.ssh/github_deploy.pub
```

Copy the printed line. On GitHub: **repository → Settings → Deploy keys → Add deploy key**, paste it,
leave "Allow write access" **off**, save. Then:

```bash
cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/github_deploy
EOF
git clone git@github.com:sunnylingampelly/my-lead.git /srv/leadorbit/app
cd /srv/leadorbit/app
git checkout main        # or feature/platform-v2 until it is merged
```

---

## Step 7. The settings file (`.env.production`)

Create random secrets first (run it **three** times and keep the three outputs):

```bash
openssl rand -base64 48 | tr -d '\n/+=' ; echo
```

Create the file:

```bash
cd /srv/leadorbit/app
nano .env.production
```

Paste this, then replace every `CHANGE_ME` and `app.yourdomain.com`:

```ini
# ---------- core ----------
ENVIRONMENT=production
SECRET_KEY=CHANGE_ME_random_1
# Encrypts saved provider tokens. NEVER change it after the first start (saved data becomes unreadable).
ENCRYPTION_KEY=CHANGE_ME_random_2
FRONTEND_URL=https://app.yourdomain.com
BACKEND_PUBLIC_URL=https://app.yourdomain.com
CORS_ORIGINS=https://app.yourdomain.com
COOKIE_SECURE=true
LOG_JSON=true
RATE_LIMIT_ENABLED=true
STORAGE_BACKEND=local

# ---------- database (used by docker-compose.prod.yml) ----------
MYSQL_DATABASE=signalcraft
MYSQL_USER=signalcraft
MYSQL_PASSWORD=CHANGE_ME_random_3
MYSQL_ROOT_PASSWORD=CHANGE_ME_another_long_password

# ---------- safety switch ----------
# simulation = no real campaign emails, calls or charges. Switch to live only after step 11.
COMMUNICATION_MODE=simulation

# ---------- platform emails (sign-up codes, password resets, invitations) via Gmail ----------
SYSTEM_EMAIL_PROVIDER=smtp
SYSTEM_EMAIL_MODE=live
SYSTEM_EMAIL_FROM_NAME=Lead Orbit
SYSTEM_EMAIL_FROM_ADDRESS=admin.leadorbit@gmail.com
SUPPORT_EMAIL=admin.leadorbit@gmail.com
# Help and support tickets (Help > Contact support) are emailed here; the default is support@leadorbit.si.
SUPPORT_TICKETS_EMAIL=support@leadorbit.si
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=admin.leadorbit@gmail.com
SMTP_PASSWORD=CHANGE_ME_gmail_app_password_without_spaces

# ---------- AI (chatbot, AI calling agents, AI Team, knowledge search) ----------
OPENROUTER_API_KEY=CHANGE_ME

# ---------- voice (Telnyx) ----------
TELNYX_API_KEY=CHANGE_ME
TELNYX_CONNECTION_ID=CHANGE_ME
TELNYX_PUBLIC_KEY=CHANGE_ME
VOICE_LIVE_COUNTRIES=["US"]

# ---------- payments (add when you take money; leave empty until then) ----------
# PAYMENTS_MODE=live takes real top-ups even while COMMUNICATION_MODE=simulation.
PAYMENTS_MODE=
# Who customers can pay with: Cashfree only for now (add "razorpay" to offer both).
PAYMENT_PROVIDERS=["cashfree"]
RAZORPAY_KEY_ID=
RAZORPAY_KEY_SECRET=
RAZORPAY_WEBHOOK_SECRET=
CASHFREE_CLIENT_ID=
CASHFREE_CLIENT_SECRET=
CASHFREE_ENV=production
# orders = standard checkout (default); links = payment links (Cashfree enables them per account on request)
CASHFREE_CHECKOUT=orders
# Stripe is "coming soon" in the app: leave these empty.
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=

# ---------- your company on tax invoices (India GST) ----------
# No GST registration yet? Set GST_REGISTERED=false: top-ups are charged exactly the amount, customers get a
# payment receipt instead of a tax invoice, and SELLER_GSTIN / SELLER_STATE_CODE can stay empty.
GST_REGISTERED=true
SELLER_LEGAL_NAME=
SELLER_GSTIN=
SELLER_ADDRESS=
SELLER_STATE_CODE=
SELLER_PAN=
GST_RATE=18
```

Save (`Ctrl+O`, `Enter`, `Ctrl+X`) and lock the file so only you can read it:

```bash
chmod 600 .env.production
```

Every other setting has a safe default. The full list with explanations is in `.env.example`.

---

## Step 8. Build and start

```bash
cd /srv/leadorbit/app
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

The first build takes 5 to 10 minutes. Then check that everything is running:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production ps
```

You should see `mysql`, `redis`, `backend`, `worker`, `scheduler` and `frontend` as **running**
(`healthy` where shown), and `migrate` as **exited (0)**: it set up the database and stopped, which is
correct.

Check the app answers on the server itself:

```bash
curl -s http://127.0.0.1:8090/api/v1/health
```

It should print JSON starting with `{"status":"ok"`. If not, see step 15.

---

## Step 9. HTTPS with Caddy

```bash
sudo nano /etc/caddy/Caddyfile
```

Replace everything in it with (your domain on the first line):

```caddy
app.yourdomain.com {
    encode gzip zstd
    reverse_proxy 127.0.0.1:8090 {
        header_up X-Forwarded-Proto https
        flush_interval -1
    }
}
```

Apply it:

```bash
sudo systemctl reload caddy
sudo systemctl status caddy --no-pager
```

Open **https://app.yourdomain.com** in your browser. You should see the Lead Orbit website with a
padlock. (If the certificate fails, step 1's DNS is not pointing at the server yet, or ports 80/443
are closed.)

### Website and app on separate addresses (optional, like brevo.com and app.brevo.com)

leadorbit.si runs this way: the website is `https://leadorbit.si` (it stays the website even when you are
signed in, with an **Open workspace** button) and the workspace is `https://app.leadorbit.si`. A workspace
link opened on the website moves to the app address, and a website page opened on the app address moves back.
Sign-in is shared through a cookie on the parent domain, so nobody is signed out by the move.

1. DNS: an **A** record for `app` pointing at the server's IP (like step 1).
2. Caddy: add a second block next to the website's, then `sudo systemctl reload caddy`:
   ```caddy
   app.leadorbit.si {
       encode gzip zstd
       reverse_proxy 127.0.0.1:8090 {
           header_up X-Forwarded-Proto https
           flush_interval -1
       }
   }
   ```
3. `.env.production`:
   ```
   FRONTEND_URL=https://app.leadorbit.si       # links in emails open the workspace
   WEBSITE_URL=https://leadorbit.si            # "Powered by Lead Orbit" links on forms, bookings and chat
   BACKEND_PUBLIC_URL=https://leadorbit.si     # unchanged: OAuth redirect URIs stay as registered
   COOKIE_DOMAIN=leadorbit.si                  # sign-in shared by both addresses
   VITE_APP_HOST=app.leadorbit.si              # built into the web app (needs a rebuild)
   CORS_ORIGINS=https://leadorbit.si,https://app.leadorbit.si
   ```
4. Rebuild and restart (step 14's update commands: `build`, `run --rm migrate`, `up -d`).

Leave `VITE_APP_HOST` and `COOKIE_DOMAIN` empty to keep one address for both (as before). Any other domain
that still points at the server (an older one) keeps serving everything on its own address.

**Keep every subdomain of `COOKIE_DOMAIN` under your control.** With `COOKIE_DOMAIN=leadorbit.si` the browser
sends the sign-in cookie to any `*.leadorbit.si` address that asks for `/api/v1/auth`. Never point a subdomain of it
at a third-party service (help desk, status page, email tracking CNAME, a customer's site), and delete DNS records
for services you stop using, so nobody can take one over. Agency white-label domains (docs/AGENCY_MODEL.md) are
the agencies' own domains, never subdomains of leadorbit.si.

### Agencies' own addresses (white label, optional)

Agencies on the Agency plan can serve the app at their own address, like `crm.agency.com`
(docs/AGENCY_MODEL.md 6.4). They add the domain under **Brand & domain**, then create a CNAME to
`domains.leadorbit.si` and a TXT record proving they own it. Lead Orbit checks the records hourly, and Caddy gets the
certificate the first time someone opens the address, but only after asking Lead Orbit whether the domain is
verified. Without that check anyone could point names at the server and make it request certificates for them.

1. DNS: an **A** record for `domains` (that is, `domains.leadorbit.si`) pointing at the server's IP.
2. Caddy: add the `on_demand_tls` option at the very top of the Caddyfile and a catch-all HTTPS block at the end,
   then `sudo systemctl reload caddy`:
   ```caddy
   {
       on_demand_tls {
           ask http://127.0.0.1:8090/api/v1/public/domains/allowed
       }
   }

   # ... your existing leadorbit.si and app.leadorbit.si blocks stay as they are ...

   https:// {
       tls {
           on_demand
       }
       encode gzip zstd
       reverse_proxy 127.0.0.1:8090 {
           header_up X-Forwarded-Proto https
           flush_interval -1
       }
   }
   ```
   Caddy adds `?domain=<name>` to the ask URL itself. The named blocks above it keep their own certificates.
3. `.env.production` (optional): `AGENCY_DOMAIN_TARGET=domains.leadorbit.si` (the default) and
   `AGENCY_DOMAIN_IPS=<server IP>`. If the IP is unset, the server's address is read from the target's A record.
   `AGENCY_MAX_DOMAINS=2` is the limit per agency.
4. Check: `curl -s -o /dev/null -w '%{http_code}\n' 'http://127.0.0.1:8090/api/v1/public/domains/allowed?domain=example.com'`
   must print `404`.

**Apache instead of Caddy** (a server where Apache already serves other sites on 80/443): Apache can't get
certificates on demand, so a script sets up each verified agency address. Turn it on once and it runs every 5 minutes:

```bash
cd /var/www/my-lead
sudo bash infrastructure/scripts/agency-domain.sh cron    # once: writes /etc/cron.d/leadorbit-agency-domains
tail -f /var/log/leadorbit-agency-domains.log             # what it added or removed
sudo bash infrastructure/scripts/agency-domain.sh list    # addresses set up now
```

Each run (`sync`) asks Lead Orbit which addresses agencies have verified, writes `agency-<domain>.conf` for new ones
(the same proxy to 127.0.0.1:8090 as leadorbit.si's site), runs `certbot --apache`, and takes down addresses that are
no longer verified; every other site is left alone. After a failed certificate a domain waits an hour before the next
try. Agencies see "Verified, going live" until the script has set their address up, then "Live". `add DOMAIN` and
`remove DOMAIN` do one address by hand. Step 1 above (the `domains` A record) and step 3 still apply; step 2 (Caddy)
doesn't. With Caddy instead, set `AGENCY_DOMAIN_SERVING=on_demand` so a verified domain shows "Live" at once (the
default, `sync`, waits for this script).

Sign-up on an agency's address is by invitation only, and Lead Orbit's name, website pages and install prompt
are hidden there. Sign in with Google and connecting a mailbox, calendar or Google Sheets work there too: Google,
Microsoft and Zoom return to Lead Orbit's address, which hands the browser back to the agency's (AGENCY_MODEL.md 6.4),
so nothing changes in their developer consoles.

---

## Step 10. Create your administrator account

```bash
cd /srv/leadorbit/app
docker compose -f docker-compose.prod.yml --env-file .env.production exec backend \
  python -m app.cli create-superadmin you@yourdomain.com "Your Name"
```

It asks for a password. Sign in at https://app.yourdomain.com/login. As a platform admin, turn on
two-step verification under **Account** straight away.

---

## Step 11. Check everything works

Do each of these and tick it off:

- [ ] **Emails:** send a test email from the server:
      ```bash
      docker compose -f docker-compose.prod.yml --env-file .env.production exec backend \
        python scripts/send_test_email.py you@yourdomain.com
      ```
      It should print `Sent.` and the email should arrive.
- [ ] **Sign up** with a different email: the 6-digit code email arrives, the code works, the welcome
      email arrives.
- [ ] **Forgot password** works end to end, and the "password changed" email arrives.
- [ ] Create an organization and application; import a few contacts.
- [ ] **Chatbot:** create one, add a website as training, test it, and paste its embed code on a test web
      page: the widget opens and answers.
- [ ] **Lead form:** publish one, embed it, submit it: the contact appears.
- [ ] **AI test call** (voice live, see step 12) rings your own phone and the agent speaks.
- [ ] **Platform admin → Settings** shows the providers you configured as connected.

---

## Step 12. Turn on the real services (when you are ready)

Change values in `.env.production`, then restart (step 14, "Change a setting").

| What | Setting | Also do this |
| --- | --- | --- |
| Real campaigns, calls and wallet charges | `COMMUNICATION_MODE=live` | Only after step 11. Customers then need wallet credit. |
| Real voice calls only | `VOICE_MODE=live` | Countries in `VOICE_LIVE_COUNTRIES`, e.g. `["US","IN"]`. Telnyx needs no webhook setup: each call carries its own callback to `https://app.yourdomain.com/api/v1/webhooks/voice/telnyx`. |
| Real wallet top-ups only | `PAYMENTS_MODE=live` | Plus Razorpay and/or Cashfree keys below, and the `SELLER_*` GST details (INR top-ups are refused without them). Free test credit turns off. |
| Razorpay (INR; AED/USD as international payments) | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Razorpay dashboard → Account & Settings → API keys. Webhooks → `https://app.yourdomain.com/api/v1/webhooks/payments/razorpay`, events `payment_link.paid`, `payment_link.expired`, `payment_link.cancelled`, with a secret you choose (put it in `RAZORPAY_WEBHOOK_SECRET`). |
| Cashfree (INR) — the provider customers see now | `CASHFREE_CLIENT_ID`, `CASHFREE_CLIENT_SECRET`, `CASHFREE_ENV` | Cashfree dashboard → Developers → API keys (App ID → `CASHFREE_CLIENT_ID`, Secret key → `CASHFREE_CLIENT_SECRET`). Test keys need `CASHFREE_ENV=sandbox`, live keys `CASHFREE_ENV=production`. `BACKEND_PUBLIC_URL` must be your https address (each payment then tells Cashfree where to send its webhook). Developers → Webhooks → add `https://app.yourdomain.com/api/v1/webhooks/payments/cashfree` with the **Payment** events (and **Payment Links** events if you use `CASHFREE_CHECKOUT=links`) (signed with the secret key; nothing else to copy). Developers → Whitelisting → add your domain, so the hosted page can send customers back. Webhooks are a speed-up: payments are also confirmed by asking Cashfree when the customer returns and every 5 minutes. |
| Stripe | not used yet | Shown as "Coming soon" in the app. |
| Agency plan (client workspaces, client logins, budgets) | `AGENCY_ENABLED=true` | Shows the Agency plan in Billing and lets organizations buy it. Off by default; organizations already on the plan keep working when it is off. See docs/AGENCY_MODEL.md. |
| Slack for AI Team | `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `SLACK_SIGNING_SECRET` | See docs/DEPLOYMENT.md, "AI Team: Slack". |
| Customer campaign email (Amazon SES) | see docs/DEPLOYMENT.md section 3 | Platform emails keep using Gmail. |
| Prospect finder (free open data, live companies) | `PROSPECTS_LIVE=true`, `PROSPECT_BOT_CONTACT_EMAIL`, optional `PROSPECT_GEONAMES_USERNAME` | See "Prospects" below. |
| Push notifications (installable app on phones and desktops) | `WEB_PUSH_VAPID_PUBLIC_KEY`, `WEB_PUSH_VAPID_PRIVATE_KEY`, `WEB_PUSH_SUBJECT` | See "Push notifications" below. |
| Email replies in the inbox (reply detection, stop-on-reply) | `INBOUND_EMAIL_DOMAIN`, `INBOUND_EMAIL_WEBHOOK_SECRET`, optional `INBOUND_EMAIL_SNS_TOPIC_ARN` | See "Email replies (inbound domain)" below. |
| Google Calendar sync for booking pages | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | See "Google Calendar (booking pages)" below. Without them the Calendar card and host calendar badges are hidden. |
| Outreach: "Sign in with Microsoft" mailboxes | `MICROSOFT_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_SECRET`, `MICROSOFT_OAUTH_TENANT` (default `common`) | See "Cold email (Outreach)" below. "Sign in with Google" reuses the Google client above (plus `gmail.send`) and needs the inbound domain. |

### Prospects (free open-data prospect finder)

The prospect finder uses **free and open sources only**: no paid APIs, subscriptions or credits, and no automatic paid fallback. Until `PROSPECTS_LIVE=true` it shows clearly labelled sample companies and never touches the network.

| Source | Used for | Licence (shown with results and in exports) | Setting |
| --- | --- | --- | --- |
| OpenStreetMap via **Overpass** | Businesses of the searched type inside the searched city (name, website, phone, email, address, social links) | © OpenStreetMap contributors, ODbL 1.0 | `PROSPECT_OVERPASS_URLS` (public mirrors by default) |
| **Nominatim** | Turning each "Where?" city into its boundary (and its Wikidata id). Max 1 request a second, cached; only search locations are geocoded, never in bulk | ODbL | `PROSPECT_NOMINATIM_URL` |
| **GeoNames** (optional) | Population and state of each searched place; fallback geocoder | CC BY 4.0 | `PROSPECT_GEONAMES_USERNAME` |
| **Wikidata** | Larger companies headquartered in the city with matching industry: official website (P856), industry, head count (P1128) | CC0 | `PROSPECT_WIKIDATA_ENABLED` |
| **Overture Maps** places (optional, local copy) | Extra businesses from a region you import | CDLA Permissive 2.0 | `python -m app.cli import-overture-places` |
| The companies' **own public websites** | Emails, phones, decision makers and titles, social profiles, job postings, description, logo | each value keeps its page URL | `PROSPECT_CRAWL_*` |

**Settings** (`.env.production`, then restart):

```
PROSPECTS_LIVE=true
PROSPECT_BOT_INFO_URL=https://yourdomain.com/bot          # a page that explains the crawler (optional; default FRONTEND_URL)
PROSPECT_BOT_CONTACT_EMAIL=ops@yourdomain.com             # site owners can write here; not a personal address
PROSPECT_GEONAMES_USERNAME=                               # optional, see below
```

The crawler sends `User-Agent: LeadOrbitBot/1.0 (+<info URL>; <email>)`, reads `robots.txt` first and obeys it (including `Crawl-delay`; robots rules for `LeadOrbitBot` or `*`), reads one page at a time per website (a lock shared through Redis), at most `PROSPECT_CRAWL_MAX_PAGES` (12) public pages per site (home, contact, team/leadership, about, careers, or their sitemap equivalents), same site only, with time, size and rate limits. It never logs in, never works around a CAPTCHA or bot check (the site is marked "Bot check: not read") and never reads paywalled pages. A site whose robots.txt says no is marked "Blocked by robots.txt".

**Worker queue.** Discovery and crawling run on the Celery queue `prospects` (the compose files' worker already listens on it: `-Q default,email,campaigns,imports,webhooks,prospects`). For heavy use run a separate worker for it, e.g. `celery -A app.workers.celery_app worker -Q prospects --concurrency=4`.

**GeoNames (optional, free).** Create an account at geonames.org, confirm the email, then on the account page click **"Click here to enable"** free web services. Put the username in `PROSPECT_GEONAMES_USERNAME`. Free limits: 10,000 credits a day and 1,000 an hour (Lead Orbit stays under `PROSPECT_GEONAMES_HOURLY_LIMIT`=900 and caches answers).

**Self-hosted Nominatim / Overpass (larger workloads).** The public instances are shared and rate-limited. For many searches a day run your own (for example the `mediagis/nominatim` and `wiktorn/overpass-api` Docker images with an India extract from download.geofabrik.de) and set `PROSPECT_NOMINATIM_URL=http://nominatim:8080` and `PROSPECT_OVERPASS_URLS=["http://overpass/api/interpreter"]`. Your own Nominatim also has no 1-request-a-second limit: you may lower `PROSPECT_NOMINATIM_MIN_INTERVAL_SECONDS`.

**Overture Maps places (optional local dataset).** Lead Orbit does not read GeoParquet (that would need an extra library). Make a GeoJSON extract on any machine with Overture's official tool, copy it to the server and import it:

```bash
pip install overturemaps                     # on your laptop, not the server
overturemaps download --bbox=73.70,18.40,74.00,18.65 -f geojsonseq --type=place -o pune.geojsonseq
docker compose -f docker-compose.prod.yml --env-file .env.production cp pune.geojsonseq backend:/tmp/
docker compose -f docker-compose.prod.yml --env-file .env.production exec backend   python -m app.cli import-overture-places /tmp/pune.geojsonseq --release 2026-11-19.0
```

(`--bbox` is west,south,east,north. CSV with `id,name,category,website,phone,email,address,city,region,country,latitude,longitude,confidence` also works. Re-importing updates rows; `python -m app.cli clear-overture-places --country IN` removes them.) Searches then read the local places inside the searched city alongside OpenStreetMap and Wikidata; the "Data source" list in the search window offers "Overture Maps (local copy)".

**Optional JavaScript rendering (Playwright).** Off by default and never required. Only pages whose HTML is clearly an empty JavaScript app are rendered. To enable, add Playwright and Chromium to the backend image (it adds about 400 MB):

```dockerfile
# backend/Dockerfile, after installing requirements.txt
RUN pip install playwright==1.55.0 && playwright install --with-deps chromium
```

then rebuild and set `PROSPECT_RENDER_JS=true`. Without it, such sites are read as plain HTML (often little is found).

**Email checks are free:** syntax (email-validator), a bundled list of disposable providers (`PROSPECT_DISPOSABLE_DOMAINS_FILE` can point to a bigger list, e.g. the CC0 disposable-email-domains list), role inboxes (info@, sales@…), free-mail providers, and the domain's MX records (A record fallback) through DNS. Mailboxes are **never** probed over SMTP (it harms the server's IP reputation and port 25 is blocked on EC2), so the best status is "Domain OK"; addresses built from a name and the company's pattern are always labelled "Pattern guess".

**Pricing.** The wallet is charged per new company found (`PROSPECT_PRICING`, default ₹0.15); there is no verification charge any more.

**Privacy (India DPDP).** Only business contact data from public pages is kept, each value with its source URL and date. The app's do-not-contact list is honoured by every search and every crawl, and **Erase** on a company or person deletes the collected data and keeps the domain/email on do-not-contact so it is not collected again. Exports (CSV/Excel) carry the source columns and the data licences.

### Cold email (Outreach)

Outreach sends short cold email sequences to prospects (Prospects > Sequences). It is a Pro feature. Every email is sent from the **customer's own mailbox**, connected in one of three ways:

- **Sign in with Microsoft** (Outlook.com, Hotmail, Microsoft 365): sends and reads replies and bounces through Microsoft Graph. Needs the Azure app below.
- **Sign in with Google** (Gmail, Google Workspace): **send-only** (`gmail.send`); replies come back through the platform's inbound email domain and a copy is forwarded to the customer's Gmail. Needs the Google client below **and** the [inbound domain](#email-replies-inbound-domain).
- **App password** (any provider): SMTP for sending and IMAP for replies. Needs no settings at all.

It never uses Amazon SES, the campaign engine or the platform's system email for cold email, so cold email can't hurt your own sending reputation.

What has to be true on the server:

- **Outbound ports 465 and 587 (SMTP) and 993 (IMAP) must be open** from the worker container. Some hosts block outbound mail ports on new accounts (on AWS EC2 only port 25 is throttled, which Outreach does not need; ask your host if 465/587 are blocked). The app refuses mail servers on private or local addresses.
- **The `prospects` Celery queue must be served** (the compose worker already listens on it) and the **scheduler** must run: `outreach-tick` every minute (plans and sends due emails one at a time) and `outreach-poll-mailboxes` every 5 minutes (reads new replies and bounces).
- `ENCRYPTION_KEY` must stay the same forever: mailbox passwords and Microsoft / Google tokens are stored encrypted with it.
- For sign-in: `BACKEND_PUBLIC_URL` must be the public HTTPS address (`https://leadorbit.si`), `FRONTEND_URL` the app address (the browser is only ever sent back there) and `COOKIE_SECURE=true`. Signed-in mailboxes need outbound HTTPS to `login.microsoftonline.com`, `graph.microsoft.com`, `oauth2.googleapis.com`, `openidconnect.googleapis.com` and `gmail.googleapis.com`.
- Optional: `OPENROUTER_API_KEY` for AI drafts, personal lines and reply sorting (metered from the wallet; without it a free simulation answers).

How customers connect a mailbox: Prospects > Mailboxes > Connect mailbox, choose the provider (Gmail / Google Workspace, Zoho Mail India or global, Outlook / Microsoft 365, Hostinger, GoDaddy or Custom), and paste an **app password** (Gmail and Google Workspace: turn on 2-Step Verification, then create one at myaccount.google.com/apppasswords; Zoho: Security > App passwords, and turn on IMAP access in Zoho Mail settings; Microsoft 365: the tenant admin must allow "Authenticated SMTP" and IMAP for the mailbox, which many tenants switch off). **Test connection** checks sending and reading separately and explains what failed. Or they choose **Sign in with Microsoft** / **Sign in with Google**, approve, and land back on Prospects > Mailboxes with the account connected (the signed-in address is always the From address). An option the server isn't set up for is shown disabled with a hint.

#### Sign in with Microsoft (Azure app registration)

One Microsoft Entra app serves every customer (any organisation and personal Microsoft accounts):

1. [entra.microsoft.com](https://entra.microsoft.com) (or portal.azure.com) > **App registrations > New registration**. Name **Lead Orbit**. Supported account types: **Accounts in any organizational directory and personal Microsoft accounts** (multi-tenant + personal). Redirect URI: platform **Web**, exactly:
   ```
   https://leadorbit.si/api/v1/integrations/outreach/microsoft/oauth/callback
   ```
   For local development add `http://localhost:8010/api/v1/integrations/outreach/microsoft/oauth/callback` (your `BACKEND_PUBLIC_URL` plus the same path) under Authentication > Web.
2. **Certificates & secrets > New client secret** (24 months). Copy the **value** at once (it is shown only once) and put a calendar reminder to renew it before it expires; when it expires every Microsoft mailbox stops until you set a new one.
3. **API permissions > Add a permission > Microsoft Graph > Delegated permissions**: `openid`, `email`, `offline_access`, `User.Read`, `Mail.Send`, `Mail.Read`. Nothing else: no `Mail.ReadWrite`, no application permissions. Lead Orbit only reads the inbox (replies and bounces since the mailbox was connected; the first check only notes where the inbox ends) and never changes, moves or deletes mail.
4. **Branding & properties**: name, logo, home page `https://leadorbit.si`, terms `https://leadorbit.si/terms`, privacy `https://leadorbit.si/privacy-policy`, and the publisher domain `leadorbit.si`.
5. **Publisher verification** (Branding & properties > "Add MPN ID to verify publisher"): join the **Microsoft AI Cloud Partner Program** (free) with the same company, then enter the Partner ID here. Why: since November 2020 users of most work and school tenants **cannot consent to multi-tenant apps from unverified publishers**; they get "Need admin approval" and the consent screen shows the app as unverified. A verified publisher shows a blue badge and lets users approve `Mail.Send` / `Mail.Read` themselves (where their admin allows user consent).
6. `.env.production`:
   ```
   MICROSOFT_OAUTH_CLIENT_ID=<Application (client) ID>
   MICROSOFT_OAUTH_CLIENT_SECRET=<client secret value>
   MICROSOFT_OAUTH_TENANT=common
   ```
   Restart. `common` lets every organisation and personal account sign in (a single tenant ID restricts it to one organisation).
7. Check: Prospects > Mailboxes > Connect mailbox > **Sign in with Microsoft**, approve, and the mailbox appears as "Signed in with Microsoft". Test connection checks sending and reading.

**"Need admin approval"** (AADSTS65001 / 90094): the customer's organisation lets only administrators approve apps. The Mailboxes page shows a link for their IT admin (`https://login.microsoftonline.com/organizations/adminconsent?client_id=...&redirect_uri=...`, which grants the permissions listed in step 3, so keep that list exact); the admin opens it once, approves for the whole organisation, and then anyone there can sign in.

If a password change, a security policy or the user removes the app, the refresh fails: the mailbox is set to "Sign-in failed", its sequences stop sending from it, and its owners are told once to **Reconnect** (the same account must sign in). **Remove** deletes Lead Orbit's tokens; Microsoft has no API to withdraw a user's consent, so the page tells the user to remove Lead Orbit at myapps.microsoft.com (work or school) or account.live.com/consent/Manage (personal).

#### Continue with Google (signing in to Lead Orbit)

The login, sign-up and invitation pages show **Continue with Google** when `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` are set (the same client as Google Calendar below). Set `GOOGLE_SIGN_IN_ENABLED=false` to hide the button.

1. **Credentials** > your "Lead Orbit web" client > add an **Authorized redirect URI**:
   ```
   https://leadorbit.si/api/v1/auth/google/callback
   ```
   (locally `http://localhost:8010/api/v1/auth/google/callback`).
2. **Data access**: the scopes are `openid`, `.../auth/userinfo.email` and `.../auth/userinfo.profile`. These are *non-sensitive*: they need no verification, but while the app's publishing status is **Testing** only listed test users can sign in. Publish the app ("In production") for everyone.

A Google account signs in to the Lead Orbit account with the same email address (and is linked to it from then on), or creates a new, already-verified account without a password. Its owner can set one later from **Account > Password** (it emails a link). Two-step verification still applies. If the matching account's email was never verified, linking it resets its password and two-step settings and signs out its sessions, because someone else may have registered that address first.

#### Sign in with Google (Gmail send-only)

Uses the **same Google OAuth client as Google Calendar** below (set that up first):

1. **APIs & Services > Library** > enable **Gmail API**.
2. **Data access** > add exactly one more scope: `https://www.googleapis.com/auth/gmail.send` (send only). Never add `gmail.readonly`, `gmail.modify` or `https://mail.google.com/`: those are *restricted* scopes that require a paid third-party security assessment (CASA) every year. Lead Orbit asks for `gmail.send` only when a customer connects a mailbox (incremental consent), so an existing Calendar connection is not affected.
3. **Credentials** > your "Lead Orbit web" client > add a second **Authorized redirect URI**:
   ```
   https://leadorbit.si/api/v1/integrations/outreach/google/oauth/callback
   ```
   (locally `http://localhost:8010/api/v1/integrations/outreach/google/oauth/callback`). No new environment variables: `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` are reused.
4. **Verification.** `gmail.send` is a *sensitive* scope (like the Calendar scopes): until Google verifies the app only test users can connect. Add it to the same verification request (explain "send the user's own cold email sequences from their Gmail" and show it in the demo video). No security assessment (CASA) is needed for sensitive scopes.

**Gmail reply tracking needs the inbound domain.** Because Lead Orbit can't read a send-only Gmail, every email from a Google-signed-in mailbox carries `Reply-To: r+<signed token>@<INBOUND_EMAIL_DOMAIN>`. Replies arrive through the [inbound domain](#email-replies-inbound-domain) pipeline and go through the same flow as other Outreach replies (the sequence stops for that address everywhere, Chat > Inbox, the automation trigger, CRM rules, AI sorting, unsubscribe requests to do-not-contact). A copy of each reply is emailed to the mailbox's Gmail (through the platform's system email, `Reply-To` the prospect, subject "Reply from <prospect>: <subject>"); customers can turn that off per mailbox. Answering from Lead Orbit's inbox sends from the Gmail, through Gmail's API. Limits to explain to customers:

- Without `INBOUND_EMAIL_DOMAIN` a Gmail can still be signed in, but sequences refuse to launch or resume with it ("Reply tracking for Gmail needs the platform's inbound email domain...") and the mailbox shows a warning. Customers can connect the same Gmail with an app password instead.
- **Bounces are not seen**: they go to the customer's Gmail. Lead Orbit still pauses the mailbox when Gmail refuses to send (sending limit, revoked access).
- A reply sent to the Gmail address directly (ignoring Reply-To) isn't tracked.

**Remove** revokes Lead Orbit's Google grant, unless the same Google account is also connected for Google Calendar or another mailbox (revoking would disconnect those too).

Safety rules built in (tunable in `.env.production`, defaults shown):

| Setting | Default | What it does |
|---|---|---|
| `OUTREACH_DEFAULT_DAILY_CAP` / `OUTREACH_MAX_DAILY_CAP` | 30 / 100 | Emails a mailbox may send in any 24 hours (customers can't set more than the maximum) |
| `OUTREACH_WARMUP_START` / `OUTREACH_WARMUP_STEP` | 10 / 5 | Warm-up: 10 a day on the first day, 5 more each day, up to the mailbox's limit |
| `OUTREACH_MIN_DELAY_SECONDS` / `OUTREACH_MAX_DELAY_SECONDS` | 60 / 1800 | Bounds for the random gap between two emails of one mailbox (the app's default gap is 2 to 6 minutes) |
| `OUTREACH_BOUNCE_PAUSE_RATE` | 0.05 | A mailbox is paused (and its owners notified) when more than 5% of its last 50 emails bounced (or 3 of them did); it is also paused when sign-in fails |
| `OUTREACH_OOO_DELAY_DAYS` | 3 | An out-of-office reply pushes the next follow-up back by this many days |
| `OUTREACH_NETWORK_TIMEOUT_SECONDS` | 20 | Timeout for every SMTP and IMAP connection |

Emails only go out inside each sequence's sending window (its time zone, days and hours; default Asia/Kolkata, Monday to Friday, 09:30 to 18:30) and rotate across the sequence's mailboxes. Each email has a plain-text and an HTML part, the sender's postal address, a visible unsubscribe link and the `List-Unsubscribe` / `List-Unsubscribe-Post` (one-click) headers; the unsubscribe page is `https://app.yourdomain.com/api/v1/public/outreach/unsubscribe/<token>`. Unsubscribes and bounces are added to the prospecting do-not-contact list and the app's email suppression list, which are checked again right before every send. A reply stops the sequence for that address everywhere, appears in **Chat > Inbox**, fires the "Prospect replies to outreach" automation trigger and (unless it says "not interested" or "stop") adds the person to the CRM with source "Prospecting" and no marketing consent. Before the first launch in each application someone must accept a compliance statement (stored with who and when, and in the audit log). Opens and clicks are not tracked.

Sending is at most once: an email is marked "sending" before the SMTP call, so if a worker dies mid-send the prospect is set to "Needs attention" instead of being emailed twice. The first time a mailbox is read, Lead Orbit only notes where the inbox ends; it never imports older mail, and it reads with `BODY.PEEK` so messages stay unread.

### Email replies (inbound domain)

When a lead replies to an email Lead Orbit sent (campaign, workflow email, one-off email, form auto-reply), the reply shows up in **Chat > Inbox** (Email filter), on the contact's timeline, alerts the owner, and stops the follow-up emails of workflows with "Stop follow-up emails when the contact replies" on. For that, replies must come back to Lead Orbit:

1. **Pick a subdomain used only for replies**, e.g. `reply.yourdomain.com` (never your main domain: its MX must keep pointing at your own mailboxes). Set `INBOUND_EMAIL_DOMAIN=reply.yourdomain.com` and a long random `INBOUND_EMAIL_WEBHOOK_SECRET` (`openssl rand -hex 32`). From then on every customer email carries `Reply-To: r+<signed token>@reply.yourdomain.com`. (The customer's own Reply-To is replaced; the reply itself is emailed to the contact's owner as a "Leads" alert, so nobody misses it.)
2. **Receive mail for the subdomain with one of these** (only one):
   - **Amazon SES (recommended when SES sends your email).** DNS: `MX reply.yourdomain.com → 10 inbound-smtp.<region>.amazonaws.com` (a region with SES receiving, e.g. `eu-west-1`, `us-east-1`; verify the domain in SES there). SES → Email receiving → create a rule set (make it active) with a rule for `reply.yourdomain.com`: action **SNS**, encoding UTF-8, a new topic (e.g. `leadorbit-inbound`); turn spam and virus scanning on. In SNS, subscribe the topic with protocol HTTPS to `https://app.yourdomain.com/api/v1/webhooks/email/inbound/ses` (the subscription is confirmed automatically; signatures are always checked). Put the topic ARN in `INBOUND_EMAIL_SNS_TOPIC_ARN`. SNS carries messages up to 150 KB: larger replies arrive without their body (use an S3 action plus your own forwarder to the generic endpoint if that matters).
   - **Anything else** (Cloudflare Email Routing + an Email Worker, Postfix with a pipe script, a forwarding service): POST JSON to `https://app.yourdomain.com/api/v1/webhooks/email/inbound` with the header `X-Inbound-Secret: <INBOUND_EMAIL_WEBHOOK_SECRET>` (or `X-Signature:` hex HMAC-SHA256 of the body with the secret). Body: `{"raw": "<the whole RFC 822 message>"}`, or parsed fields `{"from", "to", "cc", "subject", "text", "html", "headers", "message_id", "in_reply_to", "references"}`.
3. Restart, send yourself a one-off email from a contact (with your own address), reply to it, and check it appears in the inbox within a few seconds. Out-of-office replies, bounces and spam are recorded but never shown as replies.

Without `INBOUND_EMAIL_DOMAIN` nothing changes: replies go to each sender's own Reply-To as before.

### Google Calendar (booking pages)

Each booking page host can connect their own Google Calendar under **Account > Calendar**. Their busy times are then left out of their booking pages' free slots (read with Google's FreeBusy API, cached for 3 minutes; if Google can't be reached, only Lead Orbit bookings count), and each booking with them is added to the calendar they choose, moved when the visitor reschedules and deleted when it is cancelled. Google is told not to email the visitor (Lead Orbit already sends the confirmation). One Google Cloud OAuth client serves everyone:

1. **Project.** [console.cloud.google.com](https://console.cloud.google.com) > create a project (e.g. "Lead Orbit"). **APIs & Services > Library** > enable **Google Calendar API**.
2. **OAuth consent screen** (Google Auth Platform > Branding / Audience / Data access):
   - App name **Lead Orbit**, support email, logo, app home page `https://leadorbit.si`, privacy policy `https://leadorbit.si/privacy-policy` and terms `https://leadorbit.si/terms`, authorized domain `leadorbit.si` (verify it in Search Console if asked).
   - Audience: **External**. While testing, add your own Google accounts as test users (testing-mode grants expire after 7 days; hosts then see "Needs reconnecting").
   - Data access (scopes), exactly these:
     - `openid`, `.../auth/userinfo.email` (shows which Google account is connected),
     - `https://www.googleapis.com/auth/calendar.events` (create, move and delete the booking's event; not calendar settings or sharing),
     - `https://www.googleapis.com/auth/calendar.freebusy` (only busy/free blocks: Lead Orbit never sees event titles, guests or descriptions),
     - `https://www.googleapis.com/auth/calendar.calendarlist.readonly` (the names of the host's calendars, for "Add new bookings to").
3. **Credentials > Create credentials > OAuth client ID**, type **Web application**, name "Lead Orbit web". **Authorized redirect URIs**, exactly (it is `BACKEND_PUBLIC_URL` + the path, so `BACKEND_PUBLIC_URL` must be `https://leadorbit.si`):
   ```
   https://leadorbit.si/api/v1/integrations/google-calendar/oauth/callback
   ```
   For local development add `http://localhost:8010/api/v1/integrations/google-calendar/oauth/callback` (your `BACKEND_PUBLIC_URL` plus the same path). No JavaScript origins are needed.
4. Copy the client ID and secret into `.env.production` as `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` and restart. `ENCRYPTION_KEY` encrypts the saved Google tokens (never change it). `COOKIE_SECURE=true` (required in production anyway) keeps the short-lived connect cookie on HTTPS.
5. **Verification.** `calendar.events`, `calendar.freebusy` and `calendar.calendarlist.readonly` are *sensitive* scopes: until Google verifies the app, only test users can connect (others see "Google hasn't verified this app", and an unverified app is capped at 100 users). Before opening it to customers: Audience > **Publish app**, then submit for verification (Data access > Prepare for verification): the privacy policy must say what calendar data is used for, and Google asks for a short demo video of the connect flow and why each scope is needed (the reasons above). Sensitive scopes need no third-party security assessment (only *restricted* scopes do). Verification usually takes a few days to a few weeks.
6. Check: Account > Calendar > **Connect Google Calendar**, approve, and you land back on the Account page with "Connected" and your Google address. Open one of your booking pages: a time you're busy in Google is no longer offered. Book a slot: the event appears in your calendar within seconds (the Celery worker adds it; failures are retried for about half an hour and never affect the booking).

If someone removes Lead Orbit's access in their Google account (or the grant expires), Lead Orbit marks their calendar "Needs reconnecting", tells them once (notification and "Leads" alert email), and keeps taking bookings from Lead Orbit's own calendar until they reconnect. **Disconnect** revokes the grant at Google; events already added stay in the calendar.

**Google Meet links.** A booking page whose location is **Google Meet** gets a separate Meet link for every booking, made with the event in the host's Google Calendar (no extra scope: `calendar.events` covers it). Every host of the page must have Google Calendar connected. The visitor is emailed the link as soon as it exists, a minute or so after the confirmation.

### Google Sheets (Integrations)

Each application can connect a Google account under **Settings > Integrations** and add sheets: Lead Orbit creates a spreadsheet with a header row and appends a row for every new form submission, contact, lead, booking, deal or payment. It uses the same Google OAuth client as the calendar:

1. **APIs & Services > Library**: enable **Google Sheets API** (and **Google Drive API**).
2. **Data access**: add `https://www.googleapis.com/auth/drive.file` (Lead Orbit can open only the files it created; it is a non-sensitive scope, so it adds nothing to verification).
3. **Credentials** > the web client > add the redirect URI `https://leadorbit.si/api/v1/integrations/google-sheets/oauth/callback` (and `http://localhost:8010/...` for development).

Rows are written as plain text (a cell starting with "=" is never run as a formula). If someone deletes the spreadsheet, the feed turns itself off and shows why.

### Outlook Calendar and Teams links (booking pages)

Hosts on Microsoft 365 or Outlook.com can connect **Outlook Calendar** instead of Google (one calendar per person) under **Account > Calendar**. It works the same way: busy times are left out of their slots and each booking becomes an event in their calendar. Outlook isn't given the visitor as an attendee (it would email its own invitation), so their details go in the event notes. On a booking page whose location is **Microsoft Teams**, each booking gets its own Teams link (Microsoft 365 work or school accounts only; personal Outlook.com accounts can't create Teams meetings this way).

It reuses the Microsoft app from *Sign in with Microsoft* above (`MICROSOFT_OAUTH_CLIENT_ID` / `SECRET`):

1. Entra admin center > **App registrations** > your Lead Orbit app > **Authentication** > add the redirect URI (Web):
   ```
   https://leadorbit.si/api/v1/integrations/microsoft-calendar/oauth/callback
   ```
   (and `http://localhost:8010/api/v1/integrations/microsoft-calendar/oauth/callback` for local development).
2. **API permissions** > Add > Microsoft Graph > Delegated: `Calendars.ReadWrite` (plus `openid`, `email`, `offline_access`, `User.Read`, already there for mailboxes). No admin consent is needed for these on most tenants; a company that blocks user consent must approve Lead Orbit once in its own admin center.
3. Restart. Account > Calendar now offers **Connect Outlook Calendar**.

Microsoft has no way for an app to revoke one person's grant: **Disconnect** forgets the tokens, and the person can remove Lead Orbit at myapps.microsoft.com (work) or account.live.com (personal).

### Zoom (meetings for bookings)

On a booking page whose location is **Zoom**, each booking gets its own meeting in the host's Zoom account (every host connects Zoom under **Account > Calendar**; a calendar is optional). Rescheduling moves the meeting and cancelling deletes it.

1. [marketplace.zoom.us](https://marketplace.zoom.us) > Develop > **Build App** > **General App**, management type **User-managed**.
2. **OAuth redirect URL** and the allow list:
   ```
   https://leadorbit.si/api/v1/integrations/zoom/oauth/callback
   ```
3. **Scopes**: `meeting:write:meeting` (also covers update and delete on most apps; add `meeting:update:meeting` and `meeting:delete:meeting` if Zoom lists them separately) and `user:read:user` (which Zoom account is connected).
4. Copy the client ID and secret into `.env.production` as `ZOOM_CLIENT_ID` and `ZOOM_CLIENT_SECRET` and restart.
5. While the app is in development only your own Zoom account can connect. To let customers connect, submit it for publishing on the Zoom Marketplace (Zoom reviews it; usually a few weeks).

### Lead Orbit Meet (video calls)

Booking pages can use **Video call: Lead Orbit Meet**: every booking gets a browser video room (`/m/<token>`), and the
team can start meetings from **Meetings**. Audio and video go straight between the two browsers; Lead Orbit only relays
the set-up messages over the existing WebSocket (`/api/v1/public/meet/ws`, already proxied by nginx). Calls that can't
connect directly (strict mobile networks, office firewalls) need a relay:

1. Cloudflare dashboard > **Realtime > TURN Server** > Create a TURN key.
2. Put its id and API token in `.env.production` as `CLOUDFLARE_TURN_KEY_ID` and `CLOUDFLARE_TURN_API_TOKEN`, and
   restart. Cloudflare charges $0.05 per GB of relayed traffic (only relayed calls use it).
3. Check: **Meetings > Past** shows how many connections went through the relay, by network type.

Without these settings calls still work on most networks, but some mobile users won't connect.

### AI receptionist (inbound calls, US)

Businesses take a dedicated US number under **Voice > AI receptionist**; their AI agent answers calls to it and can book meetings on a booking page. Numbers come from the same pool as outbound caller numbers (Admin > Phone numbers): a taken number is marked "assigned" and is never used for outbound calls, and goes back to the pool when released. Keep a few spare US local numbers in the pool (a business can't take the last one).

- In Telnyx, every pool number must be on the Call Control application `TELNYX_CONNECTION_ID` (Numbers > My Numbers > Connection). Incoming calls then reach `/api/v1/webhooks/voice/telnyx` like outbound ones; calls to a number no business has are hung up.
- Price: `RECEPTIONIST_NUMBER_MONTHLY_USD` (default 3.0) a month from the wallet, one number included on Pro; `RECEPTIONIST_GRACE_DAYS` (default 7) before an unpaid number is released. Call minutes are charged at the AI call rate.

### Website assistant (the chatbot on leadorbit.si)

Open **Platform admin > Website assistant** as a super admin. The first visit creates an internal workspace,
"Lead Orbit (website)", with the assistant and its built-in knowledge: every product page and FAQ, plus plans and
prices read live from the billing code (refreshed every 6 hours and on each visit). Add your own FAQs, text, files
or links under Training, try it in the test chat, then click **Publish**: the marketing site loads it automatically,
with no install code. It needs `OPENROUTER_API_KEY` (without it, replies are simulated). Its AI cost is shown on that
page and is not charged to any wallet. Leads and chats are in the internal workspace's CRM and chat inbox.

When the product pages change, run `node scripts/export-assistant-knowledge.mjs` in `frontend/` and commit the
updated `backend/app/services/platform_assistant/knowledge/products.md`.

### Help and support tickets

Customers raise requests from the **?** Help menu > **Contact support** (category, description, up to 5 files of
10 MB). Each new request and each customer reply is emailed to `SUPPORT_TICKETS_EMAIL` with the customer as
Reply-To, and shows in **Platform admin > Support tickets**, where staff reply (the customer gets an email and an
in-app notification) or add internal notes. Make sure that mailbox exists and receives mail.

### Push notifications

Lead Orbit is an installable app (Chrome/Edge/Android: profile menu > **Install app**; iPhone/iPad: Safari > Share > **Add to Home Screen**). Its alerts (lead assigned, hot lead, task due, chat handoff, low wallet...) can also arrive as push notifications; each person turns them on per device under **Account > Email and push alerts**. It needs a key pair (VAPID), made once:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec backend   python -m app.cli generate-vapid-keys
```

(Without Docker: `cd backend && python -m app.cli generate-vapid-keys`. Any standard VAPID generator also works, e.g. `npx web-push generate-vapid-keys`: same base64url format.) Put the two printed lines in `.env.production`, plus `WEB_PUSH_SUBJECT=mailto:support@yourdomain.com`, and restart. **Never change the keys afterwards**: every device would have to turn push on again. Push needs HTTPS (step 9); the service worker `/sw.js` is served uncached by the frontend's nginx.

---

## Step 13. Backups and alerts (do this on day one)

Backups run by themselves: the `backup` service in `docker-compose.prod.yml` dumps the database and the
uploaded files every night at 02:30 India time (`BACKUP_AT=2100`, UTC) into the `backups` Docker volume,
and keeps 7 days there. The worker then copies every backup to S3 (encrypted) and keeps the newest of each
of the last 30 days and 12 weeks there. If a backup is late or fails, an upload fails, a background job
fails for good, the API hits an unexpected error, or the worker or scheduler stops, the platform super
admins get an email (each problem at most once an hour).

**1. Make a private S3 bucket for backups** (not the one used for uploads). In the AWS console: S3 →
Create bucket, for example `leadorbit-backups`, same region as the server, "Block all public access" on.

**2. Let the server's AWS keys use it.** Add this policy to the IAM user whose keys are in
`.env.production` (`AWS_ACCESS_KEY_ID`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": "arn:aws:s3:::leadorbit-backups"},
    {"Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
     "Resource": "arn:aws:s3:::leadorbit-backups/*"}
  ]
}
```

**3. Add to `.env.production`:**

```bash
BACKUP_S3_BUCKET=leadorbit-backups
# Who gets alert emails (comma-separated JSON list). Empty = every platform super admin.
OPS_ALERT_EMAILS=["you@yourcompany.com"]
```

**4. Start it** (the normal deploy command starts the new service too), then take the first backup now
instead of waiting for tonight:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
docker compose -f docker-compose.prod.yml --env-file .env.production exec backup bash /backup.sh once
```

Within 15 minutes, **Admin → Settings → Backups** shows the backup and "Copied to S3". Press **Send test
alert** in the "Background jobs and alerts" card and check the email arrives.

**5. Restore tests run by themselves.** A backup only counts once it has been restored. Once a week, right
after that night's backup, the backup service restores the newest backup into a separate, temporary MySQL
server inside its own container. That server has no network and its own data folder, and it is deleted
afterwards; the production database is never written to. The test checks that:

- the file unpacks;
- every statement loads;
- the schema version and core tables (roles, organizations, users) are there;
- the uploaded-files archive from the same night can be read.

**Admin → Settings → Backups** shows the result ("Restore test passed", with table and row counts). Super
admins can press **Test restore now**. A failed test, or no test for 9 days (`BACKUP_VERIFY_MAX_AGE_DAYS`),
emails an alert. To run one by hand and watch it:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec backup bash /backup.sh verify
```

It needs free disk space of about three times the database's size while it runs. The same script is also
tested on every push to GitHub (the "Backup + restore test" CI job).

**6. Watch from outside.** Alerts come from the server itself, so they can't report the server being
down. Add a free uptime monitor (UptimeRobot or Better Stack) on
`https://leadorbit.si/api/v1/health/deep`, every 5 minutes, alerting your email/phone. It answers 503
when the database or queue is down, background jobs have stopped, or the newest backup is too old.

Useful commands:

```bash
C="docker compose -f docker-compose.prod.yml --env-file .env.production"
$C logs --tail 50 backup                      # what the backup service did
$C exec backup ls -lh /backups                # local backups
aws s3 ls s3://leadorbit-backups/backups/     # off-site copies
```

Restore (into the running database; only when you really need to). From the server's local copy:

```bash
$C exec -T backup sh -c 'gunzip -c /backups/signalcraft_YYYYMMDD_HHMM.sql.gz' |   $C exec -T mysql sh -c 'mysql -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"'
```

From S3 (for example on a new server):

```bash
aws s3 cp s3://leadorbit-backups/backups/signalcraft_YYYYMMDD_HHMM.sql.gz - | gunzip |   $C exec -T mysql sh -c 'mysql -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"'
# Uploaded files:
aws s3 cp s3://leadorbit-backups/backups/signalcraft_files_YYYYMMDD_HHMM.tar.gz /tmp/files.tar.gz
docker run --rm -v signalcraft-prod_backend_var:/data -v /tmp:/in alpine tar xzf /in/files.tar.gz -C /data
```

If you set up the older cron `backup.sh` from a previous version of this guide, remove that cron line
(`crontab -e`): the backup service replaces it.

---

### Changing provider keys from the admin console

Super admins can set provider keys in **Admin → Keys**: OpenRouter, Cashfree/Razorpay/Stripe, Telnyx/Exotel,
Meta, Microsoft/Zoom/Slack apps, Cloudflare and Turnstile. There's no need to edit
`.env.production` or restart anything.

- **Overrides the server's value.** A key set there replaces the value in `.env.production`. **Remove**
  goes back to the server's value. The API and the worker pick up a change within a minute.
- **Encrypted and write-only.** Values are encrypted with `ENCRYPTION_KEY` and never shown again; only
  their last 4 characters are shown, and only for long values. Keep `ENCRYPTION_KEY` unchanged: if it changes, keys set in the
  console can't be decrypted. The page then says so, and you set them again.
- **Checked on every change.** Each change needs two-factor authentication on your account, your password
  and a fresh authenticator code. Five wrong passwords lock the page for that admin for 15 minutes. Each
  change is written to the audit log (the key's name, never its value) and emailed to the alert recipients
  (`OPS_ALERT_EMAILS`).
- **Test before saving.** The OpenRouter key has a **Test** button that checks the key, and its remaining
  credit, before you save it.
- **Some keys stay on the server.** These can only be set in `.env.production`:
  - `SECRET_KEY`, `ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_URL`, the AWS keys, `SENTRY_DSN` and the web-push
    private key. The server needs them to start, sign sessions, decrypt the keys above, or reach its
    database and backups.
  - `SMTP_PASSWORD`, because it carries the alert emails about key changes.
  - `EXOTEL_WEBHOOK_SECRET`, because calls already in progress use it.
  - The Google sign-in client ID and secret, because they decide who can sign in.

---

## Step 14. Day-to-day commands

Run these from `/srv/leadorbit/app`. To type less, create a shortcut once:

```bash
echo "alias lo='docker compose -f /srv/leadorbit/app/docker-compose.prod.yml --env-file /srv/leadorbit/app/.env.production --project-directory /srv/leadorbit/app'" >> ~/.bashrc
source ~/.bashrc
```

| Task | Command |
| --- | --- |
| See what's running | `lo ps` |
| Live logs (all / one service) | `lo logs -f --tail=100` / `lo logs -f backend` |
| **Deploy a new version** | `cd /srv/leadorbit/app && git pull && lo up -d --build` (database changes are applied automatically by `migrate`) |
| **Change a setting** | edit `.env.production`, then `lo up -d` (recreates containers with the new values) |
| Restart one service | `lo restart worker` |
| Stop everything | `lo down` (data is kept in volumes; **never** add `-v`, that deletes the database) |
| Database shell | `lo exec mysql sh -c 'mysql -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"'` |
| Disk space | `df -h` and `docker system df`; clean old images with `docker image prune -f` |

---

## Step 15. If something goes wrong

| Symptom | Check |
| --- | --- |
| `migrate` shows `exited (1)` | `lo logs migrate`. Usually a wrong `MYSQL_*` value or the database was still starting: run `lo up -d` again. |
| `backend` keeps restarting | `lo logs backend`. In production it refuses to start with a weak `SECRET_KEY` (under 32 characters), a missing `ENCRYPTION_KEY`, or `COOKIE_SECURE` not `true`; the log says which. |
| Website loads but sign-in fails | `FRONTEND_URL`, `CORS_ORIGINS` and the address in the browser must all be exactly `https://app.yourdomain.com`. |
| No emails arrive | Run the test in step 11. `auth_failed` means the Gmail App Password is wrong (no spaces) or 2-Step Verification was turned off on the Gmail account. Also look in spam. Gmail allows about 500 emails a day. |
| Chat widget or form doesn't show on a customer's website | Open `https://app.yourdomain.com/embed/chat.js` in a browser: it must load. Check the bot's **Allowed domains** setting. |
| AI says "paused for a short while" (or "unavailable") | You also get an alert email. OpenRouter answered 402 (the account behind `OPENROUTER_API_KEY` has no credits: top up at openrouter.ai/settings/credits, and turn on auto top-up) or 401 (the key is wrong, expired or revoked: create a key with no expiry on the account that has the credits). After changing the key, recreate the containers: `lo up -d --force-recreate backend worker scheduler` (a restart keeps the old key). |
| AI call connects but is silent | `lo logs backend | grep -i relay`. Caddy and nginx must pass WebSockets (the configs above do). |
| Can't sign in as the super admin (and the reset email doesn't arrive) | `lo exec backend python -m app.cli set-password you@example.com`, then type the new password twice. It signs that account out everywhere; two-factor authentication stays on. |
| HTTPS certificate error | DNS (step 1) must point here and ports 80 and 443 must be open (`sudo ufw status`). `sudo journalctl -u caddy --no-pager | tail -50`. |
| Server slow or out of memory | `free -h`, `docker stats`. Move to 8 GB RAM, or lower `--concurrency` of the worker in `docker-compose.prod.yml`. |

---

## Go-live checklist

- [ ] Step 11 fully ticked on the real domain
- [ ] Backups run nightly **and** are copied off the server (or snapshots are on)
- [ ] Your admin account has two-step verification on
- [ ] `.env.production` is only on the server (never in git) and you have a copy in a password manager
- [ ] `COMMUNICATION_MODE=live` and payment keys set only when you are ready to charge
- [ ] Uptime monitor (e.g. UptimeRobot, free) on `https://app.yourdomain.com/api/v1/health`
- [ ] Backups reach S3 and the test alert email arrives (Step 13); uptime monitor on `/api/v1/health/deep`
- [ ] Optional: error reports with `SENTRY_DSN` (see docs/DEPLOYMENT.md, "Monitoring")
