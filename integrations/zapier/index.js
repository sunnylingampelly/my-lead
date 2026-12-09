/*
 * Lead Orbit app for Zapier (zapier-platform-core, CLI app). See README.md to build and publish it.
 *
 * Auth: a Lead Orbit API key (Settings > API & webhooks, read + write) sent as "Authorization: Bearer <key>".
 * Triggers are REST hooks: turning a Zap on calls POST /hooks {target_url, event}; turning it off calls
 * DELETE /hooks/{id}. Sample data comes from GET /hooks/samples/{event} (recent real events, or a made-up one).
 */
const zapier = require('zapier-platform-core')

const BASE = process.env.LEAD_ORBIT_API_URL || 'https://leadorbit.si/api/public/v1'

// ------------------------------------------------------------------ authentication

const authentication = {
  type: 'custom',
  fields: [
    {
      key: 'api_key',
      label: 'API key',
      required: true,
      type: 'password',
      helpText:
        'In Lead Orbit open the application, then Settings > API & webhooks > New API key. Choose **Read and write**. Keys start with `lo_live_`. (API access is on the Pro plan.)',
    },
  ],
  test: { url: `${BASE}/me` },
  connectionLabel: '{{json.application.name}} ({{json.organization.name}})',
}

const addAuth = (request, z, bundle) => {
  if (bundle.authData && bundle.authData.api_key) request.headers.Authorization = `Bearer ${bundle.authData.api_key}`
  request.headers['User-Agent'] = 'LeadOrbit-Zapier/1.0'
  return request
}

const handleErrors = (response, z) => {
  if (response.status === 401) throw new z.errors.RefreshAuthError('Your Lead Orbit API key was revoked or is wrong. Reconnect the account.')
  if (response.status >= 400) {
    let msg = `Lead Orbit answered ${response.status}`
    try {
      const err = JSON.parse(response.content).error
      if (err && err.message) msg = err.message
    } catch (e) {
      /* not JSON */
    }
    throw new z.errors.Error(msg, response.status === 429 ? 'Throttled' : 'ApiError', response.status)
  }
  return response
}

// ------------------------------------------------------------------ triggers (REST hooks)

/** Flattens an event envelope so fields are easy to map: {id, type, created_at, ...data}. */
const flatten = (ev) => ({ id: ev.id, event: ev.type, created_at: ev.created_at, ...(ev.data || {}) })

const hookTrigger = (key, event, noun, label, description) => ({
  key,
  noun,
  display: { label, description },
  operation: {
    type: 'hook',
    performSubscribe: async (z, bundle) => {
      const r = await z.request({ method: 'POST', url: `${BASE}/hooks`, body: { target_url: bundle.targetUrl, event, source: 'Zapier' } })
      return r.data
    },
    performUnsubscribe: async (z, bundle) => {
      await z.request({ method: 'DELETE', url: `${BASE}/hooks/${bundle.subscribeData.id}` })
      return {}
    },
    perform: (z, bundle) => [flatten(bundle.cleanedRequest)],
    performList: async (z, bundle) => {
      const r = await z.request({ url: `${BASE}/hooks/samples/${event}` })
      return r.data.map(flatten)
    },
    sample: { id: 'evt_sample', event, created_at: '2026-12-10T09:30:00+00:00' },
  },
})

const triggers = [
  hookTrigger('new_contact', 'contact.created', 'Contact', 'New Contact', 'Triggers when a contact is added in Lead Orbit (any source).'),
  hookTrigger('updated_contact', 'contact.updated', 'Contact', 'Updated Contact', 'Triggers when a contact changes or gets a tag.'),
  hookTrigger('new_form_submission', 'form.submitted', 'Submission', 'New Form Submission', 'Triggers when someone submits a Lead Orbit form.'),
  hookTrigger('new_lead', 'lead.received', 'Lead', 'New Lead from a Lead Source', 'Triggers when a lead arrives from IndiaMART, JustDial, Facebook lead ads or another lead source.'),
  hookTrigger('new_booking', 'booking.created', 'Booking', 'New Booking', 'Triggers when someone books a time on a booking page.'),
  hookTrigger('booking_rescheduled', 'booking.rescheduled', 'Booking', 'Booking Rescheduled', 'Triggers when a booking moves to a new time.'),
  hookTrigger('booking_cancelled', 'booking.cancelled', 'Booking', 'Booking Cancelled', 'Triggers when a booking is cancelled.'),
  hookTrigger('new_deal', 'deal.created', 'Deal', 'New Deal', 'Triggers when a deal is created.'),
  hookTrigger('deal_stage_changed', 'deal.stage_changed', 'Deal', 'Deal Stage Changed', 'Triggers when a deal moves to another stage.'),
  hookTrigger('deal_won', 'deal.won', 'Deal', 'Deal Won', 'Triggers when a deal is won.'),
  hookTrigger('deal_lost', 'deal.lost', 'Deal', 'Deal Lost', 'Triggers when a deal is lost.'),
  hookTrigger('quote_accepted', 'quote.accepted', 'Quote', 'Quote Accepted', 'Triggers when a buyer accepts a quotation.'),
  hookTrigger('payment_received', 'payment.received', 'Payment', 'Payment Received', 'Triggers when your team confirms a UPI payment.'),
]

// Dropdown helpers (hidden triggers).
const listTrigger = (key, noun, path, mapItem) => ({
  key,
  noun,
  display: { label: `List ${noun}s`, description: `Lists ${noun.toLowerCase()}s for dropdowns.`, hidden: true },
  operation: {
    perform: async (z) => {
      const r = await z.request({ url: `${BASE}${path}` })
      return r.data.items.map(mapItem)
    },
  },
})

triggers.push(
  listTrigger('list_lists', 'List', '/lists', (l) => ({ id: l.id, name: l.name })),
  listTrigger('list_pipelines', 'Pipeline', '/pipelines', (p) => ({ id: p.id, name: p.name })),
)

// ------------------------------------------------------------------ actions

const contactFields = [
  { key: 'email', label: 'Email' },
  { key: 'phone', label: 'Phone', helpText: 'With country code (+91...). Without one, the application’s country is assumed.' },
  { key: 'first_name', label: 'First name' },
  { key: 'last_name', label: 'Last name' },
  { key: 'company', label: 'Company' },
  { key: 'city', label: 'City' },
  { key: 'state', label: 'State' },
  { key: 'country', label: 'Country' },
  { key: 'source', label: 'Source', helpText: 'Where the lead came from, e.g. "Zapier: Typeform".' },
  { key: 'tags', label: 'Tags', list: true },
]

const pick = (data, keys) => {
  const out = {}
  for (const k of keys) if (data[k] !== undefined && data[k] !== null && data[k] !== '') out[k] = data[k]
  return out
}

const creates = [
  {
    key: 'upsert_contact',
    noun: 'Contact',
    display: { label: 'Create or Update Contact', description: 'Adds a contact, or updates the one with the same email or phone.' },
    operation: {
      inputFields: contactFields,
      perform: async (z, bundle) => {
        const body = pick(bundle.inputData, contactFields.map((f) => f.key))
        if (!body.email && !body.phone) throw new z.errors.Error('Give an email or a phone number', 'InvalidData', 400)
        const r = await z.request({ method: 'POST', url: `${BASE}/contacts`, body })
        return r.data
      },
      sample: { id: '00000000-0000-4000-8000-000000000001', email: 'priya@example.com', created: true },
    },
  },
  {
    key: 'add_to_list',
    noun: 'List member',
    display: { label: 'Add Contact to List', description: 'Adds a contact to a static list (for email campaigns).' },
    operation: {
      inputFields: [
        { key: 'list_id', label: 'List', required: true, dynamic: 'list_lists.id.name' },
        { key: 'contact_id', label: 'Contact ID', required: true, helpText: 'From a trigger or the Create or Update Contact step.' },
      ],
      perform: async (z, bundle) => {
        const r = await z.request({ method: 'POST', url: `${BASE}/lists/${bundle.inputData.list_id}/contacts`, body: { contact_ids: [bundle.inputData.contact_id] } })
        return r.data
      },
      sample: { added: 1 },
    },
  },
  {
    key: 'create_deal',
    noun: 'Deal',
    display: { label: 'Create Deal', description: 'Creates a deal in a pipeline (the first stage unless you choose one).' },
    operation: {
      inputFields: [
        { key: 'title', label: 'Title', required: true },
        { key: 'amount', label: 'Amount', type: 'number' },
        { key: 'currency', label: 'Currency', choices: ['INR', 'USD'], default: 'INR' },
        { key: 'pipeline_id', label: 'Pipeline', dynamic: 'list_pipelines.id.name' },
        { key: 'contact_id', label: 'Contact ID' },
        { key: 'source', label: 'Source' },
      ],
      perform: async (z, bundle) => {
        const body = pick(bundle.inputData, ['title', 'amount', 'currency', 'pipeline_id', 'contact_id', 'source'])
        const r = await z.request({ method: 'POST', url: `${BASE}/deals`, body })
        return r.data
      },
      sample: { id: '00000000-0000-4000-8000-000000000002', title: 'New deal', status: 'open' },
    },
  },
  {
    key: 'create_task',
    noun: 'Task',
    display: { label: 'Create Task', description: 'Creates a follow-up task (call, email, meeting...).' },
    operation: {
      inputFields: [
        { key: 'title', label: 'Title', required: true },
        { key: 'type', label: 'Type', choices: ['call', 'email', 'meeting', 'follow_up', 'todo'], default: 'todo' },
        { key: 'due_at', label: 'Due', type: 'datetime' },
        { key: 'notes', label: 'Notes', type: 'text' },
        { key: 'contact_id', label: 'Contact ID' },
        { key: 'deal_id', label: 'Deal ID' },
      ],
      perform: async (z, bundle) => {
        const r = await z.request({ method: 'POST', url: `${BASE}/tasks`, body: pick(bundle.inputData, ['title', 'type', 'due_at', 'notes', 'contact_id', 'deal_id']) })
        return r.data
      },
      sample: { id: '00000000-0000-4000-8000-000000000003', title: 'Call back' },
    },
  },
  {
    key: 'add_note',
    noun: 'Note',
    display: { label: 'Add Note to Contact', description: 'Adds a note to a contact’s timeline.' },
    operation: {
      inputFields: [
        { key: 'contact_id', label: 'Contact ID', required: true },
        { key: 'body', label: 'Note', required: true, type: 'text' },
      ],
      perform: async (z, bundle) => {
        const r = await z.request({ method: 'POST', url: `${BASE}/contacts/${bundle.inputData.contact_id}/notes`, body: { body: bundle.inputData.body } })
        return r.data
      },
      sample: { id: '00000000-0000-4000-8000-000000000004', body: 'Called, interested' },
    },
  },
]

// ------------------------------------------------------------------ searches

const searches = [
  {
    key: 'find_contact',
    noun: 'Contact',
    display: { label: 'Find Contact', description: 'Finds a contact by email or phone.' },
    operation: {
      inputFields: [
        { key: 'email', label: 'Email' },
        { key: 'phone', label: 'Phone' },
      ],
      perform: async (z, bundle) => {
        const params = pick(bundle.inputData, ['email', 'phone'])
        const r = await z.request({ url: `${BASE}/contacts`, params: { ...params, page_size: 1 } })
        return r.data.items
      },
      sample: { id: '00000000-0000-4000-8000-000000000001', email: 'priya@example.com' },
    },
  },
]

const keyed = (arr) => Object.fromEntries(arr.map((x) => [x.key, x]))

module.exports = {
  version: require('./package.json').version,
  platformVersion: zapier.version,
  authentication,
  beforeRequest: [addAuth],
  afterResponse: [handleErrors],
  triggers: keyed(triggers),
  creates: keyed(creates),
  searches: keyed(searches),
  searchOrCreates: {
    find_contact: { key: 'find_contact', display: { label: 'Find or Create Contact', description: 'Finds a contact, or creates it.' }, search: 'find_contact', create: 'upsert_contact' },
  },
}
