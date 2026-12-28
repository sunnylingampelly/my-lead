"""Application settings loaded from environment variables."""
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_INSECURE_DEFAULT = "change-me-in-production-please-use-a-long-random-value"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "Lead Orbit"
    ENVIRONMENT: Literal["development", "test", "staging", "production"] = "development"
    API_V1_PREFIX: str = "/api/v1"
    FRONTEND_URL: str = "http://localhost:5173"
    # The public website, when it is on a different host from the app (FRONTEND_URL), e.g. https://leadorbit.si
    # with the app on https://app.leadorbit.si. Used for "Powered by Lead Orbit" links. Empty: FRONTEND_URL.
    WEBSITE_URL: str = ""
    BACKEND_PUBLIC_URL: str = "http://localhost:8000"

    DATABASE_URL: str = "mysql+pymysql://signalcraft:signalcraft@localhost:3306/signalcraft?charset=utf8mb4"
    DATABASE_ECHO: bool = False
    REDIS_URL: str = "redis://localhost:6379/0"

    SECRET_KEY: str = _INSECURE_DEFAULT
    # Key material for encrypting provider secrets at rest. Derived into a Fernet key.
    ENCRYPTION_KEY: str = _INSECURE_DEFAULT
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_TTL_MINUTES: int = 15
    REFRESH_TOKEN_TTL_DAYS: int = 30
    # A rotated refresh token is accepted once more within this many seconds if its successor was never used
    # (a reload aborted the refresh response). Outside it, or once the successor is used, reuse = theft.
    REFRESH_REUSE_GRACE_SECONDS: int = 30
    EMAIL_VERIFICATION_TTL_HOURS: int = 24
    PASSWORD_RESET_TTL_MINUTES: int = 60
    INVITATION_TTL_DAYS: int = 7
    REFRESH_COOKIE_NAME: str = "sc_refresh"
    COOKIE_SECURE: bool = False
    # The website and the app on separate hosts (leadorbit.si and app.leadorbit.si): set to "leadorbit.si" so
    # sign-in and OAuth cookies are shared by both (app/core/cookie_domain.py). Empty: cookies stay host-only.
    COOKIE_DOMAIN: str = ""

    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Celery. When eager, tasks run in-process (tests and docker-less local development).
    CELERY_TASK_ALWAYS_EAGER: bool = False

    # Communication. "simulation" never contacts a real provider.
    COMMUNICATION_MODE: Literal["simulation", "live"] = "simulation"
    SYSTEM_EMAIL_PROVIDER: Literal["simulation", "ses", "smtp"] = "simulation"
    # Platform-email-only override of COMMUNICATION_MODE ("" follows it). SYSTEM_EMAIL_MODE=live sends real
    # sign-up codes, password resets and invitations while campaigns, calls and the rest stay simulated.
    SYSTEM_EMAIL_MODE: Literal["", "simulation", "live"] = ""
    SYSTEM_EMAIL_FROM_NAME: str = "Lead Orbit"
    SYSTEM_EMAIL_FROM_ADDRESS: str = "no-reply@leadorbit.local"
    # Where replies to platform emails go (defaults to the from address) and the help address shown in them.
    SYSTEM_EMAIL_REPLY_TO: str | None = None
    SUPPORT_EMAIL: str | None = None
    # Help and support tickets (Help > Contact support): every new ticket and customer reply is emailed here, with
    # the customer as Reply-To. Attachments: up to SUPPORT_MAX_FILES files per message, SUPPORT_UPLOAD_MAX_BYTES each.
    SUPPORT_TICKETS_EMAIL: str = "support@leadorbit.si"
    SUPPORT_MAX_FILES: int = 5
    SUPPORT_UPLOAD_MAX_BYTES: int = 10 * 1024 * 1024
    # Resolved and closed tickets (their messages and files) are deleted after this many days without activity.
    # 0 keeps them forever.
    SUPPORT_TICKET_RETENTION_DAYS: int = 365
    # Owner email alerts (new lead assigned, hot lead, task due, SLA missed, chat handoff, low balance...), on top of
    # the in-app bell. At most one email per user and alert target (type + link) per THROTTLE_MINUTES, and at most
    # MAX_PER_HOUR emails per user and alert type. Users turn categories off under Account > Email alerts.
    EMAIL_ALERTS_ENABLED: bool = True
    EMAIL_ALERT_THROTTLE_MINUTES: int = 30
    EMAIL_ALERT_MAX_PER_HOUR: int = 10
    # Web push: the same alerts as notifications on phones and desktops (Account > Push notifications on this
    # device). Off until all three are set. Generate the pair once with `python -m app.cli generate-vapid-keys` and
    # never change it: existing subscriptions are tied to the public key. SUBJECT is a contact, e.g. mailto:you@x.com.
    WEB_PUSH_VAPID_PUBLIC_KEY: str | None = None
    WEB_PUSH_VAPID_PRIVATE_KEY: str | None = None
    WEB_PUSH_SUBJECT: str | None = None
    # SMTP (SYSTEM_EMAIL_PROVIDER=smtp), e.g. Gmail: smtp.gmail.com, 587, starttls, the address and an App Password.
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_SECURITY: Literal["starttls", "ssl", "none"] = "starttls"
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    # Sign-up verification: the 6-digit code in the email works for this long (the link for EMAIL_VERIFICATION_TTL_HOURS).
    EMAIL_CODE_TTL_MINUTES: int = 30
    EMAIL_CODE_MAX_ATTEMPTS: int = 5
    # Verify Amazon SNS signatures on SES notifications (never disable in production).
    SES_VERIFY_SNS_SIGNATURES: bool = True
    # Reply detection (unified inbox). When set, customer email (campaigns, workflow steps, one-off emails, form
    # auto-replies) carries Reply-To: r+<signed token>@INBOUND_EMAIL_DOMAIN, so replies come back to Lead Orbit
    # (the domain's MX must point at SES inbound; see docs/SERVER_SETUP.md). Empty keeps
    # each sender's own Reply-To; replies are then only matched by In-Reply-To when a provider forwards them.
    INBOUND_EMAIL_DOMAIN: str = ""
    # Shared secret for the inbound webhooks: header X-Inbound-Secret (or an HMAC-SHA256 hex X-Signature of the
    # body) on the generic endpoint. Inbound webhooks are refused while it is empty.
    INBOUND_EMAIL_WEBHOOK_SECRET: str | None = None
    # Optional: only accept SES inbound notifications from this SNS topic.
    INBOUND_EMAIL_SNS_TOPIC_ARN: str | None = None
    # Provider send rate for live campaigns (messages per second). SES sandbox default is 1, production ~14.
    EMAIL_RATE_PER_SECOND: float = 14.0

    # SMS goes through Amazon SNS (used only when COMMUNICATION_MODE=live), with the AWS_* credentials
    # below. Delivery receipts are read from SNS delivery status logs in CloudWatch; replies (STOP)
    # arrive from an SNS topic at /api/v1/webhooks/sms/sns. AWS_ACCOUNT_ID skips an STS lookup.
    AWS_ACCOUNT_ID: str | None = None
    SNS_SMS_RECEIPTS_ENABLED: bool = True
    SMS_RATE_PER_SECOND: float = 10.0
    # Calls go through each business's own Exotel, Plivo or Twilio account (services/voice/connections.py); Lead Orbit
    # does the speech with Sarvam (speech-to-text and text-to-speech, services/voice/speech.py) and the AI with
    # OpenRouter. SARVAM_API_KEY is required for live AI calls (dashboard.sarvam.ai > API keys).
    SARVAM_API_KEY: str | None = None
    SARVAM_STT_MODEL: str = "saaras:v4"
    SARVAM_TTS_MODEL: str = "bulbul:v3"
    # How long a pause ends what the person is saying (Sarvam's voice detection).
    SARVAM_STT_SILENCE_MS: int = 600
    # Numbers bought inside Lead Orbit (services/voice/shop.py): Lead Orbit's Vobiz master account creates one
    # sub-account per workspace, runs the customer's KYC (Vobiz-hosted, PAN + Aadhaar/GSTIN via DigiLocker) and buys
    # numbers into it. Vobiz bills the master account; the workspace's wallet pays Lead Orbit. Without the keys, or
    # while calls are simulated, buying is simulated too (made-up numbers, KYC approved at once).
    VOBIZ_AUTH_ID: str | None = None
    VOBIZ_AUTH_TOKEN: str | None = None
    # Each workspace's sub-account logs in as numbers+<random>@this domain (a Lead Orbit mailbox), never as the
    # customer, so a customer can't reset its password and call on Lead Orbit's bill.
    VOBIZ_ACCOUNT_EMAIL_DOMAIN: str = "leadorbit.si"
    # Monthly price of a bought number = Vobiz's monthly fee x this, rounded up to the next 99.
    VOICE_NUMBER_MARKUP: float = 3.0
    # Added per minute (INR) to AI calls on a bought number: the telephony Vobiz charges Lead Orbit (~0.42/min).
    VOICE_NUMBER_MINUTE_INR: float = 1.25
    # Days an unpaid bought number is kept (calls paused) before it is released.
    VOICE_NUMBER_GRACE_DAYS: int = 7
    # Domains bought inside Lead Orbit (services/domains): registered in Lead Orbit's Namecheap account (API access on,
    # this server's IP whitelisted under Profile > Tools > API access), paid from the workspace's wallet. Without the
    # keys, or with DOMAINS_MODE=simulation, buying is simulated outside production (nothing is registered).
    NAMECHEAP_API_USER: str | None = None
    NAMECHEAP_API_KEY: str | None = None
    NAMECHEAP_USERNAME: str | None = None  # defaults to NAMECHEAP_API_USER
    NAMECHEAP_CLIENT_IP: str | None = None  # the whitelisted public IP the API calls come from
    NAMECHEAP_SANDBOX: bool = False
    # Overrides COMMUNICATION_MODE for domains ("" follows it).
    DOMAINS_MODE: Literal["", "simulation", "live"] = ""
    # Price = Namecheap's price x this (cost + 25%), converted from USD to the wallet's currency.
    DOMAIN_MARKUP: float = 1.25
    # Auto-renew this many days before a domain expires; reminders this many days before.
    DOMAIN_RENEW_DAYS_BEFORE: int = 7
    DOMAIN_REMINDER_DAYS: list[int] = [30, 7, 1]
    # Websites built in Lead Orbit (services/sites): each is served at <name>.SITES_BASE_DOMAIN (a wildcard DNS record
    # and certificate, infrastructure/scripts/site-domain.sh) and on a connected domain, which points a CNAME at
    # SITES_TARGET or its A record at SITES_IPS (empty: AGENCY_DOMAIN_IPS, then the target's own A records).
    SITES_BASE_DOMAIN: str = "leadorbit.si"
    SITES_TARGET: str = "sites.leadorbit.si"
    SITES_IPS: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Markets the pricing page lists AI calls as live in (the UAE is off at launch). Simulation works everywhere.
    VOICE_LIVE_COUNTRIES: list[str] = ["IN", "US"]
    # Platform-wide pacing of new calls a second.
    VOICE_CALLS_PER_SECOND: float = 2.0
    # Voice-only override of COMMUNICATION_MODE ("" follows it). VOICE_MODE=live places real calls while
    # email and payments stay in simulation: for trying calls on a development machine.
    VOICE_MODE: Literal["", "simulation", "live"] = ""
    # Development only: let a test call to one country go out from one of your numbers in another (India <-> US).
    # Campaigns never do this. Ignored in production.
    VOICE_TEST_CALLS_ANY_COUNTRY: bool = False
    # Billing. Email is priced per accepted email; SMS per part and voice per minute (see above).
    EMAIL_PRICING: dict = {
        "IN": {"currency": "INR", "per_email": 0.05},
        "US": {"currency": "USD", "per_email": 0.0010},
        # AED rows across the *_PRICING settings are the USD prices x 3.6725, rounded.
        # OWNER: review the AED margins before launch.
        "AE": {"currency": "AED", "per_email": 0.004},
        "default": {"currency": "USD", "per_email": 0.0010},
    }
    # Conversion between a channel's price currency and the wallet currency. Pairs without a direct rate
    # (e.g. INR to AED) are converted through USD. AED is pegged at 3.6725 per USD.
    FX_RATES: dict = {"USD_INR": 83.0, "USD_AED": 3.6725}
    # Credit added once to new wallets while the platform is in simulation mode (not real money).
    TRIAL_CREDIT: dict = {"INR": 1000, "USD": 25, "AED": 90}
    # Live payments: a one-time, non-refundable "Welcome credit" (in INR; USD/AED wallets get it converted with
    # FX_RATES). Only the first organization a verified user owns gets it, once the owner's email is verified.
    # 0 turns it off. Simulation mode keeps TRIAL_CREDIT above instead.
    TRIAL_CREDIT_INR: float = 100
    # Referrals (services/referrals.py): a business shares its link; once the business it brought pays for a first
    # top-up of at least REFERRAL_MIN_TOPUP_INR and doesn't refund it within REFERRAL_HOLD_DAYS, the referrer gets
    # REFERRAL_REWARD_INR and the new business REFERRAL_FRIEND_REWARD_INR as non-refundable wallet credit (amounts
    # in INR, converted for USD/AED wallets). At most REFERRAL_MAX_PER_MONTH rewards per referrer a month (the rest
    # wait for the next month). The new business must sign up within REFERRAL_SIGNUP_DAYS of opening the link and
    # pay within REFERRAL_QUALIFY_DAYS of creating its organization. Off: no links and no new rewards.
    REFERRALS_ENABLED: bool = True
    REFERRAL_REWARD_INR: float = 500
    REFERRAL_FRIEND_REWARD_INR: float = 250
    REFERRAL_MIN_TOPUP_INR: float = 1000
    REFERRAL_HOLD_DAYS: int = 14
    REFERRAL_MAX_PER_MONTH: int = 20
    REFERRAL_SIGNUP_DAYS: int = 30
    REFERRAL_QUALIFY_DAYS: int = 90
    LOW_BALANCE_DEFAULT: dict = {"INR": 500, "USD": 10, "AED": 35}
    # Kill switches for UAE SMS and calls. The rules are built, but both stay off at launch: AWS has paused
    # UAE sender-ID registration, and UAE marketing calls must come from the customer's own licensed number.
    SMS_UAE_ENABLED: bool = False
    # Global SMS switch. SMS is "coming soon" in every market: while False, every SMS write/action endpoint is
    # refused (SMS_COMING_SOON), automation SMS steps can't be added and the engine skips SMS sends.
    SMS_ENABLED: bool = False
    # WhatsApp Business (Meta Cloud API, Lead Orbit as a Meta Tech Provider; services/whatsapp). On, and promoted on
    # the marketing site. A kill switch: set False to show WhatsApp as "coming soon" and refuse every WhatsApp write.
    WHATSAPP_ENABLED: bool = True
    # Agencies (docs/AGENCY_MODEL.md): the Agency plan, client workspaces, client logins and budgets. Off: the plan
    # can't be bought and the Clients pages are hidden; organizations already on it keep working.
    AGENCY_ENABLED: bool = False
    # AI calls (voice campaigns, calling agents, AI receptionist, the workflow call step). Off: the app shows AI calls
    # as "coming soon" and hides them from menus, workflows and the dashboard.
    VOICE_ENABLED: bool = False
    # White label custom domains (services/agency/domains.py): agencies point a CNAME at AGENCY_DOMAIN_TARGET (a name
    # with an A record for this server). A records are accepted too when they match AGENCY_DOMAIN_IPS (comma
    # separated; empty: the target's own A records). Caddy asks /api/v1/public/domains/allowed before issuing a
    # certificate (docs/SERVER_SETUP.md).
    AGENCY_DOMAIN_TARGET: str = "domains.leadorbit.si"
    AGENCY_DOMAIN_IPS: Annotated[list[str], NoDecode] = Field(default_factory=list)
    AGENCY_MAX_DOMAINS: int = 2
    # How verified agency domains get their certificate. "sync": a web server that can't issue certificates on demand
    # (Apache) runs infrastructure/scripts/agency-domain.sh sync from cron, and a domain shows "Live" once that script
    # has set it up. "on_demand": Caddy issues the certificate on the first visit, so a verified domain is live at once.
    AGENCY_DOMAIN_SERVING: Literal["sync", "on_demand"] = "sync"
    # "" follows COMMUNICATION_MODE. live = real messages through Meta (needs the META_* keys below).
    WHATSAPP_MODE: Literal["", "simulation", "live"] = ""
    # Meta app (developers.facebook.com): app id and secret, the Embedded Signup configuration id (Facebook Login
    # for Business), and the token you type into Meta's webhook settings to verify the callback URL.
    META_APP_ID: str | None = None
    META_APP_SECRET: str | None = None
    META_CONFIG_ID: str | None = None
    META_WEBHOOK_VERIFY_TOKEN: str | None = None
    META_GRAPH_VERSION: str = "v23.0"
    # Facebook & Instagram lead ads (services/lead_sources/facebook.py) use the same Meta app. "" follows
    # COMMUNICATION_MODE; live = real Facebook Pages and leads (needs META_APP_ID/SECRET). Optional: a Facebook
    # Login for Business configuration id for the Page connection (otherwise the scopes below are requested).
    LEAD_ADS_MODE: Literal["", "simulation", "live"] = ""
    # Facebook & Instagram lead ads are "coming soon" until the Meta app is approved for leads_retrieval: while
    # False the lead source shows as coming soon, every lead-ads write is refused (LEAD_ADS_COMING_SOON) and the
    # leadgen webhook and the 15-minute poll do nothing.
    LEAD_ADS_ENABLED: bool = False
    META_LEADS_CONFIG_ID: str | None = None
    META_LEADS_SCOPES: str = ("pages_show_list,pages_read_engagement,pages_manage_metadata,pages_manage_ads,"
                              "leads_retrieval,business_management")
    # Messenger & Instagram DMs in the inbox (services/social) use the same Meta app. "" follows COMMUNICATION_MODE;
    # live = real Facebook Pages and Instagram accounts (needs META_APP_ID/SECRET). Optional: a Facebook Login for
    # Business configuration id for this connection (otherwise the scopes below are requested).
    SOCIAL_DMS_MODE: Literal["", "simulation", "live"] = ""
    # Messenger & Instagram DMs are "coming soon" until Meta approves the messaging permissions: while False the
    # inbox leaves them out, every write is refused (SOCIAL_DMS_COMING_SOON) and their webhook events are ignored.
    SOCIAL_DMS_ENABLED: bool = False
    META_DMS_CONFIG_ID: str | None = None
    META_DMS_SCOPES: str = ("pages_show_list,pages_manage_metadata,pages_messaging,pages_read_engagement,"
                            "instagram_basic,instagram_manage_messages,business_management")
    # Lead Orbit's own fee per WhatsApp message (customers pay Meta directly for the message itself). Replies inside
    # the 24-hour customer-service window ("service") are free.
    WHATSAPP_FEE: dict = {
        "INR": {"marketing": 0.10, "utility": 0.02, "authentication": 0.02, "service": 0},
        "USD": {"marketing": 0.002, "utility": 0.0005, "authentication": 0.0005, "service": 0},
        "AED": {"marketing": 0.007, "utility": 0.002, "authentication": 0.002, "service": 0},
    }
    VOICE_UAE_ENABLED: bool = False
    # Opt-out text appended to promotional UAE SMS (English, or Arabic when the message is Arabic).
    SMS_UAE_OPT_OUT_EN: str = "To opt out reply STOP"
    SMS_UAE_OPT_OUT_AR: str = "لإلغاء الاشتراك أرسل STOP"
    # Live wallet top-ups go through Razorpay for every wallet currency (INR; AED and USD as Razorpay international
    # payments, which must be activated on the Razorpay account): hosted payment links, confirmed by a signed
    # webhook or by asking Razorpay when the customer comes back. Stripe is "coming soon": its keys are unused.
    # Payments-only override of COMMUNICATION_MODE ("" follows it): PAYMENTS_MODE=live takes real payments (and
    # turns off free test credit) while calls and campaigns stay simulated.
    PAYMENTS_MODE: Literal["", "simulation", "live"] = ""
    # Which providers customers may pay with (and that have keys). Cashfree only for now; add "razorpay" to offer
    # Razorpay too, e.g. PAYMENT_PROVIDERS=["cashfree","razorpay"]. Stripe is never offered ("coming soon").
    PAYMENT_PROVIDERS: list[Literal["cashfree", "razorpay"]] = ["cashfree"]
    # Cashfree payment links (INR): a second choice next to Razorpay. Keys from Cashfree dashboard → Developers →
    # API keys; CASHFREE_ENV=sandbox uses the test environment. Webhooks are signed with the client secret.
    CASHFREE_CLIENT_ID: str | None = None
    CASHFREE_CLIENT_SECRET: str | None = None
    CASHFREE_ENV: Literal["sandbox", "production"] = "production"
    CASHFREE_API_VERSION: str = "2026-01-01"
    # "orders": standard checkout (Orders API + Cashfree's checkout script), on for every activated account.
    # "links": payment links, which Cashfree enables per account on request (link_creation_api).
    CASHFREE_CHECKOUT: Literal["orders", "links"] = "orders"
    STRIPE_SECRET_KEY: str | None = None
    STRIPE_WEBHOOK_SECRET: str | None = None
    RAZORPAY_KEY_ID: str | None = None
    RAZORPAY_KEY_SECRET: str | None = None
    RAZORPAY_WEBHOOK_SECRET: str | None = None
    # GST tax invoices for wallet top-ups (the platform is the seller). Prices exclude GST: an INR top-up of X
    # is charged X + GST_RATE% and credits X to the wallet. INR top-ups are refused until SELLER_GSTIN and
    # SELLER_STATE_CODE are set. USD (export) invoices are zero-rated under the LUT in SELLER_LUT_NUMBER.
    # False while the business has no GST registration: top-ups are charged exactly the amount credited (no GST)
    # and each payment gets a payment receipt (series PREFIX+R) instead of a tax invoice. SELLER_GSTIN and
    # SELLER_STATE_CODE are then not needed. An unregistered supplier must not charge GST or issue tax invoices.
    GST_REGISTERED: bool = True
    SELLER_LEGAL_NAME: str = "Lead Orbit"
    SELLER_GSTIN: str | None = None
    SELLER_ADDRESS: str = ""
    SELLER_STATE_CODE: str | None = None  # two-digit GST state code, e.g. "29" (Karnataka)
    SELLER_PAN: str | None = None
    SELLER_LUT_NUMBER: str | None = None  # ARN of the Letter of Undertaking for zero-rated exports
    # Shown on the public Contact us page (with SELLER_LEGAL_NAME and SELLER_ADDRESS), e.g. "+91 98xxx xxxxx".
    SUPPORT_PHONE: str | None = None
    INVOICE_SAC_CODE: str = "998431"  # confirm the SAC with your chartered accountant
    GST_RATE: float = 18.0
    # Invoice numbers are PREFIX/YY-YY/NNNNNN, sequential per Indian financial year (GST allows 16 characters).
    INVOICE_NUMBER_PREFIX: str = "SC"
    # Sender domain authentication (DNS checks shown on the senders page and in campaign readiness).
    EMAIL_DNS_CHECKS_ENABLED: bool = True
    EMAIL_SPF_INCLUDE: str = "amazonses.com"  # amazonses.com (SES)
    EMAIL_DKIM_SELECTORS: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["leadorbit"])
    # When set, DKIM is a CNAME from {selector}._domainkey.{domain} to this target ({selector} and {domain}
    # are filled in). When unset, a TXT record with a DKIM key at the selector passes.
    EMAIL_DKIM_CNAME_TARGET: str | None = None
    EMAIL_DNS_TIMEOUT_SECONDS: float = 3.0
    # Monitoring. /api/v1/metrics is disabled unless METRICS_TOKEN is set. Sentry is used if installed and set.
    METRICS_TOKEN: str | None = None
    SENTRY_DSN: str | None = None
    # Release tag for error reports (e.g. a git SHA or version). Defaults to the app version.
    SENTRY_RELEASE: str | None = None
    # Share of requests and jobs traced for performance. Unset: every one in development (to see a trace when
    # testing), 10% elsewhere. 0 turns tracing off.
    SENTRY_TRACES_SAMPLE_RATE: float | None = None
    # Where backups are written (the Docker `backup` service, or scripts/backup_db.py); admin shows the newest one.
    BACKUP_DIR: str | None = None
    # Off-site copies: the worker uploads every finished backup to s3://<BACKUP_S3_BUCKET or S3_BUCKET>/<prefix>
    # (server-side encrypted) and keeps the newest of each of the last N days and weeks there.
    BACKUP_S3_BUCKET: str | None = None
    BACKUP_S3_PREFIX: str = "backups/"
    BACKUP_OFFSITE_KEEP_DAILY: int = 30
    BACKUP_OFFSITE_KEEP_WEEKLY: int = 12
    # A database backup older than this raises an alert and fails /api/v1/health/deep.
    BACKUP_MAX_AGE_HOURS: int = 26
    # The backup service restores the newest backup into a throwaway MySQL server every BACKUP_VERIFY_DAYS (set on
    # the backup service, default 7). A restore test older than this many days raises an alert (0 = never).
    BACKUP_VERIFY_MAX_AGE_DAYS: int = 9
    # Admin > Keys: changing a platform key needs the super admin to have two-factor authentication on (then their
    # password and a fresh code each time). Only turn off on a development machine.
    ADMIN_KEYS_REQUIRE_MFA: bool = True
    # Operations alerts (API crashes, failed background jobs, stalled scheduler, late or failed backups) are
    # emailed to these addresses; empty means every active platform super-admin.
    OPS_ALERTS_ENABLED: bool = True
    OPS_ALERT_EMAILS: list[str] = []
    # The same alert (same kind and place) is emailed at most once per this many minutes.
    OPS_ALERT_THROTTLE_MINUTES: int = 60
    # Background jobs count as stalled when the worker's heartbeat (written every minute) is older than this.
    OPS_HEARTBEAT_STALE_MINUTES: int = 10
    # Simulation-mode test top-ups only; live payments need a payment provider (Phase 8).
    TEST_TOPUP_MAX: dict = {"INR": 100000, "USD": 1000, "AED": 3700}
    # Real (Stripe / Razorpay) top-ups: smallest and largest amount per checkout, in the wallet currency.
    TOPUP_MIN: dict = {"INR": 500, "AED": 50, "USD": 10}
    TOPUP_MAX: dict = {"INR": 500000, "AED": 37000, "USD": 10000}
    # UPI AutoPay (Cashfree on-demand mandate, INR): the largest single debit incl. GST. 15,000 is the UPI limit
    # without the customer entering their PIN; raise it only once Cashfree has enabled higher limits.
    AUTOPAY_MAX_INR: int = 15000
    # Cashfree Subscriptions (UPI AutoPay) is a separate product Cashfree activates per merchant account. Until it is
    # active there ("Profile is inactive"), set AUTOPAY_ENABLED=false to hide AutoPay; top-ups still work.
    AUTOPAY_ENABLED: bool = True
    AUTOPAY_RENEW_DAYS_BEFORE: int = 3  # top up this many days before a Pro renewal the wallet cannot cover
    VOICE_MAX_CONCURRENT_CALLS: int = 10
    # Inbound AI calls (the receptionist): at most this many at once per workspace, and only while the wallet covers
    # VOICE_INBOUND_RESERVE_MINUTES of AI time for every live one (calls are billed when they end).
    VOICE_MAX_INBOUND_CALLS: int = 5
    VOICE_INBOUND_RESERVE_MINUTES: int = 5
    # Older recorded/text-to-speech message calls (no longer launched): price per started minute, kept for their
    # reports. Calls are excluded from plan discounts (NO_DISCOUNT_CHANNELS).
    VOICE_PRICING: dict = {"IN": {"currency": "INR", "per_minute": 4.49}, "US": {"currency": "USD", "per_minute": 0.0209},
                           "AE": {"currency": "AED", "per_minute": 1.27},
                           "default": {"currency": "USD", "per_minute": 0.1232}}
    # AI calls (owner's decision, 23 Dec 2026): the business brings its own number and pays its provider (Exotel,
    # Plivo, Twilio) for the call; Lead Orbit charges per started AI minute for the speech and the AI: ₹4.99 in
    # India (our cost about ₹1.30-2.40), the same in USD/AED elsewhere. Estimates assume AI_CALL_EXPECTED_MINUTES.
    VOICE_AI_PRICING: dict = {"IN": {"currency": "INR", "per_minute": 4.99}, "US": {"currency": "USD", "per_minute": 0.06},
                              "AE": {"currency": "AED", "per_minute": 0.22},
                              "default": {"currency": "USD", "per_minute": 0.06}}
    # Usage channels priced at provider cost + a thin markup: no plan discount applies to them.
    NO_DISCOUNT_CHANNELS: tuple = ("voice",)
    AI_CALL_EXPECTED_MINUTES: int = 2
    # All AI on the platform runs through OpenRouter (OPENROUTER_API_KEY, below). AI calling agents: without a key,
    # test chats and simulated calls use an offline responder. The fast model keeps calls quick and cheap.
    AI_AGENT_MODEL: str = "openai/gpt-6-luna"
    AI_AGENT_EFFORT: str = "low"  # reasoning effort for live turns (latency matters on a phone call); "" = omit
    # Website chatbots (live chat). Each AI reply is metered like the AI Team: the model's token cost x AI_MARKUP,
    # at least `per_reply` (the minimum, by the app's default country), then usage discounts. Human live chat and
    # simulated replies (no OPENROUTER_API_KEY) are free.
    CHAT_AI_MODEL: str = "openai/gpt-6-luna"
    CHAT_AI_EFFORT: str = "low"
    CHAT_AI_PRICING: dict = {
        "IN": {"currency": "INR", "per_reply": 1.0},
        "US": {"currency": "USD", "per_reply": 0.01},
        "AE": {"currency": "AED", "per_reply": 0.05},
        "default": {"currency": "USD", "per_reply": 0.01},
    }
    # Knowledge up to this size goes whole into the (cached) system prompt; above it, the best chunks are
    # retrieved per question with MariaDB FULLTEXT search.
    CHAT_KNOWLEDGE_INLINE_CHARS: int = 150_000
    CHAT_KNOWLEDGE_MAX_CHARS: int = 2_000_000  # per bot, all sources
    # Meaning search (RAG): knowledge chunks are embedded through OpenRouter and searched by meaning as well as
    # by keywords (hybrid). bge-m3 is multilingual (English, Hindi, Arabic, Tamil, Telugu...) and very cheap.
    # Leave EMBEDDING_MODEL empty to use keyword search only.
    EMBEDDING_MODEL: str = "baai/bge-m3"
    # Voice agents linked to a chatbot's training: up to this many characters go whole into the call prompt;
    # larger training is searched on every turn of the call (calls need short prompts for fast replies).
    VOICE_KNOWLEDGE_INLINE_CHARS: int = 20_000
    CHAT_FETCH_MAX_BYTES: int = 3_000_000
    CHAT_CRAWL_MAX_PAGES: int = 25
    CHAT_UPLOAD_MAX_BYTES: int = 10_000_000
    # Prospecting (find companies, read their public websites, decision makers, business emails and phones) with
    # free and open sources only: OpenStreetMap (Overpass + Nominatim), GeoNames, Wikidata, an optional local
    # Overture Maps places extract, and our own polite crawler. No paid APIs. Sample data (clearly labelled)
    # unless PROSPECTS_LIVE is on. See docs/SERVER_SETUP.md "Prospects".
    PROSPECTS_LIVE: bool = False
    # Public OSM services by default; point these at self-hosted instances for larger workloads. The public
    # Nominatim allows at most 1 request a second and no bulk geocoding (we only geocode search locations).
    PROSPECT_NOMINATIM_URL: str = "https://nominatim.openstreetmap.org"
    PROSPECT_NOMINATIM_MIN_INTERVAL_SECONDS: float = 1.1
    # Public Overpass mirrors, tried in turn (any of them can be down for hours; Dec 2026: only maps.mail.ru answered).
    PROSPECT_OVERPASS_URLS: list[str] = ["https://overpass-api.de/api/interpreter",
                                         "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
                                         "https://overpass.private.coffee/api/interpreter",
                                         "https://overpass.kumi.systems/api/interpreter"]
    PROSPECT_OVERPASS_TIMEOUT_SECONDS: int = 60  # the [timeout:] of each query; HTTP waits a little longer
    PROSPECT_OVERPASS_MAX_RESULTS: int = 400
    # GeoNames (CC BY 4.0): free account at geonames.org, then enable "free web services" on the account page.
    # Free limits: 10,000 credits a day and 1,000 an hour. Empty = GeoNames is not used.
    PROSPECT_GEONAMES_USERNAME: str | None = None
    PROSPECT_GEONAMES_URL: str = "https://secure.geonames.org"
    PROSPECT_GEONAMES_HOURLY_LIMIT: int = 900
    # Wikidata (CC0): larger companies with official website, industry, HQ and employee count.
    PROSPECT_WIKIDATA_ENABLED: bool = True
    PROSPECT_WIKIDATA_SPARQL_URL: str = "https://query.wikidata.org/sparql"
    PROSPECT_WIKIDATA_TIMEOUT_SECONDS: float = 45.0
    # The crawler identifies itself as "LeadOrbitBot/1.0 (+<PROSPECT_BOT_INFO_URL or FRONTEND_URL>; <email>)".
    PROSPECT_BOT_INFO_URL: str | None = None
    PROSPECT_BOT_CONTACT_EMAIL: str | None = None  # an operations mailbox site owners can write to
    PROSPECT_FETCH_TIMEOUT_SECONDS: float = 8.0
    PROSPECT_CRAWL_MAX_PAGES: int = 12  # per website: home, contact, about, team, careers, sitemap equivalents
    PROSPECT_CRAWL_MAX_BYTES: int = 1_500_000  # per page
    PROSPECT_CRAWL_MIN_DELAY_SECONDS: float = 1.0  # between pages of one site (robots.txt Crawl-delay wins if longer)
    PROSPECT_CRAWL_SITE_BUDGET_SECONDS: float = 120.0  # time spent on one website; a long Crawl-delay = fewer pages
    PROSPECT_CRAWL_GLOBAL_RPS: float = 3.0  # page requests a second per worker process, all sites together
    # Optional JS rendering with Playwright, only for pages whose HTML is clearly an empty JavaScript shell.
    # Needs the `playwright` package and Chromium (see docs/SERVER_SETUP.md); never required.
    PROSPECT_RENDER_JS: bool = False
    PROSPECT_DISPOSABLE_DOMAINS_FILE: str | None = None  # optional bigger list, one domain per line
    PROSPECT_DNS_CACHE_DAYS: int = 7
    PROSPECT_RESEARCH_BATCH: int = 10  # companies researched per tick
    # Charged from the wallet per new company found and researched (usage discounts apply): every data source is
    # free, this pays for the crawling infrastructure. Email checks are free (DNS only). Sample runs are free.
    PROSPECT_PRICING: dict = {
        "company": {"INR": 0.15, "AED": 0.008, "USD": 0.002},
    }
    # Outreach (cold email to prospects): sent ONLY from the customer's own mailboxes over SMTP (app password),
    # replies and bounces read over IMAP; never through the shared sending. No per-email charge.
    OUTREACH_DEFAULT_DAILY_CAP: int = 30
    OUTREACH_MAX_DAILY_CAP: int = 100  # per mailbox, in any 24 hours
    OUTREACH_WARMUP_START: int = 10  # warm-up: emails on the first day, then +OUTREACH_WARMUP_STEP a day up to the cap
    OUTREACH_WARMUP_STEP: int = 5
    OUTREACH_MIN_DELAY_SECONDS: int = 60  # the lowest spacing a mailbox may be set to between two sends
    OUTREACH_MAX_DELAY_SECONDS: int = 1800
    OUTREACH_BOUNCE_PAUSE_RATE: float = 0.05  # pause a mailbox above this bounce rate over its last 50 sends
    OUTREACH_OOO_DELAY_DAYS: int = 3  # an out-of-office reply pushes the next step back this many days
    OUTREACH_NETWORK_TIMEOUT_SECONDS: float = 20.0
    OUTREACH_SEND_BATCH: int = 50  # enrollments considered per tick
    OUTREACH_DNC_DOMAIN_ON_DOMAIN_BOUNCE: bool = True  # "domain not found" bounces put the whole domain on DNC
    # "Sign in with Microsoft" mailboxes (Microsoft Graph, delegated OAuth 2.0; Azure app registration, see
    # docs/SERVER_SETUP.md). Redirect URI: BACKEND_PUBLIC_URL + /api/v1/integrations/outreach/microsoft/oauth/callback.
    # "Sign in with Google" mailboxes reuse GOOGLE_OAUTH_CLIENT_ID/SECRET (send-only, gmail.send) with the redirect URI
    # BACKEND_PUBLIC_URL + /api/v1/integrations/outreach/google/oauth/callback.
    MICROSOFT_OAUTH_CLIENT_ID: str | None = None
    MICROSOFT_OAUTH_CLIENT_SECRET: str | None = None
    MICROSOFT_OAUTH_TENANT: str = "common"  # common = work/school and personal accounts
    # The same Microsoft app also syncs booking hosts' Outlook calendars (Calendars.ReadWrite; redirect URI
    # BACKEND_PUBLIC_URL + /api/v1/integrations/microsoft-calendar/oauth/callback).
    # Zoom meetings for bookings: a user-managed OAuth app on marketplace.zoom.us (scope meeting:write:meeting and
    # user:read:user; redirect URI BACKEND_PUBLIC_URL + /api/v1/integrations/zoom/oauth/callback). Empty hides Zoom.
    ZOOM_CLIENT_ID: str | None = None
    # Lead Orbit Meet relay (Cloudflare Realtime TURN, $0.05/GB, only for calls that can't connect directly):
    # Cloudflare dashboard > Realtime > TURN Server > create a key: its id and API token. Empty = STUN only.
    CLOUDFLARE_TURN_KEY_ID: str | None = None
    CLOUDFLARE_TURN_API_TOKEN: str | None = None
    # Lead Orbit Meet recordings and AI notes: audio is deleted after this many days (transcripts and notes stay).
    # Transcription runs through OpenRouter's speech-to-text endpoint; its cost per audio minute feeds the wallet
    # charge (cost x AI_MARKUP like every AI feature). Check the model's current price on openrouter.ai.
    MEET_RECORDING_RETENTION_DAYS: int = 30
    MEET_TRANSCRIBE_MODEL: str = "openai/gpt-4o-mini-transcribe"
    MEET_TRANSCRIBE_USD_PER_MINUTE: float = 0.003
    ZOOM_CLIENT_SECRET: str | None = None
    OUTREACH_OAUTH_TIMEOUT_SECONDS: float = 20.0
    OUTREACH_GRAPH_POLL_LIMIT: int = 100  # inbox messages read per mailbox per poll
    # AI: OpenRouter is the platform's only AI provider (one key for the AI Team, the website chatbot and AI calling
    # agents; the Responses API at AI_BASE_URL). Model settings are OpenRouter model ids. Without OPENROUTER_API_KEY
    # everything works in a deterministic, clearly labelled simulation mode. Fair-use daily limits: billing/plans.py.
    OPENROUTER_API_KEY: str | None = None
    AI_BASE_URL: str = "https://openrouter.ai/api/v1"
    AI_MODEL: str = "openai/gpt-6.2-astra"  # the smart model: building workflows/agents, long multi-step work
    AI_MODEL_FAST: str | None = "openai/gpt-6-luna"  # the default for ordinary turns and classify/extract steps
    AI_TIMEOUT_SECONDS: float = 60.0
    AI_AGENT_MAX_STEPS: int = 8
    # Metered AI Team billing: provider cost from the tokens each call used (USD per 1M tokens; cached input is
    # billed at the cached rate), times AI_MARKUP, at least AI_MIN_CHARGE per assistant message / agent run /
    # workflow AI step, converted to the wallet currency, then the plan's usage discount (Pro: 20% off).
    # Unknown models are priced like the most expensive one listed.
    AI_PRICING: dict = {  # OpenRouter list prices, USD per 1M tokens
        "openai/gpt-6.2-astra": {"input": 8.00, "cached": 0.40, "output": 40.00},
        "openai/gpt-6-luna": {"input": 0.10, "cached": 0.01, "output": 0.50},
    }
    AI_MARKUP: float = 3.0
    AI_MIN_CHARGE: dict = {"INR": 1.0, "AED": 0.05, "USD": 0.01}
    # Typical charges shown on pricing pages (a simple question on the fast model; a typical agent run).
    AI_TYPICAL_CHARGE: dict = {"assistant_message": {"INR": 3.0, "AED": 0.15, "USD": 0.04},
                               "agent_run": {"INR": 10.0, "AED": 0.45, "USD": 0.12}}
    AI_AGENT_RUN_TIMEOUT_SECONDS: int = 120
    # Slack app ("Add to Slack", OAuth v2). Without SLACK_CLIENT_ID/SECRET a simulated Slack connection logs
    # messages to /dev/slack instead. The signing secret verifies interactivity requests (Approve / Reject).
    SLACK_CLIENT_ID: str | None = None
    SLACK_CLIENT_SECRET: str | None = None
    SLACK_SIGNING_SECRET: str | None = None
    # Google Calendar sync for booking pages (each host connects their own Google account; OAuth 2.0 web client).
    # Without both values the feature is hidden. Redirect URI to register in Google Cloud:
    # <BACKEND_PUBLIC_URL>/api/v1/integrations/google-calendar/oauth/callback (docs/SERVER_SETUP.md).
    GOOGLE_OAUTH_CLIENT_ID: str | None = None
    GOOGLE_OAUTH_CLIENT_SECRET: str | None = None
    # "Continue with Google" for Lead Orbit accounts (same OAuth client; scopes openid email profile). Register the
    # redirect URI <BACKEND_PUBLIC_URL>/api/v1/auth/google/callback. Set false to hide the button.
    GOOGLE_SIGN_IN_ENABLED: bool = True
    # How long a host's Google busy times are reused before asking Google again (seconds).
    CALENDAR_BUSY_CACHE_SECONDS: int = 180
    GOOGLE_API_TIMEOUT_SECONDS: float = 8.0
    # Days a released number rests before it goes back to the pool, and the grace period for unpaid rent.
    NUMBER_QUARANTINE_DAYS: int = 7
    NUMBER_RENEWAL_GRACE_DAYS: int = 7
    # Price per SMS segment by country and category; platform admins will manage this in Phase 8.
    # AE: the international USD 0.08 rate x 3.6725 (UAE termination costs far more than US 10DLC).
    # OWNER: review the AED margins before launch.
    SMS_PRICING: dict = {
        "IN": {"currency": "INR", "promotional": 0.25, "transactional": 0.20, "service": 0.20},
        "US": {"currency": "USD", "promotional": 0.0110, "transactional": 0.0110, "service": 0.0110},
        "AE": {"currency": "AED", "promotional": 0.29, "transactional": 0.29, "service": 0.29},
        "default": {"currency": "USD", "promotional": 0.08, "transactional": 0.08, "service": 0.08},
    }
    AWS_REGION: str = "ap-south-1"
    AWS_ACCESS_KEY_ID: str | None = None
    AWS_SECRET_ACCESS_KEY: str | None = None

    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    LOCAL_STORAGE_PATH: str = "./var/storage"
    S3_BUCKET: str | None = None
    S3_ENDPOINT_URL: str | None = None

    SIMULATION_MAILBOX_PATH: str = "./var/mailbox"
    DEV_MAILBOX_ENABLED: bool = True

    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_AUTH_PER_MINUTE: int = 20
    RATE_LIMIT_REGISTER_PER_MINUTE: int = 10
    # Public REST API (API keys, /api/public/v1): requests per key per minute.
    PUBLIC_API_RATE_LIMIT_PER_MINUTE: int = 120
    # The Claude connector (/mcp): hosts an OAuth client may send people back to, besides http on localhost (Claude
    # Code, desktop clients). Anything else is refused at registration, so a look-alike app can't phish a consent.
    CONNECTOR_REDIRECT_HOSTS: list[str] = ["claude.ai", "claude.com"]
    # Other names this server answers to (an older domain that still serves the app), besides the hosts of
    # BACKEND_PUBLIC_URL and FRONTEND_URL: accepted as the connector's Origin and as its RFC 8707 resource.
    CONNECTOR_EXTRA_HOSTS: list[str] = ["lead.vashynova.tech"]
    # Outbound webhooks: per-attempt timeout, and how many failed attempts in a row turn an endpoint off.
    WEBHOOK_TIMEOUT_SECONDS: float = 10.0
    WEBHOOK_DISABLE_AFTER_FAILURES: int = 25
    # IndiaMART Pull API (lead sources with a Lead Manager CRM key). IndiaMART allows one call per key every
    # 5 minutes (more than 5 calls a minute blocks the key for 15 minutes); intervals below 5 are raised to 5.
    INDIAMART_PULL_URL: str = "https://mapi.indiamart.com/wservce/crm/crmListing/v2/"
    INDIAMART_PULL_INTERVAL_MINUTES: int = 10
    INDIAMART_PULL_OVERLAP_MINUTES: int = 15  # each window re-reads this much before the cursor (late leads)
    INDIAMART_PULL_RATE_LIMIT_BACKOFF_MINUTES: int = 15
    INDIAMART_PULL_PAUSE_AFTER_AUTH_FAILURES: int = 3
    INDIAMART_PULL_TIMEOUT_SECONDS: float = 20.0
    INDIAMART_PULL_BATCH: int = 50  # sources pulled per beat tick
    # Cloudflare Turnstile for lead forms (optional; forms opt in once both keys are set).
    TURNSTILE_SITE_KEY: str | None = None
    TURNSTILE_SECRET_KEY: str | None = None

    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = False

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json

                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("EMAIL_DKIM_SELECTORS", "AGENCY_DOMAIN_IPS", "SITES_IPS", mode="before")
    @classmethod
    def _split_selectors(cls, v):
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @model_validator(mode="after")
    def _production_guards(self):
        if self.ENVIRONMENT == "production":
            if self.SECRET_KEY == _INSECURE_DEFAULT or len(self.SECRET_KEY) < 32:
                raise ValueError("SECRET_KEY must be set to a strong value in production")
            if self.ENCRYPTION_KEY == _INSECURE_DEFAULT:
                raise ValueError("ENCRYPTION_KEY must be set in production")
            if self.DEV_MAILBOX_ENABLED:
                raise ValueError("DEV_MAILBOX_ENABLED must be false in production")
            if not self.COOKIE_SECURE:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @property
    def website_url(self) -> str:
        return (self.WEBSITE_URL or self.FRONTEND_URL).rstrip("/")

    @property
    def system_email_live(self) -> bool:
        """Platform emails really leave (verification codes, resets, invitations, invoices)."""
        return (self.SYSTEM_EMAIL_MODE or self.COMMUNICATION_MODE) == "live" and self.SYSTEM_EMAIL_PROVIDER != "simulation"

    @property
    def payments_live(self) -> bool:
        """Real money: wallet top-ups through Razorpay, and no free test or trial credit."""
        return (self.PAYMENTS_MODE or self.COMMUNICATION_MODE) == "live"

    @property
    def whatsapp_live(self) -> bool:
        """Real WhatsApp messages through Meta rather than simulated ones."""
        return (self.WHATSAPP_MODE or self.COMMUNICATION_MODE) == "live" and bool(self.META_APP_ID and self.META_APP_SECRET)

    @property
    def lead_ads_live(self) -> bool:
        """Real Facebook Pages and lead ads through Meta rather than a test Page."""
        return (self.LEAD_ADS_MODE or self.COMMUNICATION_MODE) == "live" and bool(self.META_APP_ID and self.META_APP_SECRET)

    @property
    def social_dms_live(self) -> bool:
        """Real Messenger and Instagram messages through Meta rather than a test Page."""
        return (self.SOCIAL_DMS_MODE or self.COMMUNICATION_MODE) == "live" and bool(self.META_APP_ID and self.META_APP_SECRET)

    @property
    def voice_live(self) -> bool:
        """Real phone calls (through the business's own provider account) rather than simulated ones."""
        return (self.VOICE_MODE or self.COMMUNICATION_MODE) == "live"

    @property
    def vobiz_live(self) -> bool:
        """Real number purchases and KYC through Lead Orbit's Vobiz account."""
        return self.voice_live and bool(self.VOBIZ_AUTH_ID and self.VOBIZ_AUTH_TOKEN)

    @property
    def domains_live(self) -> bool:
        """Real domain registrations through Lead Orbit's Namecheap account. Production has no simulation, so there
        the keys are enough (unless DOMAINS_MODE=simulation); elsewhere it follows COMMUNICATION_MODE."""
        default = "live" if self.ENVIRONMENT == "production" else self.COMMUNICATION_MODE
        return (self.DOMAINS_MODE or default) == "live" and not self.domains_missing

    @property
    def domains_missing(self) -> list[str]:
        """Namecheap settings still to fill in (names only, never values)."""
        return [n for n in ("NAMECHEAP_API_USER", "NAMECHEAP_API_KEY", "NAMECHEAP_CLIENT_IP") if not getattr(self, n)]

    @property
    def dev_mailbox_active(self) -> bool:
        return (
            self.DEV_MAILBOX_ENABLED
            and self.ENVIRONMENT != "production"
            and not self.system_email_live
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
