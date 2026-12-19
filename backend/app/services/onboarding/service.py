"""First-run onboarding: "What do you sell?", the industry setup pack and sample data.

* The industry is stored per application (application_onboarding). Until one is chosen, it is suggested from the
  organization's signup industry (packs.industry_key).
* A setup pack is applied through the existing services (pipelines, form and chatbot templates, booking pages,
  workflows, lead sources, custom contact fields), so permissions, validation and plan limits are the same as
  everywhere else. Each item runs in its own savepoint: one that hits a plan limit (or needs something missing, like
  a website for the chatbot) is skipped with the reason, and the rest still apply.
* Applying is idempotent: what a pack created is recorded (ids by item), and an item whose record still exists is
  reported as "exists" instead of being created again. The pipeline item renames the default pipeline and its
  stages in place (Starter has one pipeline), keeping stage ids so deals stay where they are.
* Sample data (10 contacts, 3 deals, 2 tasks) is tagged "sample" and its ids are recorded; removing it deletes
  exactly those records (contacts only while they still carry the tag), nothing else.
"""
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, ValidationFailed
from app.core.permissions import Perm
from app.models import (
    ChatBot,
    Contact,
    ContactAttributeDefinition,
    ContactTag,
    CrmTask,
    Deal,
    EmailTemplate,
    LeadForm,
    Pipeline,
    PipelineStage,
    Tag,
    Workflow,
)
from app.models.booking import BookingPage
from app.models.lead_sources import LeadSource
from app.models.onboarding import ApplicationOnboarding, ChecklistDismissal
from app.models.voice import VoiceAgent
from app.services import audit_service
from app.services.billing import plans
from app.services.onboarding.packs import (
    GOALS,
    INDUSTRIES,
    ITEM_GOALS,
    ITEMS,
    PACKS,
    SAMPLE_CITIES,
    SAMPLE_DEALS,
    SAMPLE_PEOPLE,
    SAMPLE_TAG,
    clean_goals,
    industry_key,
)
from app.utils.time import utcnow

# ------------------------------------------------------------------ state


def state(db: Session, ctx, *, create: bool = False) -> ApplicationOnboarding | None:
    row = db.scalar(select(ApplicationOnboarding).where(ApplicationOnboarding.application_id == ctx.application_id))
    if row is None and create:
        row = ApplicationOnboarding(organization_id=ctx.organization_id, application_id=ctx.application_id,
                                    applied={}, sample={})
        db.add(row)
        db.flush()
    return row


def industry_for(db: Session, application_id: str, organization) -> str | None:
    """The application's chosen industry, else the one suggested by the organization's signup answer."""
    chosen = db.scalar(select(ApplicationOnboarding.industry).where(
        ApplicationOnboarding.application_id == application_id))
    return chosen or industry_key(getattr(organization, "industry", None))


def pack_applied(db: Session, application_id: str) -> bool:
    return db.scalar(select(ApplicationOnboarding.applied_at).where(
        ApplicationOnboarding.application_id == application_id)) is not None


def _check_industry(industry: str) -> dict:
    if industry not in PACKS:
        raise ValidationFailed("Choose what you sell", code="INVALID_INDUSTRY", details={"field": "industry"})
    return PACKS[industry]


# ------------------------------------------------------------------ preview


def _remaining(db: Session, organization_id: str, key: str, used: int | None = None) -> int | None:
    cap = plans.limit(db, organization_id, key)
    if cap is None:
        return None
    return max(0, cap - (plans.count_usage(db, organization_id, key) if used is None else used))


def _workflow_names(pack: dict) -> list[str]:
    t = pack["terms"]
    return [f"Instant reply to new {t['lead']}s", f"Follow up after a {t['meeting']} is booked"]


def preview(pack: dict) -> list[dict]:
    """What each item of a pack sets up, for the onboarding screen."""
    form, bot, page = pack["form"], pack["chatbot"], pack["booking_page"]
    items = [
        {"key": "pipeline", "label": ITEMS["pipeline"], "title": pack["pipeline"]["name"],
         "details": [s[0] for s in pack["pipeline"]["stages"]],
         "note": "Renames your deal pipeline and its stages."},
        {"key": "contact_fields", "label": ITEMS["contact_fields"], "title": f"{len(pack['contact_fields'])} fields",
         "details": [f["label"] for f in pack["contact_fields"]], "note": None},
        {"key": "form", "label": ITEMS["form"], "title": form["name"],
         "details": ["Name, phone and email", *[f["label"] for f in pack["contact_fields"] if f["key"] in form["ask"]],
                     *(["Age check with parent or guardian consent for under-18s"] if form.get("age_check") else []),
                     "Consent checkbox", "Auto-reply text ready to switch on"],
         "note": "Saved as a draft for you to publish."},
        {"key": "chatbot", "label": ITEMS["chatbot"], "title": bot["name"], "details": bot["chips"],
         "note": "Saved as a draft. Add your website pages and FAQs before going live."},
        {"key": "booking_page", "label": ITEMS["booking_page"], "title": page["name"],
         "details": [f"{page['duration']} minutes",
                     {"in_person": "In person", "video": "Video call", "phone": "Phone call"}[page["location"]],
                     "Reminders 24 h and 1 h before"], "note": None},
        {"key": "workflows", "label": ITEMS["workflows"], "title": "2 workflows", "details": _workflow_names(pack),
         "note": "Saved as drafts: choose your email sender, then switch them on."},
        {"key": "lead_sources", "label": ITEMS["lead_sources"], "title": ", ".join(n for _, n in pack["lead_sources"]),
         "details": [n for _, n in pack["lead_sources"]],
         "note": "Each gets a webhook URL to paste into the portal or ad account."},
        {"key": "email_sequence", "label": ITEMS["email_sequence"], "title": _sequence_name(pack),
         "details": [f"Day 2: {_followups(pack)[0][0]}", f"Day 5: {_followups(pack)[1][0]}", "Stops when they reply"],
         "note": "Follows the instant reply to new form leads. Saved as a draft; on Starter (2 workflows) the emails "
                 "are saved as templates only."},
        {"key": "voice_agent", "label": ITEMS["voice_agent"], "title": pack["voice_agent"]["name"],
         "details": [pack["voice_agent"]["goal"][:1].upper() + pack["voice_agent"]["goal"][1:],
                     "Notes what they need in the CRM"],
         "note": "Saved as a draft: listen to a test call to your own phone before it calls anyone."},
    ]
    # AI calls are "coming soon" while VOICE_ENABLED is off: no calling agent to set up.
    return [i for i in items if i["key"] != "voice_agent" or settings.VOICE_ENABLED]


def _sequence_name(pack: dict) -> str:
    return f"Follow up new {pack['terms']['lead']}s"[:120]


def _followups(pack: dict) -> list[tuple[str, str]]:
    """(subject, body) of the two follow-up emails after the instant reply."""
    t = pack["terms"]
    hi = "Hi {{ first_name | default: \"there\" }},"
    return [
        (f"A few things that help with your {t['lead']}",
         f"{hi}\n\nFollowing up on your {t['lead']}. {pack['nurture_tip']}\n\nReply to this email with any "
         f"question, or pick a time for a {t['meeting']} and we'll take it from there.\n\nBest regards"),
        (f"Shall we plan your {t['meeting']}?",
         f"{hi}\n\nJust checking in: are you still looking? If the timing isn't right, no problem, reply and let us "
         f"know when suits you better. If you're ready, reply with a good time for a {t['meeting']}.\n\nBest "
         "regards"),
    ]


def overview(db: Session, ctx) -> dict:
    ctx.require(Perm.APP_READ)
    row = state(db, ctx)
    org_id = ctx.organization_id
    sample = (row.sample if row else None) or {}
    return {
        "industry": row.industry if row and row.industry else None,
        "suggested_industry": industry_for(db, ctx.application_id, ctx.organization) or "other",
        "industries": [{"key": k, "label": v} for k, v in INDUSTRIES.items()],
        "goals": ctx.application.goals or [],
        "goal_options": [{"key": k, **v} for k, v in GOALS.items() if k != "calls" or settings.VOICE_ENABLED],
        "item_goals": {k: list(v) for k, v in ITEM_GOALS.items()},
        "packs": {k: preview(p) for k, p in PACKS.items()},
        "applied_items": sorted((row.applied or {}).keys()) if row else [],
        "applied_at": row.applied_at if row else None,
        "website": getattr(ctx.organization, "website", None),
        "plan": plans.current_plan(db, org_id)["key"],
        "room": {"lead_sources": _remaining(db, org_id, "lead_sources"),
                 "contact_fields": _remaining(db, org_id, "contact_fields"),
                 "workflows": _remaining(db, org_id, "workflows"),
                 "booking_pages": _remaining(db, org_id, "booking_pages"),
                 "chatbots": _remaining(db, org_id, "chatbots"),
                 "lead_forms": _remaining(db, org_id, "lead_forms"),
                 "voice_agents": _remaining(db, org_id, "voice_agents")},
        "sample": _sample_counts(db, ctx, sample),
        "can_apply": ctx.has(Perm.SETTINGS_WRITE),
    }


# ------------------------------------------------------------------ applying


def _attempt(db: Session, fn: Callable[[], Any]) -> tuple[bool, Any]:
    """Run fn in a savepoint. (True, result), or (False, message) when it was refused (plan limit, missing setup);
    the savepoint is rolled back so nothing half-made remains."""
    sp = db.begin_nested()
    try:
        out = fn()
        db.flush()
    except AppError as exc:
        sp.rollback()
        return False, exc.message
    sp.commit()
    return True, out


def _exists(db: Session, ctx, model, ids: list[str] | None) -> list[str]:
    ids = [i for i in (ids or []) if i]
    if not ids:
        return []
    return list(db.scalars(select(model.id).where(model.id.in_(ids), model.application_id == ctx.application_id)))


class _Result:
    def __init__(self, key: str):
        self.key, self.created, self.existing, self.skipped, self.updated = key, [], [], [], False

    def out(self) -> dict:
        if self.created or self.updated:
            status = "partial" if self.skipped else ("updated" if self.updated else "created")
        elif self.skipped:
            status = "partial" if self.existing else "skipped"
        else:
            status = "exists"
        return {"key": self.key, "label": ITEMS[self.key], "status": status, "created": self.created,
                "existing": self.existing, "skipped": self.skipped}


def _apply_pipeline(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    from app.schemas.crm import PipelineUpdate, StageIn
    from app.services.crm import deals
    from app.services.crm.common import ensure_defaults

    ensure_defaults(db, ctx)
    p = db.get(Pipeline, (rec.get("ids") or [None])[0]) if rec.get("ids") else None
    if p is None or p.application_id != ctx.application_id:
        p = db.scalar(select(Pipeline).where(Pipeline.application_id == ctx.application_id,
                                             Pipeline.is_default.is_(True)).limit(1)) or db.scalar(
            select(Pipeline).where(Pipeline.application_id == ctx.application_id).order_by(Pipeline.position).limit(1))
    spec = pack["pipeline"]
    current = list(db.scalars(select(PipelineStage).where(PipelineStage.pipeline_id == p.id)
                              .order_by(PipelineStage.position)))
    wanted = [(n, pr, k, r) for n, pr, k, r in spec["stages"]]
    if p.name == spec["name"] and [(s.name, s.kind) for s in current] == [(n, k) for n, _, k, _ in wanted]:
        res.existing.append(p.name)
        rec["ids"] = [p.id]
        return
    # Keep stage ids: open stages map onto the existing open stages in order, Won onto Won, Lost onto Lost.
    pools = {kind: [s.id for s in current if s.kind == kind] for kind in ("open", "won", "lost")}
    stages = [StageIn(id=pools[k].pop(0) if pools[k] else None, name=n, probability=pr, kind=k, rotting_days=r)
              for n, pr, k, r in wanted]
    name_taken = db.scalar(select(Pipeline.id).where(Pipeline.application_id == ctx.application_id,
                                                     Pipeline.id != p.id,
                                                     func.lower(Pipeline.name) == spec["name"].lower()))
    body = PipelineUpdate(name=None if name_taken else spec["name"], stages=stages)
    ok, msg = _attempt(db, lambda: deals.update_pipeline(db, ctx, p.id, body))
    if ok:
        res.updated = True
        res.created.append(f"{spec['name']}: {', '.join(n for n, *_ in wanted)}")
        rec["ids"] = [p.id]
    else:
        res.skipped.append(f"{spec['name']}: {msg}")


def _apply_contact_fields(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    from app.schemas.audience import AttributeCreate
    from app.services.audience import collections

    have = set(db.scalars(select(ContactAttributeDefinition.key).where(
        ContactAttributeDefinition.application_id == ctx.application_id)))
    for f in pack["contact_fields"]:
        if f["key"] in have:
            res.existing.append(f["label"])
            continue
        body = AttributeCreate(key=f["key"], label=f["label"], data_type=f["data_type"], options=f["options"])
        ok, out = _attempt(db, lambda b=body: collections.create_attribute(db, ctx, b))
        if ok:
            res.created.append(f["label"])
            rec.setdefault("ids", []).append(out.id)
        else:
            res.skipped.append(f"{f['label']}: {out}")


def _form_fields(db: Session, ctx, pack: dict) -> list[dict]:
    from app.services.forms.templates import CONSENT, NAME, _f, _opts

    defs = {d.key: d for d in db.scalars(select(ContactAttributeDefinition).where(
        ContactAttributeDefinition.application_id == ctx.application_id))}
    spec = pack["form"]
    fields = [*NAME, _f("phone", "phone", "Phone", required=True, width="half"),
              _f("email", "email", "Email", width="half", placeholder="you@example.com")]
    if spec.get("company"):
        fields.append(_f("company", "text", "Company", map_to={"kind": "standard", "key": "company"}))
    for f in pack["contact_fields"]:
        if f["key"] not in spec["ask"] or f["data_type"] == "boolean":
            continue
        mapped = {"kind": "custom", "key": f["key"]} if f["key"] in defs else {"kind": "none", "key": ""}
        if f["data_type"] == "select":
            fields.append(_f(f["key"], "select", f["label"], options=_opts(*f["options"]), map_to=mapped))
        else:
            fields.append(_f(f["key"], "date" if f["data_type"] == "date" else "text", f["label"], map_to=mapped))
    fields.append(_f("message", "textarea", "Anything else we should know?", map_to={"kind": "none", "key": ""}))
    if spec.get("age_check"):
        fields.append(_f("age", "age_check", "Your age", required=True, map_to={"kind": "none", "key": ""}))
    fields.append(dict(CONSENT))
    return fields


def _apply_form(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    from app.services.forms import service as forms

    spec, terms = pack["form"], pack["terms"]
    if _exists(db, ctx, LeadForm, rec.get("ids")):
        res.existing.append(spec["name"])
        return

    def make():
        f = forms.create_form(db, ctx, spec["name"], "contact")
        d = dict(f.draft)
        d.update(title=spec["title"], description=spec["description"], fields=_form_fields(db, ctx, pack))
        d["design"] = {**d["design"], "button_text": spec["button"]}
        d["settings"] = {**d["settings"], "source": spec["name"][:60], "create_deal": True,
                         "deal_title": spec["deal_title"],
                         "autoreply": {"enabled": False, "sender_id": None,
                                       "subject": f"Thanks for your {terms['lead']}, "
                                                  "{{first_name | default: \"there\"}}",
                                       "body": "Hi {{first_name | default: \"there\"}},\n\nThanks for your "
                                               f"{terms['lead']}. Our team will call you shortly to plan your "
                                               f"{terms['meeting']}.\n\nBest regards"}}
        return forms.update_form(db, ctx, f.id, None, d)

    ok, out = _attempt(db, make)
    if ok:
        res.created.append(spec["name"])
        rec["ids"] = [out.id]
    else:
        res.skipped.append(f"{spec['name']}: {out}")


def _bot_instructions(pack: dict) -> str:
    spec, terms = pack["chatbot"], pack["terms"]
    text = (f"Goal: {spec['goal']}.\n"
            f"Ask, one question at a time and only when it fits: {spec['ask']}.\n"
            f"When they're interested, offer to book a {terms['meeting']} with the team and ask for their name and "
            "phone number or email.\n"
            "Tone: warm, clear and brief. Answer from the knowledge before asking your own questions.\n"
            "Don't: guess prices, availability or dates that aren't in the knowledge, or pressure the visitor.")
    return f"{text}\n{spec['extra']}" if spec.get("extra") else text


def _apply_chatbot(db: Session, ctx, pack: dict, rec: dict, res: _Result, website: str | None) -> None:
    from app.schemas.chat import BotCreate
    from app.services.chat import bots

    spec = pack["chatbot"]
    if _exists(db, ctx, ChatBot, rec.get("ids")):
        res.existing.append(spec["name"])
        return
    site = (website or getattr(ctx.organization, "website", None) or "").strip()
    if len(site) < 3:
        res.skipped.append(f"{spec['name']}: add your website address to create the chatbot")
        return

    def make():
        b = bots.create_bot(db, ctx, BotCreate(name=spec["name"], template=spec["template"], website=site))
        b.instructions, b.welcome_message = _bot_instructions(pack), spec["welcome"]
        b.quick_replies = list(spec["chips"])
        return b

    ok, out = _attempt(db, make)
    if ok:
        res.created.append(spec["name"])
        rec["ids"] = [out.id]
    else:
        res.skipped.append(f"{spec['name']}: {out}")


def _apply_booking_page(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    from app.schemas.booking import BookingPageUpdate
    from app.services.booking import service as booking

    spec = pack["booking_page"]
    if _exists(db, ctx, BookingPage, rec.get("ids")):
        res.existing.append(spec["name"])
        return

    def make():
        p = booking.create_page(db, ctx, spec["name"])
        return booking.update_page(db, ctx, p.id, BookingPageUpdate(
            description=spec["description"], duration_minutes=spec["duration"], location_type=spec["location"]))

    ok, out = _attempt(db, make)
    if ok:
        res.created.append(spec["name"])
        rec["ids"] = [out.id]
    else:
        res.skipped.append(f"{spec['name']}: {out}")


def _node(nid: str, type_: str, y: int, **data) -> dict:
    return {"id": nid, "type": type_, "position": {"x": 0, "y": y}, "data": data}


def _edges(*ids: str) -> list[dict]:
    return [{"id": f"e_{a}_{b}", "source": a, "target": b} for a, b in zip(ids, ids[1:], strict=False)]


def _apply_workflows(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    from app.schemas.email import TemplateBody
    from app.services.automation import workflows
    from app.services.email import templates as email_templates

    terms = pack["terms"]
    names = _workflow_names(pack)
    me = ctx.user.id if ctx.user else None
    task = {"action": "create_task", "task_type": "call", "due_in_hours": 1, **({"fallback_user_id": me} if me else {})}

    def instant_reply():
        tpl_id = next(iter(_exists(db, ctx, EmailTemplate, rec.get("template_ids"))), None)
        if tpl_id is None:
            tpl = email_templates.create_template(db, ctx, TemplateBody(
                name=f"Instant reply: new {terms['lead']}"[:120],
                subject=f"Thanks for your {terms['lead']}, {{{{ first_name | default: \"there\" }}}}",
                editor="html",
                html=(f"<p>Hi {{{{ first_name | default: \"there\" }}}},</p><p>Thanks for your {terms['lead']}. "
                      f"Our team will call you shortly to plan your {terms['meeting']}.</p><p>Best regards</p>"),
                text=(f"Hi {{{{ first_name | default: \"there\" }}}},\n\nThanks for your {terms['lead']}. Our team "
                      f"will call you shortly to plan your {terms['meeting']}.\n\nBest regards")))
            tpl_id = tpl.id
            rec["template_ids"] = [tpl_id]
        graph = {"nodes": [_node("trigger", "trigger", 0, kind="lead_received"),
                           _node("reply", "send_email", 140, label="Instant reply", template_id=tpl_id),
                           _node("task", "crm_action", 280, **task,
                                 title=f"Call {{{{name}}}} about their {terms['lead']}")],
                 "edges": _edges("trigger", "reply", "task")}
        w = workflows.create_workflow(db, ctx, names[0], f"Replies to every new {terms['lead']} from your lead "
                                      "sources at once, then gives the owner a call task. Stops when they reply.",
                                      graph)
        return workflows.update_workflow(db, ctx, w.id, {"stop_on_reply": True})

    def after_booking():
        graph = {"nodes": [_node("trigger", "trigger", 0, kind="booking_created"),
                           _node("prep", "crm_action", 140, **{**task, "task_type": "meeting", "due_in_hours": 0},
                                 title=f"Prepare for the {terms['meeting']} with {{{{name}}}}"),
                           _node("wait", "wait", 280, amount=1, unit="days"),
                           _node("follow", "crm_action", 420, **{**task, "task_type": "follow_up"},
                                 title=f"Follow up with {{{{name}}}} after the {terms['meeting']}")],
                 "edges": _edges("trigger", "prep", "wait", "follow")}
        return workflows.create_workflow(db, ctx, names[1], f"Tasks for the owner when a {terms['meeting']} is "
                                         "booked on your booking page.", graph)

    named = dict(rec.get("named") or {})  # workflow name -> id it was created with
    alive = set(_exists(db, ctx, Workflow, list(named.values())))
    same_name = set(db.scalars(select(Workflow.name).where(Workflow.application_id == ctx.application_id,
                                                           Workflow.name.in_(names))))
    for name, make in zip(names, (instant_reply, after_booking), strict=True):
        if named.get(name) in alive or name in same_name:  # kept even if renamed since, or made by hand
            res.existing.append(name)
            continue
        ok, out = _attempt(db, make)
        if ok:
            res.created.append(name)
            named[name] = out.id
            rec["named"] = dict(named)
        else:
            res.skipped.append(f"{name}: {out}")


def _apply_lead_sources(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    from app.schemas.lead_sources import LeadSourceCreate
    from app.services.lead_sources import service as lead_sources

    kinds = set(db.scalars(select(LeadSource.kind).where(LeadSource.application_id == ctx.application_id)))
    for kind, name in pack["lead_sources"]:
        if kind in kinds:
            res.existing.append(name)
            continue
        ok, out = _attempt(db, lambda k=kind, n=name: lead_sources.create_source(
            db, ctx, LeadSourceCreate(name=n, kind=k)))
        if ok:
            res.created.append(name)
            rec.setdefault("ids", []).append(out.id)
        else:
            res.skipped.append(f"{name}: {out}")


def _html(text: str) -> str:
    return "".join(f"<p>{para.replace(chr(10), '<br>')}</p>" for para in text.split("\n\n"))


def _apply_email_sequence(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    """Two follow-up emails (day 2 and day 5 after a form lead) as templates, and a draft workflow sending them that
    stops when the lead replies. A plan without room for the workflow keeps the templates."""
    from app.schemas.email import TemplateBody
    from app.services.automation import workflows
    from app.services.email import templates as email_templates

    name = _sequence_name(pack)
    tpl_ids = _exists(db, ctx, EmailTemplate, rec.get("template_ids"))
    if len(tpl_ids) < 2:
        made = []
        for i, (subject, body) in enumerate(_followups(pack), start=1):
            ok, out = _attempt(db, lambda n=i, sj=subject, b=body: email_templates.create_template(db, ctx, TemplateBody(
                name=f"{name}: email {n}"[:120], subject=sj, editor="html", html=_html(b), text=b)))
            if not ok:
                res.skipped.append(f"Email {i}: {out}")
                return
            made.append(out.id)
        tpl_ids = made
        rec["template_ids"] = made
        res.created.append("2 email templates")
    else:
        res.existing.append("2 email templates")
    if _exists(db, ctx, Workflow, rec.get("ids")) or db.scalar(select(Workflow.id).where(
            Workflow.application_id == ctx.application_id, Workflow.name == name)):
        res.existing.append(name)
        return

    def make():
        graph = {"nodes": [_node("trigger", "trigger", 0, kind="form_submitted"),
                           _node("wait1", "wait", 140, amount=2, unit="days"),
                           _node("email1", "send_email", 280, label="Follow-up 1", template_id=tpl_ids[0]),
                           _node("wait2", "wait", 420, amount=3, unit="days"),
                           _node("email2", "send_email", 560, label="Follow-up 2", template_id=tpl_ids[1])],
                 "edges": _edges("trigger", "wait1", "email1", "wait2", "email2")}
        w = workflows.create_workflow(db, ctx, name, f"Two follow-up emails after a new {pack['terms']['lead']} "
                                      "(day 2 and day 5). Stops when they reply.", graph)
        return workflows.update_workflow(db, ctx, w.id, {"stop_on_reply": True})

    ok, out = _attempt(db, make)
    if ok:
        res.created.append(name)
        rec["ids"] = [out.id]
    else:
        res.skipped.append(f"{name}: {out} The emails are saved as templates.")


def _apply_voice_agent(db: Session, ctx, pack: dict, rec: dict, res: _Result) -> None:
    from app.schemas.voice_ai import AgentCreate
    from app.services.voice import agents

    spec, terms, bot = pack["voice_agent"], pack["terms"], pack["chatbot"]
    if _exists(db, ctx, VoiceAgent, rec.get("ids")):
        res.existing.append(spec["name"])
        return

    def make():
        a = agents.create_agent(db, ctx, AgentCreate(name=spec["name"], template=spec["template"]))
        a.goal = spec["goal"][:1].upper() + spec["goal"][1:] + "."
        a.greeting = (f"Hi {{{{first_name}}}}, this is Maya from {{{{business_name}}}}. You recently sent us a "
                      f"{terms['lead']}. Is now a good time for two minutes?")[:500]
        a.instructions = (
            f"You are Maya, a friendly assistant for {{{{business_name}}}}.\n"
            f"Goal: {spec['goal']}.\n"
            f"Ask, one question at a time and only when it fits: {bot['ask']}.\n"
            f"If they're interested, offer a {terms['meeting']} and agree a day and time; repeat it back clearly.\n"
            "Tone: warm, clear and brief. Listen more than you talk.\n"
            "Don't: quote prices, dates or availability that aren't in the knowledge, pressure them, or keep going "
            "if they want to stop." + (f"\n{bot['extra']}" if bot.get("extra") else ""))
        return a

    ok, out = _attempt(db, make)
    if ok:
        res.created.append(spec["name"])
        rec["ids"] = [out.id]
    else:
        res.skipped.append(f"{spec['name']}: {out}")


def set_goals(db: Session, ctx, goals: list[str] | None) -> list[str] | None:
    ctx.require(Perm.SETTINGS_WRITE)
    unknown = [g for g in goals or [] if g not in GOALS]
    if unknown:
        raise ValidationFailed(f"Unknown goal: {unknown[0]}", code="INVALID_GOAL", details={"field": "goals"})
    ctx.application.goals = clean_goals(goals)
    audit_service.record(db, "onboarding.goals_set", actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="application", target_id=ctx.application_id,
                         summary=("Goals: " + ", ".join(GOALS[g]["label"] for g in ctx.application.goals)
                                  if ctx.application.goals else "Goals cleared: showing every module")[:255])
    return ctx.application.goals


def apply(db: Session, ctx, industry: str, items: list[str], *, website: str | None = None,
          sample_data: bool = False, goals: list[str] | None = None) -> dict:
    """Store the industry (and goals, when given) and apply the chosen pack items (any subset of ITEMS). Safe to
    call again."""
    ctx.require(Perm.SETTINGS_WRITE)
    pack = _check_industry(industry)
    unknown = [i for i in items if i not in ITEMS]
    if unknown:
        raise ValidationFailed(f"Unknown setup item: {unknown[0]}", code="INVALID_ITEM")
    if goals is not None:
        set_goals(db, ctx, goals)
    row = state(db, ctx, create=True)
    if row.industry and row.industry != industry:
        # Another industry's records stay (they are the customer's now); the new pack is tracked afresh.
        row.applied = {}
    row.industry = industry
    applied = {k: dict(v) for k, v in (row.applied or {}).items()}
    results = []
    for key in ITEMS:  # fixed order: the pipeline first
        if key not in items or (key == "voice_agent" and not settings.VOICE_ENABLED):
            continue
        rec = applied.setdefault(key, {})
        res = _Result(key)
        if key == "pipeline":
            _apply_pipeline(db, ctx, pack, rec, res)
        elif key == "contact_fields":
            _apply_contact_fields(db, ctx, pack, rec, res)
        elif key == "form":
            _apply_form(db, ctx, pack, rec, res)
        elif key == "chatbot":
            _apply_chatbot(db, ctx, pack, rec, res, website)
        elif key == "booking_page":
            _apply_booking_page(db, ctx, pack, rec, res)
        elif key == "workflows":
            _apply_workflows(db, ctx, pack, rec, res)
        elif key == "lead_sources":
            _apply_lead_sources(db, ctx, pack, rec, res)
        elif key == "email_sequence":
            _apply_email_sequence(db, ctx, pack, rec, res)
        elif key == "voice_agent":
            _apply_voice_agent(db, ctx, pack, rec, res)
        results.append(res.out())
    row.applied = applied  # a new dict, so the JSON column sees the change
    if items:
        row.applied_at = utcnow()
    audit_service.record(db, "onboarding.pack_applied", actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="application", target_id=ctx.application_id,
                         summary=f"Applied the {INDUSTRIES[industry]} setup pack"[:255],
                         meta={"industry": industry, "items": [r["key"] for r in results],
                               "goals": ctx.application.goals})
    sample = add_sample_data(db, ctx) if sample_data else _sample_counts(db, ctx, row.sample or {})
    return {"industry": industry, "goals": ctx.application.goals or [], "results": results, "sample": sample}


# ------------------------------------------------------------------ sample data


def _sample_counts(db: Session, ctx, sample: dict) -> dict:
    counts = {k: len(_exists(db, ctx, m, sample.get(f"{k}_ids")))
              for k, m in (("contact", Contact), ("deal", Deal), ("task", CrmTask))}
    return {"present": any(counts.values()), "contacts": counts["contact"], "deals": counts["deal"],
            "tasks": counts["task"]}


def sample_present(db: Session, ctx) -> bool:
    row = state(db, ctx)
    return bool(row and row.sample and _sample_counts(db, ctx, row.sample)["present"])


def add_sample_data(db: Session, ctx) -> dict:
    """10 contacts, 3 deals and 2 tasks, all marked as sample. Does nothing while sample data is present."""
    from app.schemas.audience import ContactCreate
    from app.schemas.crm import DealCreate, TaskCreate
    from app.services.audience import contacts
    from app.services.crm import deals, work

    ctx.require(Perm.AUDIENCE_WRITE)
    ctx.require(Perm.CRM_WRITE)
    row = state(db, ctx, create=True)
    sample = dict(row.sample or {})
    if _sample_counts(db, ctx, sample)["present"]:
        return _sample_counts(db, ctx, sample)
    industry = row.industry or industry_for(db, ctx.application_id, ctx.organization) or "other"
    tag = db.scalar(select(Tag).where(Tag.application_id == ctx.application_id, func.lower(Tag.name) == SAMPLE_TAG))
    tag_created = False
    if tag is None:
        tag = Tag(organization_id=ctx.organization_id, application_id=ctx.application_id, name=SAMPLE_TAG,
                  color="amber")
        db.add(tag)
        db.flush()
        tag_created = True
    contact_ids: list[str] = []
    for (first, last), city in zip(SAMPLE_PEOPLE, SAMPLE_CITIES, strict=True):
        body = ContactCreate(first_name=first, last_name=f"{last} (sample)", city=city, source="Sample data",
                             email=f"{first}.{last}.sample@example.com".lower(), tag_ids=[tag.id])
        ok, out = _attempt(db, lambda b=body: contacts.create_contact(db, ctx, b))
        if ok:
            contact_ids.append(out.id)
    stages = []
    pipeline = None
    if contact_ids:
        deals.list_pipelines(db, ctx)  # makes sure the default pipeline exists
        pipeline = db.scalar(select(Pipeline).where(Pipeline.application_id == ctx.application_id,
                                                    Pipeline.is_default.is_(True)).limit(1))
    if pipeline is not None:
        stages = [s.id for s in db.scalars(select(PipelineStage).where(
            PipelineStage.pipeline_id == pipeline.id, PipelineStage.kind == "open").order_by(PipelineStage.position))]
    deal_ids: list[str] = []
    for i, (title, amount) in enumerate(SAMPLE_DEALS[industry]):
        if i >= len(contact_ids) or not stages:
            break
        body = DealCreate(title=f"[Sample] {title}", amount=amount, source="Sample data", contact_id=contact_ids[i],
                          pipeline_id=pipeline.id, stage_id=stages[min(i, len(stages) - 1)])
        ok, out = _attempt(db, lambda b=body: deals.create_deal(db, ctx, b))
        if ok:
            deal_ids.append(out.id)
    task_ids: list[str] = []
    terms = PACKS[industry]["terms"]
    due = utcnow().replace(microsecond=0) + timedelta(days=1)
    for i, title in enumerate((f"[Sample] Call {SAMPLE_PEOPLE[0][0]} about their {terms['lead']}",
                               f"[Sample] Confirm the {terms['meeting']} with {SAMPLE_PEOPLE[1][0]}")):
        if i >= len(contact_ids):
            break
        body = TaskCreate(title=title, type="call" if i == 0 else "meeting", due_at=due + timedelta(hours=i),
                          contact_id=contact_ids[i], deal_id=deal_ids[i] if i < len(deal_ids) else None,
                          notes="Sample task: remove sample data from the dashboard when you're done exploring.")
        ok, out = _attempt(db, lambda b=body: work.create_task(db, ctx, b))
        if ok:
            task_ids.append(out.id)
    row.sample = {"contact_ids": contact_ids, "deal_ids": deal_ids, "task_ids": task_ids, "tag_id": tag.id,
                  "tag_created": tag_created}
    audit_service.record(db, "onboarding.sample_added", actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=ctx.application_id,
                         target_type="application", target_id=ctx.application_id,
                         summary=f"Added sample data ({len(contact_ids)} contacts, {len(deal_ids)} deals, "
                                 f"{len(task_ids)} tasks)")
    return _sample_counts(db, ctx, row.sample)


def remove_sample_data(db: Session, ctx) -> dict:
    """Delete exactly the sample records this application's onboarding added (contacts only while still tagged
    "sample"), and the "sample" tag when onboarding created it and nothing else uses it."""
    ctx.require(Perm.AUDIENCE_WRITE)
    ctx.require(Perm.CRM_WRITE)
    row = state(db, ctx)
    sample = dict((row.sample if row else None) or {})
    removed = {"contacts": 0, "deals": 0, "tasks": 0}
    if not sample:
        return removed
    from app.services.audience import contacts
    from app.services.crm import deals, work

    app_id = ctx.application_id
    sample_tasks = _exists(db, ctx, CrmTask, sample.get("task_ids"))
    sample_deals = _exists(db, ctx, Deal, sample.get("deal_ids"))
    tag_id = sample.get("tag_id")
    # Only contacts that still carry the "sample" tag: one the user untagged has become theirs.
    sample_contacts = list(db.scalars(select(ContactTag.contact_id).where(
        ContactTag.application_id == app_id, ContactTag.tag_id == (tag_id or ""),
        ContactTag.contact_id.in_(_exists(db, ctx, Contact, sample.get("contact_ids")) or [""]))))
    # The user's own tasks on a sample deal or contact would go with it (cascade): unlink them first.
    db.execute(update(CrmTask).where(CrmTask.application_id == app_id, CrmTask.id.not_in(sample_tasks or [""]),
                                     CrmTask.deal_id.in_(sample_deals or [""])).values(deal_id=None))
    db.execute(update(CrmTask).where(CrmTask.application_id == app_id, CrmTask.id.not_in(sample_tasks or [""]),
                                     CrmTask.contact_id.in_(sample_contacts or [""])).values(contact_id=None))
    for tid in sample_tasks:
        ok, _ = _attempt(db, lambda i=tid: work.delete_task(db, ctx, i))
        removed["tasks"] += ok
    for did in sample_deals:
        ok, _ = _attempt(db, lambda i=did: deals.delete_deal(db, ctx, i))
        removed["deals"] += ok
    if sample_contacts:
        ok, n = _attempt(db, lambda: contacts.delete_contacts(db, ctx, sample_contacts))
        removed["contacts"] += n if ok else 0
    if tag_id and sample.get("tag_created"):
        tag = db.get(Tag, tag_id)
        in_use = db.scalar(select(func.count()).select_from(ContactTag).where(ContactTag.tag_id == tag_id)) or 0
        if tag is not None and tag.application_id == app_id and not in_use:
            db.delete(tag)
    row.sample = {}
    audit_service.record(db, "onboarding.sample_removed", actor_user_id=ctx.user.id if ctx.user else None,
                         organization_id=ctx.organization_id, application_id=app_id, target_type="application",
                         target_id=app_id, summary=f"Removed sample data ({removed['contacts']} contacts, "
                                                   f"{removed['deals']} deals, {removed['tasks']} tasks)")
    return removed


# ------------------------------------------------------------------ checklist dismissal


def checklist_hidden(db: Session, user_id: str | None, application_id: str) -> bool:
    if not user_id:
        return False
    return db.scalar(select(ChecklistDismissal.id).where(ChecklistDismissal.user_id == user_id,
                                                         ChecklistDismissal.application_id == application_id)) is not None


def set_checklist_hidden(db: Session, ctx, hidden: bool) -> bool:
    ctx.require(Perm.APP_READ)
    if ctx.user is None:
        return False
    row = db.scalar(select(ChecklistDismissal).where(ChecklistDismissal.user_id == ctx.user.id,
                                                     ChecklistDismissal.application_id == ctx.application_id))
    if hidden and row is None:
        db.add(ChecklistDismissal(user_id=ctx.user.id, application_id=ctx.application_id))
    elif not hidden and row is not None:
        db.delete(row)
    db.flush()
    return hidden
