"""Starting points for a new site: pages of blocks (Puck JSON) with sample text the business replaces. `{name}` is the
site's name. A lead form block takes the workspace's first published form when there is one."""
import copy
import uuid

IMG = {
    "team": "https://images.unsplash.com/photo-1522071820081-009f0129c71c?w=1600&q=80",
    "office": "https://images.unsplash.com/photo-1497366216548-37526070297c?w=1600&q=80",
    "restaurant": "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?w=1600&q=80",
    "food": "https://images.unsplash.com/photo-1504674900247-0877df9cc836?w=1600&q=80",
    "coach": "https://images.unsplash.com/photo-1552581234-26160f608093?w=1600&q=80",
    "desk": "https://images.unsplash.com/photo-1499750310107-5fef28a66643?w=1600&q=80",
}


def _b(type_: str, **props) -> dict:
    return {"type": type_, "props": {"id": f"{type_}-{uuid.uuid4().hex[:12]}", **props}}


def _contact(name: str) -> list[dict]:
    return [
        _b("Heading", eyebrow="Contact", text="Let's talk", subtitle="Tell us what you need and we'll get back to "
           "you within one working day.", align="center", background="light"),
        _b("LeadForm", title="", subtitle="", formId="", background="soft"),
        _b("Faq", title="Questions people ask", subtitle="", background="light", items=[
            {"question": "How quickly do you reply?", "answer": "Usually the same day, always within one working day."},
            {"question": "Where are you based?", "answer": "Add your address or service area here."}]),
    ]


TEMPLATES: dict[str, dict] = {
    "business": {
        "label": "Services business",
        "description": "For agencies, clinics, consultants and local services.",
        "theme": {"primary": "#4f46e5", "font": "inter", "radius": "soft"},
        "pages": lambda name: [
            ("Home", "", [
                _b("Hero", eyebrow="Trusted by 500+ customers", title=f"{name}: the partner that gets it done",
                   subtitle="Describe in one sentence what you do and who you do it for. Keep it short and clear.",
                   primaryLabel="Get a free quote", primaryLink="/contact", secondaryLabel="Our services",
                   secondaryLink="/services", image=IMG["team"], layout="split", background="light"),
                _b("Stats", background="soft", items=[{"value": "10+", "label": "Years of experience"},
                                                       {"value": "500+", "label": "Happy customers"},
                                                       {"value": "4.9★", "label": "Average rating"},
                                                       {"value": "24h", "label": "Reply time"}]),
                _b("Features", eyebrow="What we do", title="Everything you need, under one roof",
                   subtitle="Three to six things you are great at.", columns="3", background="light", items=[
                       {"icon": "⚡", "title": "Fast turnaround", "text": "Explain the benefit in a sentence or two."},
                       {"icon": "🎯", "title": "Done right", "text": "Explain the benefit in a sentence or two."},
                       {"icon": "🤝", "title": "Real support", "text": "Explain the benefit in a sentence or two."}]),
                _b("Testimonials", title="What our customers say", subtitle="", background="soft", items=[
                    {"quote": "They understood exactly what we needed and delivered ahead of time.",
                     "name": "Priya Sharma", "role": "Founder, Bloom Studio"},
                    {"quote": "Professional, friendly and great value. We'll be back.", "name": "Rahul Mehta",
                     "role": "Director, Mehta Traders"},
                    {"quote": "The best decision we made this year.", "name": "Ananya Iyer", "role": "Owner, Café Aroma"}]),
                _b("Cta", title="Ready to get started?", text="Tell us about your project. It takes a minute.",
                   buttonLabel="Contact us", buttonLink="/contact", background="brand"),
            ]),
            ("Services", "services", [
                _b("Heading", eyebrow="Services", text="How we can help", subtitle="A short line about your services.",
                   align="center", background="soft"),
                _b("Features", title="", subtitle="", columns="2", background="light", items=[
                    {"icon": "📈", "title": "Service one", "text": "What it is, who it's for and the result they get."},
                    {"icon": "🛠️", "title": "Service two", "text": "What it is, who it's for and the result they get."},
                    {"icon": "💡", "title": "Service three", "text": "What it is, who it's for and the result they get."},
                    {"icon": "🔒", "title": "Service four", "text": "What it is, who it's for and the result they get."}]),
                _b("Pricing", title="Simple pricing", subtitle="No surprises.", background="soft", plans=[
                    {"name": "Starter", "price": "₹4,999", "period": "/month", "description": "For getting going",
                     "features": "Feature one\nFeature two\nFeature three", "buttonLabel": "Choose Starter",
                     "buttonLink": "/contact", "featured": "no"},
                    {"name": "Growth", "price": "₹9,999", "period": "/month", "description": "Most businesses pick this",
                     "features": "Everything in Starter\nFeature four\nFeature five", "buttonLabel": "Choose Growth",
                     "buttonLink": "/contact", "featured": "yes"},
                    {"name": "Premium", "price": "Let's talk", "period": "", "description": "For larger teams",
                     "features": "Everything in Growth\nDedicated manager", "buttonLabel": "Contact us",
                     "buttonLink": "/contact", "featured": "no"}]),
            ]),
            ("About", "about", [
                _b("Hero", eyebrow="About us", title=f"The story behind {name}", subtitle="Who you are, why you started "
                   "and what you care about.", image=IMG["office"], layout="split", background="light"),
                _b("Text", title="Our mission", text="Write two or three short paragraphs about your mission.\n\nPeople "
                   "buy from people: say who is behind the business.", align="left", background="light"),
            ]),
            ("Contact", "contact", _contact(name)),
        ],
    },
    "restaurant": {
        "label": "Restaurant & café",
        "description": "Menu highlights, opening hours and table bookings.",
        "theme": {"primary": "#b45309", "font": "dm-sans", "heading_font": "playfair", "radius": "soft"},
        "pages": lambda name: [
            ("Home", "", [
                _b("Hero", eyebrow="Open every day", title=f"Welcome to {name}",
                   subtitle="Fresh food, good coffee and a warm welcome. Describe your place in one line.",
                   primaryLabel="Book a table", primaryLink="/contact", secondaryLabel="See the menu",
                   secondaryLink="/menu", image=IMG["restaurant"], layout="center", background="image"),
                _b("Features", eyebrow="Why guests love us", title="Made fresh, every day", subtitle="",
                   columns="3", background="light", items=[
                       {"icon": "🥘", "title": "Seasonal menu", "text": "Local ingredients, changing with the season."},
                       {"icon": "☕", "title": "Great coffee", "text": "Beans roasted nearby, brewed with care."},
                       {"icon": "🎉", "title": "Private events", "text": "Birthdays, team lunches and more."}]),
                _b("Image", src=IMG["food"], alt="Dishes on a table", caption="", width="wide", background="light"),
                _b("Testimonials", title="Guests say", subtitle="", background="soft", items=[
                    {"quote": "The best brunch in town, hands down.", "name": "Meera K.", "role": "Google review"},
                    {"quote": "Lovely staff and amazing desserts.", "name": "Arjun S.", "role": "Zomato review"},
                    {"quote": "Our favourite spot for Sunday lunch.", "name": "The Nairs", "role": "Regulars"}]),
                _b("Cta", title="Hungry?", text="Book a table or order for pickup.", buttonLabel="Book a table",
                   buttonLink="/contact", background="dark"),
            ]),
            ("Menu", "menu", [
                _b("Heading", eyebrow="Menu", text="Our favourites", subtitle="Prices include taxes.", align="center",
                   background="soft"),
                _b("Pricing", title="", subtitle="", background="light", plans=[
                    {"name": "Breakfast", "price": "from ₹199", "period": "", "description": "7am to 11am",
                     "features": "Masala omelette\nAvocado toast\nFilter coffee", "buttonLabel": "", "featured": "no"},
                    {"name": "Lunch", "price": "from ₹349", "period": "", "description": "12pm to 4pm",
                     "features": "Thali of the day\nPaneer tikka wrap\nFresh lime soda", "buttonLabel": "",
                     "featured": "yes", "badge": "Chef's pick"},
                    {"name": "Dinner", "price": "from ₹449", "period": "", "description": "7pm to 11pm",
                     "features": "Butter chicken\nDal makhani\nGulab jamun", "buttonLabel": "", "featured": "no"}]),
            ]),
            ("Contact", "contact", _contact(name)),
        ],
    },
    "coach": {
        "label": "Coach or consultant",
        "description": "A personal brand with programmes and a booking calendar.",
        "theme": {"primary": "#0d9488", "font": "poppins", "radius": "round"},
        "pages": lambda name: [
            ("Home", "", [
                _b("Hero", eyebrow="Coaching that works", title="Get unstuck and grow faster",
                   subtitle=f"I'm {name}. I help professionals reach their next step with clear, practical coaching.",
                   primaryLabel="Book a free call", primaryLink="/book", secondaryLabel="How it works",
                   secondaryLink="#how", image=IMG["coach"], layout="split", background="soft"),
                _b("Features", eyebrow="How it works", title="Three simple steps", subtitle="", columns="3",
                   background="light", items=[
                       {"icon": "1️⃣", "title": "Free call", "text": "We talk about where you are and where you want to be."},
                       {"icon": "2️⃣", "title": "Your plan", "text": "A clear plan with goals and weekly actions."},
                       {"icon": "3️⃣", "title": "Results", "text": "Regular sessions that keep you on track."}]),
                _b("Stats", background="brand", items=[{"value": "300+", "label": "Clients coached"},
                                                       {"value": "95%", "label": "Would recommend"},
                                                       {"value": "8 yrs", "label": "Experience"}]),
                _b("Testimonials", title="Client stories", subtitle="", background="light", items=[
                    {"quote": "I got the promotion within four months.", "name": "Karthik R.", "role": "Product manager"},
                    {"quote": "Clear, kind and very practical.", "name": "Sneha P.", "role": "Founder"},
                    {"quote": "Worth every rupee.", "name": "Vikram J.", "role": "Sales lead"}]),
                _b("Cta", title="Your first call is free", text="30 minutes, no obligation.", buttonLabel="Book now",
                   buttonLink="/book", background="brand"),
            ]),
            ("Book a call", "book", [
                _b("Heading", eyebrow="Book", text="Pick a time that suits you", subtitle="", align="center",
                   background="soft"),
                _b("Booking", title="", subtitle="", pageId="", background="light"),
            ]),
            ("Contact", "contact", _contact(name)),
        ],
    },
    "blank": {
        "label": "Blank",
        "description": "Start from an empty page.",
        "theme": {"primary": "#4f46e5", "font": "inter", "radius": "soft"},
        "pages": lambda name: [("Home", "", [
            _b("Hero", title=name, subtitle="Say what you do in one sentence.", primaryLabel="Contact us",
               primaryLink="/contact", layout="center", background="soft")]),
            ("Contact", "contact", _contact(name))],
    },
}


def pages_for(key: str, name: str, *, form_id: str | None = None, booking_id: str | None = None) -> list[tuple]:
    """[(title, slug, puck_data)] for a template, with the workspace's form / booking page filled in."""
    pages = []
    for title, slug, blocks in TEMPLATES[key]["pages"](name):
        blocks = copy.deepcopy(blocks)
        for b in blocks:
            if b["type"] == "LeadForm" and form_id:
                b["props"]["formId"] = form_id
            if b["type"] == "Booking" and booking_id:
                b["props"]["pageId"] = booking_id
        pages.append((title, slug, {"content": blocks, "root": {"props": {}}}))
    return pages


def catalogue() -> list[dict]:
    return [{"key": k, "label": t["label"], "description": t["description"], "primary": t["theme"]["primary"]}
            for k, t in TEMPLATES.items()]
