"""Industry setup packs: what "What do you sell?" sets up in one click. Data only; services/onboarding/service.py
applies a pack through the existing services (pipelines, form templates, chatbot templates, booking pages,
workflows, lead sources, custom fields), so plan limits and validation are the same as anywhere else.

Every pack fits Starter (1 pipeline, 2 workflows, 1 booking page, 2 lead sources, 5 contact fields): the pipeline
item renames the default pipeline's stages instead of adding a pipeline, there are 2 workflows, 1 booking page and
at most 3 contact fields. A pack may suggest a third lead source: on Starter it is skipped with an upgrade note."""

INDUSTRIES: dict[str, str] = {
    "real_estate": "Real estate",
    "education": "Education / coaching",
    "clinic": "Clinic / healthcare",
    "agency": "Agency / consulting",
    "manufacturing": "B2B manufacturing / exporter",
    "local_services": "Local services",
    "ecommerce": "E-commerce / D2C",
    "other": "Other",
}

# What a pack can set up, in the order it is applied (the pipeline first, so sample deals use its stages).
ITEMS: dict[str, str] = {
    "pipeline": "Deal pipeline",
    "contact_fields": "Contact fields",
    "form": "Lead form",
    "chatbot": "Website chatbot",
    "booking_page": "Booking page",
    "workflows": "Automation starters",
    "lead_sources": "Lead sources",
    "email_sequence": "Email follow-up sequence",
    "voice_agent": "AI calling agent",
}

# What a business wants Lead Orbit for, chosen at setup (several allowed). The sidebar, the getting-started checklist
# and the setup pack's preselected items follow these (frontend/src/layouts/navigation.ts tags its modules the same).
GOALS: dict[str, dict[str, str]] = {
    "leads": {"label": "Get more leads", "hint": "Lead forms, lead sources and prospect finder"},
    "follow_up": {"label": "Follow up and close deals", "hint": "Pipeline, tasks and automatic follow-ups"},
    "email": {"label": "Email my contacts", "hint": "Campaigns, newsletters and email sequences"},
    "calls": {"label": "Call leads with AI", "hint": "AI agents that call, qualify and book"},
    "bookings": {"label": "Book meetings and appointments", "hint": "Booking pages and video meetings"},
    "chat": {"label": "Chat with website visitors", "hint": "Website chatbot and live chat inbox"},
}

# Setup pack items preselected for each goal; the pipeline, contact fields, form and workflows suit every business.
ITEM_GOALS: dict[str, tuple[str, ...]] = {
    "chatbot": ("chat", "leads"),
    "booking_page": ("bookings",),
    "lead_sources": ("leads",),
    "email_sequence": ("email", "follow_up"),
    "voice_agent": ("calls",),
}


def clean_goals(goals: list[str] | None) -> list[str] | None:
    """Known goal keys in GOALS order, or None (show everything) when none are chosen."""
    chosen = [g for g in GOALS if g in set(goals or [])]
    return chosen or None

# Free-text industry (organization signup, older values) -> pack key. First match wins.
_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("other", ("saas", "software", "financial", "finance", "insurance", "bank", "fintech")),
    ("real_estate", ("real estate", "realty", "property", "properties", "builder", "developer", "broker")),
    ("education", ("education", "coaching", "school", "college", "academy", "institute", "edtech", "tuition",
                   "training")),
    ("clinic", ("clinic", "health", "hospital", "dental", "doctor", "medical", "wellness", "physio", "skin")),
    ("agency", ("agency", "consult", "marketing services", "advisory")),
    ("manufacturing", ("manufactur", "exporter", "export", "b2b", "industrial", "wholesale", "supplier")),
    ("ecommerce", ("e-commerce", "ecommerce", "d2c", "retail", "online store", "shop")),
    ("local_services", ("local", "service", "salon", "repair", "interior", "cleaning", "travel", "events")),
)


def industry_key(value: str | None) -> str | None:
    """Map a stored industry (a pack key, a label or free text) to a pack key; None when unknown or empty."""
    v = (value or "").strip().lower()
    if not v:
        return None
    if v in INDUSTRIES:
        return v
    for key, label in INDUSTRIES.items():
        if v == label.lower():
            return key
    for key, words in _KEYWORDS:
        if any(w in v for w in words):
            return key
    return "other"


def _select(*options: str) -> dict:
    return {"data_type": "select", "options": list(options)}


TEXT = {"data_type": "text", "options": []}

# name, probability, kind, rotting days
DEFAULT_STAGES = (("New", 10, "open", 7), ("Qualified", 25, "open", 10), ("Proposal sent", 50, "open", 14),
                  ("Negotiation", 75, "open", 14), ("Won", 100, "won", None), ("Lost", 0, "lost", None))

PACKS: dict[str, dict] = {
    "real_estate": {
        "pipeline": {"name": "Property sales", "stages": (
            ("New enquiry", 10, "open", 2), ("Site visit scheduled", 30, "open", 7), ("Site visited", 50, "open", 7),
            ("Negotiation", 75, "open", 14), ("Booked", 100, "won", None), ("Lost", 0, "lost", None))},
        "contact_fields": [
            {"key": "budget", "label": "Budget", **_select("Under ₹50 lakh", "₹50 lakh – 1 crore", "₹1–2 crore",
                                                          "Above ₹2 crore")},
            {"key": "property_type", "label": "Property type", **_select("Apartment", "Villa", "Plot",
                                                                         "Commercial")},
            {"key": "preferred_location", "label": "Preferred location", **TEXT},
        ],
        "form": {"name": "Site visit enquiry", "title": "Book a site visit",
                 "description": "Tell us what you're looking for and we'll call you to fix a visit.",
                 "button": "Request a site visit", "ask": ["budget", "property_type", "preferred_location"],
                 "deal_title": "{name} – site visit"},
        "chatbot": {"name": "Property assistant", "template": "lead_qualifier",
                    "goal": "help buyers find the right property and book a site visit",
                    "ask": "the location they prefer, the property type, their budget and when they plan to buy",
                    "welcome": "Hi! 👋 Looking for a home or an investment? I can help you shortlist and book a "
                               "site visit.",
                    "chips": ["Prices and floor plans", "Book a site visit", "Talk to sales"]},
        "booking_page": {"name": "Site visit", "duration": 60, "location": "in_person",
                         "description": "Pick a time to visit the project with our sales team."},
        "lead_sources": [("99acres", "99acres"), ("magicbricks", "MagicBricks"), ("housing", "Housing.com")],
        "voice_agent": {"template": "lead_qualification", "name": "Site visit caller",
                        "goal": "qualify property enquiries and book a site visit"},
        "nurture_tip": "Share two or three projects that match their budget and location, with one honest line on "
                       "what makes each worth a visit.",
        "terms": {"lead": "property enquiry", "meeting": "site visit", "deal": "property deal"},
    },
    "education": {
        "pipeline": {"name": "Admissions", "stages": (
            ("Enquiry", 10, "open", 3), ("Counselling", 30, "open", 7), ("Application", 60, "open", 14),
            ("Admission", 100, "won", None), ("Lost", 0, "lost", None))},
        "contact_fields": [
            {"key": "course_interest", "label": "Course of interest", **TEXT},
            {"key": "qualification", "label": "Current qualification", **_select(
                "Class 10", "Class 12", "Graduate", "Postgraduate", "Working professional")},
            {"key": "intake", "label": "Preferred intake", **TEXT},
        ],
        "form": {"name": "Admission enquiry", "title": "Enquire about admissions",
                 "description": "Share a few details and a counsellor will call you.",
                 "button": "Talk to a counsellor", "ask": ["course_interest", "qualification", "intake"],
                 # Students are often under 18: ask, and get a parent's consent by email (DPDP Act s.9).
                 "age_check": True, "deal_title": "{name} – admission"},
        "chatbot": {"name": "Admissions assistant", "template": "lead_qualifier",
                    "goal": "answer questions about courses, fees and eligibility and book a counselling session",
                    "ask": "the course they're interested in, their current qualification and the intake they want",
                    "welcome": "Hi! 👋 Exploring a course? Ask me about fees, eligibility or the next batch.",
                    "chips": ["Courses and fees", "Eligibility", "Talk to a counsellor"]},
        "booking_page": {"name": "Counselling session", "duration": 30, "location": "video",
                         "description": "Book a free counselling session to plan your admission."},
        "lead_sources": [("google_ads", "Google Ads lead form"), ("generic", "Education portals (Shiksha and others)")],
        "voice_agent": {"template": "lead_qualification", "name": "Admissions caller",
                        "goal": "qualify admission enquiries and book a counselling session"},
        "nurture_tip": "Share what students who joined last year went on to do, and the dates that matter for the next intake.",
        "terms": {"lead": "admission enquiry", "meeting": "counselling session", "deal": "admission"},
    },
    "clinic": {
        "pipeline": {"name": "Patient enquiries", "stages": (
            ("Enquiry", 10, "open", 2), ("Appointment booked", 40, "open", 7), ("Visited", 60, "open", 14),
            ("Treatment plan", 80, "open", 30), ("Won", 100, "won", None), ("Lost", 0, "lost", None))},
        "contact_fields": [
            {"key": "treatment_interest", "label": "Treatment of interest", **TEXT},
            {"key": "preferred_time", "label": "Preferred time", **_select("Morning", "Afternoon", "Evening")},
            {"key": "first_visit", "label": "First visit", "data_type": "boolean", "options": []},
        ],
        "form": {"name": "Appointment request", "title": "Request an appointment",
                 "description": "Tell us what you need and we'll confirm a time.",
                 "button": "Request appointment", "ask": ["treatment_interest", "preferred_time"],
                 "deal_title": "{name} – appointment"},
        "chatbot": {"name": "Clinic assistant", "template": "appointment",
                    "goal": "share timings, doctors and services and collect appointment requests",
                    "ask": "the treatment or service they need and the time that suits them",
                    "welcome": "Hi! 👋 Would you like to book an appointment or ask about our services?",
                    "chips": ["Book an appointment", "Timings", "Services"],
                    "extra": "Never give medical advice or a diagnosis: suggest booking a consultation instead."},
        "booking_page": {"name": "Appointment", "duration": 30, "location": "in_person",
                         "description": "Choose a time for your appointment."},
        "lead_sources": [("google_ads", "Google Ads lead form"), ("justdial", "JustDial")],
        "voice_agent": {"template": "appointment", "name": "Appointment caller",
                        "goal": "call patient enquiries back and book or confirm an appointment"},
        "nurture_tip": "Explain what to expect at a first visit, how long it takes and what to bring.",
        "terms": {"lead": "appointment request", "meeting": "appointment", "deal": "treatment"},
    },
    "agency": {
        "pipeline": {"name": "New business", "stages": (
            ("Lead", 10, "open", 5), ("Discovery call", 25, "open", 7), ("Proposal sent", 50, "open", 14),
            ("Negotiation", 75, "open", 14), ("Signed", 100, "won", None), ("Lost", 0, "lost", None))},
        "contact_fields": [
            {"key": "service_interest", "label": "Service of interest", **_select(
                "SEO", "Paid ads", "Social media", "Website", "Consulting")},
            {"key": "monthly_budget", "label": "Monthly budget", **TEXT},
            {"key": "website_url", "label": "Their website", **TEXT},
        ],
        "form": {"name": "Project enquiry", "title": "Tell us about your project",
                 "description": "We'll get back to you within one working day.",
                 "button": "Send enquiry", "ask": ["service_interest", "monthly_budget", "website_url"],
                 "deal_title": "{name} – new project"},
        "chatbot": {"name": "Agency assistant", "template": "lead_qualifier",
                    "goal": "explain our services and book a discovery call with qualified leads",
                    "ask": "what they need help with, their website, timeline and rough monthly budget",
                    "welcome": "Hi! 👋 Planning a project? Tell me a little and I'll set up a call with the team.",
                    "chips": ["Our services", "Case studies", "Book a call"]},
        "booking_page": {"name": "Discovery call", "duration": 30, "location": "video",
                         "description": "A 30-minute call to understand your goals."},
        "lead_sources": [("google_ads", "Google Ads lead form"), ("zapier", "Zapier or Make")],
        "voice_agent": {"template": "lead_qualification", "name": "New business caller",
                        "goal": "qualify project enquiries and book a discovery call"},
        "nurture_tip": "Share a short example of a similar client and the result you got for them.",
        "terms": {"lead": "project enquiry", "meeting": "discovery call", "deal": "project"},
    },
    "manufacturing": {
        "pipeline": {"name": "B2B enquiries", "stages": (
            ("Enquiry", 10, "open", 3), ("Requirement understood", 25, "open", 7), ("Quotation sent", 50, "open", 14),
            ("Sample / negotiation", 70, "open", 21), ("Order won", 100, "won", None), ("Lost", 0, "lost", None))},
        "contact_fields": [
            {"key": "product_interest", "label": "Product of interest", **TEXT},
            {"key": "quantity", "label": "Quantity required", **TEXT},
            {"key": "buyer_type", "label": "Buyer type", **_select(
                "Distributor", "Retailer", "Manufacturer", "Exporter / importer", "End user")},
        ],
        "form": {"name": "Request a quotation", "title": "Request a quotation",
                 "description": "Share your requirement and we'll send prices and lead times.",
                 "button": "Get a quote", "ask": ["product_interest", "quantity", "buyer_type"],
                 "deal_title": "{name} – quotation", "company": True},
        "chatbot": {"name": "Sales assistant", "template": "lead_qualifier",
                    "goal": "answer product questions and capture requirements for a quotation",
                    "ask": "the product, quantity, delivery location and their company",
                    "welcome": "Hi! 👋 Looking for a quotation? Tell me the product and quantity you need.",
                    "chips": ["Products", "Get a quotation", "Talk to sales"]},
        "booking_page": {"name": "Requirement call", "duration": 30, "location": "phone",
                         "description": "A short call with our sales team about your requirement."},
        "lead_sources": [("indiamart", "IndiaMART"), ("google_ads", "Google Ads lead form")],
        "voice_agent": {"template": "lead_qualification", "name": "Requirement caller",
                        "goal": "understand buy requirements and set up a quotation"},
        "nurture_tip": "Share your capacity, lead times, certifications and how samples work.",
        "terms": {"lead": "buy requirement", "meeting": "requirement call", "deal": "order"},
    },
    "local_services": {
        "pipeline": {"name": "Jobs", "stages": (
            ("Enquiry", 10, "open", 2), ("Quote given", 40, "open", 5), ("Scheduled", 70, "open", 7),
            ("Completed", 100, "won", None), ("Lost", 0, "lost", None))},
        "contact_fields": [
            {"key": "service_needed", "label": "Service needed", **TEXT},
            {"key": "locality", "label": "Locality", **TEXT},
            {"key": "preferred_date", "label": "Preferred date", "data_type": "date", "options": []},
        ],
        "form": {"name": "Service request", "title": "Request a service",
                 "description": "Tell us what you need and when, and we'll call you back with a quote.",
                 "button": "Request a callback", "ask": ["service_needed", "locality"],
                 "deal_title": "{name} – service request"},
        "chatbot": {"name": "Booking assistant", "template": "appointment",
                    "goal": "answer questions about services, prices and areas covered and take service requests",
                    "ask": "the service they need, their locality and when they want it done",
                    "welcome": "Hi! 👋 Need a service? Tell me what and where, and we'll get back to you.",
                    "chips": ["Services and prices", "Areas we cover", "Book a visit"]},
        "booking_page": {"name": "Book a visit", "duration": 60, "location": "in_person",
                         "description": "Pick a time for our team to visit."},
        "lead_sources": [("justdial", "JustDial"), ("google_ads", "Google Ads lead form")],
        "voice_agent": {"template": "appointment", "name": "Service booking caller",
                        "goal": "call service requests back and book a visit"},
        "nurture_tip": "Share the areas you cover, how pricing works and what customers say about you.",
        "terms": {"lead": "service request", "meeting": "visit", "deal": "job"},
    },
    "ecommerce": {
        "pipeline": {"name": "Bulk and B2B orders", "stages": (
            ("New lead", 10, "open", 3), ("Contacted", 30, "open", 7), ("Quote sent", 60, "open", 14),
            ("Won", 100, "won", None), ("Lost", 0, "lost", None))},
        "contact_fields": [
            {"key": "interested_in", "label": "Interested in", **TEXT},
            {"key": "customer_type", "label": "Customer type", **_select(
                "First-time buyer", "Repeat buyer", "Bulk / corporate", "Reseller")},
        ],
        "form": {"name": "Bulk order enquiry", "title": "Bulk and corporate orders",
                 "description": "Tell us what you'd like to order and we'll send a quote.",
                 "button": "Get a quote", "ask": ["interested_in", "customer_type"],
                 "deal_title": "{name} – bulk order"},
        "chatbot": {"name": "Shopping assistant", "template": "ecommerce",
                    "goal": "help shoppers choose products and answer shipping and returns questions",
                    "ask": "what they're looking for, for bulk orders also the quantity",
                    "welcome": "Hi! 🛍️ Need help choosing, or a quote for a bulk order?",
                    "chips": ["Shipping and delivery", "Returns", "Bulk orders"]},
        "booking_page": {"name": "Bulk order call", "duration": 20, "location": "phone",
                         "description": "A short call about your bulk or corporate order."},
        "lead_sources": [("zapier", "Zapier or Make (your store)"), ("google_ads", "Google Ads lead form")],
        "voice_agent": {"template": "lead_qualification", "name": "Bulk order caller",
                        "goal": "qualify bulk and corporate enquiries and send a quote"},
        "nurture_tip": "Share your bulk pricing tiers, customisation options and delivery times.",
        "terms": {"lead": "enquiry", "meeting": "call", "deal": "order"},
    },
    "other": {
        "pipeline": {"name": "Sales pipeline", "stages": DEFAULT_STAGES},
        "contact_fields": [
            {"key": "requirement", "label": "Requirement", **TEXT},
            {"key": "budget_range", "label": "Budget", **TEXT},
        ],
        "form": {"name": "Enquiry form", "title": "Get in touch",
                 "description": "Tell us what you need and we'll get back to you soon.",
                 "button": "Send enquiry", "ask": ["requirement", "budget_range"], "deal_title": "{name} – enquiry"},
        "chatbot": {"name": "Website assistant", "template": "website_assistant",
                    "goal": "answer visitors' questions and capture their details for the team",
                    "ask": "what they need and how to reach them",
                    "welcome": "Hi! 👋 Ask me anything about us.",
                    "chips": ["What do you offer?", "Pricing", "Talk to a person"]},
        "booking_page": {"name": "Consultation", "duration": 30, "location": "phone",
                         "description": "Book a call with our team."},
        "lead_sources": [("google_ads", "Google Ads lead form"), ("zapier", "Zapier or Make")],
        "voice_agent": {"template": "lead_qualification", "name": "Lead caller",
                        "goal": "qualify new enquiries and book a call with the team"},
        "nurture_tip": "Share a short example of how you have helped someone like them.",
        "terms": {"lead": "enquiry", "meeting": "call", "deal": "deal"},
    },
}

# Sample data per industry: what the 3 sample deals are about, and the cities of the 10 sample contacts.
SAMPLE_PEOPLE = (("Aarav", "Sharma"), ("Diya", "Patel"), ("Vihaan", "Reddy"), ("Ananya", "Iyer"),
                 ("Kabir", "Singh"), ("Ishita", "Nair"), ("Arjun", "Mehta"), ("Saanvi", "Gupta"),
                 ("Reyansh", "Das"), ("Meera", "Kulkarni"))
SAMPLE_CITIES = ("Mumbai", "Pune", "Bengaluru", "Hyderabad", "Chennai", "Delhi", "Ahmedabad", "Kolkata", "Jaipur",
                 "Kochi")
SAMPLE_DEALS: dict[str, tuple[tuple[str, int], ...]] = {
    "real_estate": (("2BHK in Baner", 8_500_000), ("3BHK villa", 14_000_000), ("Office space", 6_000_000)),
    "education": (("MBA admission", 450_000), ("Data science course", 120_000), ("NEET coaching", 90_000)),
    "clinic": (("Dental implants", 60_000), ("Physiotherapy package", 18_000), ("Skin treatment", 25_000)),
    "agency": (("SEO retainer", 300_000), ("Website redesign", 250_000), ("Ads management", 180_000)),
    "manufacturing": (("500 units, export order", 1_200_000), ("Distributor order", 650_000),
                      ("Sample batch", 40_000)),
    "local_services": (("Kitchen interiors", 220_000), ("Annual maintenance", 15_000), ("Deep cleaning", 6_000)),
    "ecommerce": (("Corporate gifting, 200 boxes", 160_000), ("Reseller order", 90_000), ("Bulk order", 45_000)),
    "other": (("New enquiry", 50_000), ("Annual contract", 200_000), ("Pilot project", 75_000)),
}
SAMPLE_TAG = "sample"
