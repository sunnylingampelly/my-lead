---
name: add-crm-event
description: Add a new CRM event kind to Lead Orbit (something that happened to a contact or deal, like "quote_sent" or "meeting_held") and connect it to every consumer - automation triggers, AI Team agents, webhooks/Zapier/Make, notifications and email alerts. Use when a feature should let other modules react to something.
---

# Adding a CRM event

A CRM event is one row in `crm_events`, written with `record_event()`. Several consumers read that log, and each
keeps its own list of the event kinds it understands. A new kind does nothing until you add it to those lists.

## 1. Record it
Record the event in the service where it happens, in the same transaction as the change:

```python
from app.services.crm.common import record_event

record_event(db, m.organization_id, m.application_id, "meeting_held", contact_id=m.contact_id,
             deal_id=deal_id, data={"meeting_id": m.id, "minutes": 12})
```

- Put only ids and small facts in `data`, never names, emails or message text. That keeps personal data out of
  the event log, which webhooks copy to other systems.
- Use the snake_case past tense of what happened: `quote_accepted`, `booking_no_show`.

## 2. Connect the consumers (each is one line)
| Consumer | File | What to add |
|---|---|---|
| Automation triggers | `backend/app/services/automation/graph.py` | the kind in `CRM_TRIGGERS`, and its label in `TRIGGER_NAMES` |
| Automation UI | `frontend/src/modules/automation/meta.ts` | the `TRIGGER_LABEL` entry and the `CRM_TRIGGERS` list |
| AI Team agents | `backend/app/services/ai_team/runner.py` | the kind in `CRM_EVENTS` |
| Webhooks (public) | `backend/app/services/developers/events.py` `CRM_KINDS`, `models/developers.py` `WEBHOOK_EVENTS`, `developers/webhooks.py` `EVENT_LABELS` | `"kind": "object.verb"` |
| Zapier / Make | `integrations/zapier/index.js`, `integrations/make/webhook.json` | a trigger for the new webhook event |

Skip a consumer only on purpose. For example, internal bookkeeping events don't become public webhooks.

## 3. Tell a person, if someone should act
- `notify(db, ..., type_="...")`: send it to the owner, never to the person who did the action.
- For it to reach email and push too, add the type to `ALERT_TYPES` in `backend/app/services/email_alerts.py`,
  under the right `CATEGORIES` key.
- Format times with `local_text(value, tz)` from `app/utils/time.py` (IST by default).

## 4. Test it
In `backend/tests/`, test that the action writes exactly one event with the expected `data`, and that each
consumer you connected accepts the kind (for example `assert "meeting_held" in CRM_TRIGGERS`). Then run the
`test-runner` agent.



