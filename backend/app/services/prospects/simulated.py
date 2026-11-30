"""Offline websites for simulated companies (*.example): a home page and a team page, varied by company so the
research pipeline (people, emails, technology, ads, booking, hiring) is exercised without any network access."""
import hashlib

_PEOPLE = [("Priya Nair", "Founder & CEO"), ("Arjun Mehta", "Managing Director"), ("Sara Khan", "Co-Founder"),
           ("David Miller", "Owner"), ("Fatima Al Mansoori", "Chief Executive Officer"),
           ("Rohan Gupta", "Head of Marketing"), ("Emily Carter", "Operations Manager"), ("Vikram Rao", "Director")]


def _n(domain: str) -> int:
    return int(hashlib.sha256(domain.encode()).hexdigest()[:6], 16)


def page(url: str) -> tuple[str, str] | None:
    """(final url, html) for a simulated site, or None for an unknown path."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    domain = (parts.hostname or "").removeprefix("www.")
    if not domain.endswith(".example"):
        return None
    n = _n(domain)
    name = domain.split("-")[0].title()
    path = parts.path.rstrip("/") or "/"
    owner, second = _PEOPLE[n % len(_PEOPLE)], _PEOPLE[(n // 7) % len(_PEOPLE)]
    first, last = owner[0].split()[0].lower(), owner[0].split()[-1].lower()
    tech = ['<script src="https://example.com/wp-content/themes/x.js"></script>' if n % 3 == 0 else
            '<script src="https://cdn.shopify.com/s/x.js"></script>' if n % 3 == 1 else ""]
    if n % 2 == 0:
        tech.append("<script>gtag('config', 'AW-1234567890');</script>")
    if n % 4 == 1:
        tech.append('<script src="https://connect.facebook.net/en_US/fbevents.js"></script>')
    if n % 5 == 2:
        tech.append('<a href="https://calendly.com/x/30min">Book a call</a>')
    jobs = f'<a href="https://boards.greenhouse.io/{name.lower()}sim">Careers</a>' if n % 3 != 2 else \
        '<a href="/contact">Contact</a>'
    published = f"{first}.{last}@{domain}" if n % 4 != 3 else f"{first}@{domain}"
    if path == "/":
        return url, f"""<html><head><title>{name} | Home</title>
<meta name="description" content="{name} helps local customers with trusted, friendly service since {2005 + n % 15}.">
{''.join(tech)}</head><body><nav><a href="/about-us">About us</a> <a href="/team">Our Team</a> {jobs}</nav>
<h1>Welcome to {name}</h1><p>Write to us at <a href="mailto:info@{domain}">info@{domain}</a>.</p>
<footer>© {name}. Website by Pixel Agency</footer></body></html>"""
    if path in ("/team", "/about-us"):
        return url, f"""<html><head><title>{name} team</title></head><body><h1>Meet the team</h1>
<div class="card"><h3>{owner[0]}</h3><p>{owner[1]}</p></div>
<div class="card"><h3>{second[0]}</h3><p>{second[1]}</p></div>
<blockquote>"Great service!" said a happy customer.</blockquote>
<p>Reach {owner[0].split()[0]} directly: {published}</p></body></html>"""
    return None


def ats(provider: str, slug: str) -> dict | list | None:
    if not slug.endswith("sim"):
        return None
    roles = ["Sales Development Representative", "Marketing Manager", "Senior Accountant"]
    if provider == "greenhouse":
        return {"jobs": [{"title": t} for t in roles[: 1 + len(slug) % 3]]}
    return None
