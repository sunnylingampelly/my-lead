"""The data processing agreement (DPA) template between a customer (Data Fiduciary) and Lead Orbit (Data Processor)
under India's DPDP Act 2023 and DPDP Rules 2025. The same text is kept in docs/DPDP_DPA_TEMPLATE.md
(render("[Customer legal name]")). A template to be reviewed by a lawyer; not legal advice."""
from app.core.config import settings

TEMPLATE = """# Data Processing Agreement (template)

> **This is a template, not legal advice.** It was prepared to help you start a conversation with your lawyer. Have
> it reviewed and adapted before anyone signs it. Clause references to the Digital Personal Data Protection Act, 2023
> ("Act") and the Digital Personal Data Protection Rules, 2025 ("Rules") reflect our reading of them and may need
> updating as the Data Protection Board of India issues guidance.

**Between**

1. **{customer}** ("Customer", the **Data Fiduciary**), and
2. **{app_name}** ("Provider", the **Data Processor**),

each a "Party". Effective date: `[date]`.

## 1. Purpose and scope

1.1 Customer uses the {app_name} service (forms, booking pages, website chat, CRM, email and voice campaigns,
automation and related features) to process personal data of its leads, customers and website visitors
("Data Principals").

1.2 Provider processes that personal data only on Customer's behalf and on Customer's documented instructions, as
a Data Processor engaged under section 8(2) of the Act. Customer decides the purposes and means of processing.

1.3 Annex A describes the categories of Data Principals, personal data and processing purposes.

## 2. Customer's responsibilities (Data Fiduciary)

2.1 Give Data Principals a notice that meets section 5 of the Act and Rule 3 (an itemised description of the
personal data, the specified purposes, and how to withdraw consent, exercise rights and complain to the Board).

2.2 Obtain consent that is free, specific, informed, unconditional and unambiguous, with a clear affirmative action
(section 6), or rely on another lawful ground under section 7, and keep evidence of it.

2.3 Not process personal data of children (under 18) or of persons with disabilities who have a lawful guardian
without verifiable consent as required by section 9 and Rules 10 and 11.

2.4 Respond to Data Principals' requests and grievances (sections 11 to 14, Rule 14), publish the contact details of
a person who can answer questions about processing (Rule 9), and decide retention periods.

## 3. Provider's obligations (Data Processor)

3.1 **Instructions.** Process personal data only to provide the service and on Customer's documented instructions
(including the settings Customer configures in the service), unless law requires otherwise; inform Customer if an
instruction appears to break the law.

3.2 **Confidentiality.** Ensure people authorised to process personal data are bound by confidentiality.

3.3 **Security safeguards.** Maintain reasonable security safeguards as described in Rule 6 and Annex B, including
encryption or equivalent measures, access control, logging and monitoring of access, backups, and contractual
safeguards with sub-processors.

3.4 **Logs.** Keep logs of processing for the periods required by Rules 6(1)(e) and 8(3) (at least one year), unless
another law requires otherwise, and then delete them.

3.5 **Assistance with rights.** Provide tools (consent ledger, data export, correction, erasure, consent withdrawal,
the "Manage my data" page and request queue) and reasonable assistance so Customer can answer Data Principals within
the periods Customer must meet.

3.6 **Personal data breach.** Notify Customer without undue delay, and in any case within `[24]` hours, after becoming
aware of a personal data breach affecting Customer's personal data, with the information Customer needs to inform
affected Data Principals and the Data Protection Board under Rule 7 (the Board's detailed report is due within
72 hours of Customer becoming aware). Provider will cooperate with Customer's investigation and mitigation.

3.7 **Sub-processors.** Use the sub-processors listed in Annex C. Give Customer `[30]` days' notice of a new
sub-processor, during which Customer may object. Impose data protection obligations on each sub-processor no less
protective than this Agreement and remain responsible for them.

3.8 **Transfers outside India.** Transfer personal data outside India only in line with section 16 of the Act and
Rule 15 and any restriction notified by the Central Government.

3.9 **Erasure and return.** On termination, or when Customer instructs, erase personal data (and have
sub-processors do so) within `[30]` days, after allowing Customer to export it, except where law requires
retention. Customer's retention policy settings in the service are instructions under this clause.

3.10 **Audit.** Make available information reasonably necessary to demonstrate compliance with this Agreement, and
allow audits by Customer or an independent auditor on `[30]` days' notice, at most once a year unless required by a
regulator or following a breach.

## 4. Liability and term

4.1 Liability is governed by the main services agreement between the Parties: `[reference]`.

4.2 This Agreement lasts as long as Provider processes personal data for Customer.

4.3 Governing law: the laws of India. Courts at `[city]` have jurisdiction.

## Annex A: Description of processing

- **Data Principals:** Customer's leads, prospects, customers, website visitors and chat users.
- **Personal data:** name, email, phone, company and job details, location, form answers, booking details, chat
  messages, call transcripts (if enabled), email engagement, consent records, hashed IP data, team notes.
- **Purposes:** capturing and managing leads; marketing and transactional messages Customer chooses to send;
  scheduling; analytics; other purposes Customer configures.
- **Duration:** the term of the service, plus retention set by Customer or required by law.

## Annex B: Security measures (summary)

- Encryption in transit (TLS) and encryption of secrets at rest; hashed identifiers for suppression lists.
- Role-based access, two-factor authentication for team members, audit log of administrative actions.
- Tenant isolation: every record is scoped to Customer's organization and workspace.
- Backups and recovery procedures; monitoring and logging of access.
- `[Add hosting provider, location and certifications]`

## Annex C: Sub-processors

| Sub-processor | Purpose | Location |
|---|---|---|
| `[Hosting provider]` | Infrastructure | `[India / other]` |
| `[Email delivery provider]` | Sending email | `[ ]` |
| Sarvam AI | Speech recognition and voices for AI calls (if used) | `[ ]` |
| Vobiz | Phone numbers bought in Lead Orbit, their calls, and the KYC for them (if used) | `[ ]` |
| OpenRouter | AI features (if used) | `[ ]` |
| `[Payment provider]` | Billing | India |

---
Signed for Customer: ____________________  Signed for Provider: ____________________
"""


def render(customer: str) -> str:
    return TEMPLATE.format(customer=customer or "[Customer legal name]", app_name=settings.APP_NAME)
