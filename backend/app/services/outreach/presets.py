"""Mailbox provider presets (server names, ports, TLS) and plain-language explanations of connection errors."""

PRESETS: dict[str, dict] = {
    "gmail": {
        "label": "Gmail / Google Workspace",
        "smtp_host": "smtp.gmail.com", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imap.gmail.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Turn on 2-Step Verification for the Google account, then go to Google Account → Security → "
                "App passwords, create one for “Lead Orbit” and paste the 16-character password here (not your "
                "normal password). In Google Workspace your admin must allow app passwords. IMAP is on by default.",
    },
    "zoho_in": {
        "label": "Zoho Mail (zoho.in)",
        "smtp_host": "smtppro.zoho.in", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imappro.zoho.in", "imap_port": 993, "imap_security": "ssl",
        "help": "In Zoho Mail turn on IMAP access (Settings → Mail Accounts → IMAP), then create an app password "
                "under My Account → Security → App passwords. Personal (non-domain) Zoho accounts use "
                "smtp.zoho.in and imap.zoho.in instead.",
    },
    "zoho_com": {
        "label": "Zoho Mail (zoho.com)",
        "smtp_host": "smtppro.zoho.com", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imappro.zoho.com", "imap_port": 993, "imap_security": "ssl",
        "help": "In Zoho Mail turn on IMAP access (Settings → Mail Accounts → IMAP), then create an app password "
                "under My Account → Security → App passwords. Personal (non-domain) Zoho accounts use "
                "smtp.zoho.com and imap.zoho.com instead.",
    },
    "outlook": {
        "label": "Outlook / Microsoft 365",
        "smtp_host": "smtp.office365.com", "smtp_port": 587, "smtp_security": "starttls",
        "imap_host": "outlook.office365.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Your Microsoft 365 admin must turn on Authenticated SMTP for this mailbox (Microsoft 365 admin "
                "center → Users → the user → Mail → Manage email apps → Authenticated SMTP). If the account uses "
                "multi-factor sign-in, create an app password. Some tenants block password sign-in for SMTP "
                "entirely; Microsoft sign-in (OAuth) is coming later.",
    },
    "hostinger": {
        "label": "Hostinger",
        "smtp_host": "smtp.hostinger.com", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imap.hostinger.com", "imap_port": 993, "imap_security": "ssl",
        "help": "Use the mailbox's own password from hPanel → Emails → Email accounts.",
    },
    "godaddy": {
        "label": "GoDaddy (Professional Email)",
        "smtp_host": "smtpout.secureserver.net", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "imap.secureserver.net", "imap_port": 993, "imap_security": "ssl",
        "help": "Use the email account's password. If your GoDaddy email is Microsoft 365, choose "
                "Outlook / Microsoft 365 instead.",
    },
    "custom": {
        "label": "Other (custom SMTP / IMAP)",
        "smtp_host": "", "smtp_port": 465, "smtp_security": "ssl",
        "imap_host": "", "imap_port": 993, "imap_security": "ssl",
        "help": "Find the SMTP and IMAP server names in your email host's help pages. Port 465 uses SSL, port 587 "
                "uses STARTTLS; IMAP is usually 993 with SSL.",
    },
}

APP_PASSWORD_HINT = {
    "gmail": "Gmail needs an app password: turn on 2-Step Verification, then Google Account → Security → App "
             "passwords.",
    "zoho_in": "Zoho needs an app password when two-factor sign-in is on: My Account → Security → App passwords.",
    "zoho_com": "Zoho needs an app password when two-factor sign-in is on: My Account → Security → App passwords.",
    "outlook": "If the account uses multi-factor sign-in, use an app password.",
}


NO_INBOUND = ("Reply tracking for Gmail needs the platform's inbound email domain. Ask your Lead Orbit admin, or "
              "connect this Gmail with an app password instead.")


def _explain_oauth(kind: str, auth_type: str, protocol: str) -> str | None:
    who = "Microsoft" if auth_type == "microsoft" else "Google"
    what = "Sending" if protocol == "smtp" else "Reading replies"
    if kind == "revoked":
        return (f"Reconnect your {who} mailbox: Lead Orbit's access was removed or has expired (a changed password, "
                "a security policy or the app was removed from the account).")
    if kind == "consent":
        return ("Your organisation requires an administrator to approve Lead Orbit. Ask your IT admin to approve it "
                "once (they can use the admin approval link on the Mailboxes page), then sign in again.")
    if kind == "scope":
        return (f"{what} isn't allowed: a permission wasn't granted when you signed in. Reconnect and allow every "
                "permission Lead Orbit asks for.")
    if kind == "limit":
        return f"{who} is limiting how fast this mailbox can send right now. Lead Orbit tries again later."
    if kind in ("auth", "expired_token"):
        return f"{who} refused Lead Orbit's access to this mailbox. Reconnect it."
    if kind == "auth_disabled":
        return (f"This {who} account can't send or read mail through the API (for example the mailbox has no "
                "licence or the service is turned off). Ask your email admin.")
    if kind == "sender":
        return f"{who} refused to send as this address. The From address must be the account you signed in with."
    if kind == "connect":
        return f"Couldn't reach {who}. Lead Orbit tries again later."
    if kind == "no_inbound":
        return NO_INBOUND
    return None


def explain(kind: str, provider: str, protocol: str, auth_type: str | None = None) -> str:
    """A message a person can act on, for a TransportError kind."""
    if auth_type in ("microsoft", "google"):
        text = _explain_oauth(kind, auth_type, protocol)
        if text:
            return text
    if kind == "no_inbound":
        return NO_INBOUND
    if kind in ("revoked", "consent", "scope", "limit"):
        return _explain_oauth(kind, "microsoft" if provider == "outlook" else "google", protocol) or ""
    proto = protocol.upper()
    hint = APP_PASSWORD_HINT.get(provider, "If your provider uses two-step sign-in, create an app password.")
    if kind == "app_password":
        return f"{proto} sign-in needs an app password, not your normal password. {hint}"
    if kind == "auth":
        return f"{proto} sign-in failed: the username or password is wrong. {hint}"
    if kind == "auth_disabled":
        if provider == "outlook":
            return ("SMTP sign-in (SMTP AUTH) is turned off for this Microsoft 365 mailbox. Ask your admin to turn "
                    "on Authenticated SMTP: Microsoft 365 admin center → Users → the user → Mail → Manage email "
                    "apps.")
        return f"The server doesn't allow {proto} sign-in for this mailbox. Ask your email admin to enable it."
    if kind == "imap_disabled":
        return "IMAP access is turned off for this mailbox. Turn it on in your email settings so replies can be read."
    if kind == "tls":
        return (f"Secure connection to the {proto} server failed. Check the port and security: 465 uses SSL, 587 "
                "uses STARTTLS (IMAP: 993 SSL).")
    if kind == "blocked":
        return f"The {proto} server isn't on the public internet."
    if kind == "connect":
        return f"Couldn't reach the {proto} server. Check the server name and port."
    if kind == "sender":
        return "The server refused the From address. Use the mailbox's own address."
    return f"The {proto} server returned an error."
