import { useEffect } from 'react'
import { createBrowserRouter, Link, Navigate, Outlet, useLocation, useParams, type RouteObject } from 'react-router-dom'
import { useOrganizations } from '@/api/queries'
import { FullPageSpinner } from '@/components/page'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/hooks/useAuth'
import { onApp, wrongHost } from '@/lib/hosts'
import { whiteLabel } from '@/lib/brand'
import { VoiceGate } from '@/modules/voice/VoiceGate'
import { useWorkspace } from '@/hooks/useWorkspace'
import { AdminGuard, CrmCrumbs } from './layoutRoutes'
import { RouteError } from '@/components/RouteError'
import {
  AcceptInvitePage, AccountPage, MyDayPage, SupportPage, SupportTicketPage, SiteAssistantEntry, SiteAssistantPage, AnalyticsPage, AppLayout, HomePage, MarketingLayout, PricingPage, BlogPage, BlogPostPage, ProductPage, ContactPage, TermsPage, RefundPolicyPage, PrivacyPolicyPage, LoginPage, ApplicationsPage, AppSettingsPage, AudienceOverviewPage, AuditLogPage, AutomationPage, BillingPage, ReferralsPage, ClientsPage, PublicReportPage, TransferPage, AuthorizePage, AgenciesPage, WhiteLabelPage,
  CampaignEditorPage, CampaignReportPage, CampaignsPage, ChatAnalyticsPage, ChatBotEditorPage, ChatBotsPage, ChatInboxPage, ChatSocialSetupPage, CompaniesPage,
  CompanyDetailPage, ContactProfilePage, ContactsPage, CreateApplicationPage, CreateOrganizationPage, CrmSettingsPage, DashboardPage, DealDetailPage,
  DealsPage, DevCallLogPage, DevelopersPage, AppIntegrationsPage, ReceptionistPage, NumbersPage, DomainsPage, DomainDetailPage, SitesPage, SiteEditorPage, PublicMeetPage, HostRoomPage, MeetingsPage, MeetingDetailPage, DevMailboxPage, EmailOverviewPage, FieldsPage, ForgotPasswordPage, FormDetailPage, FormsPage, ProspectsPage, SequenceDetailPage,
  BookingPageEditor, BookingsPage, SetupPackPage, ImportPage, LeadSourceDetailPage, LeadSourcesPage, LeadsPage, ListDetailPage, ListsPage, NewCampaignRoute, NewWorkflowFromLinkPage, OrgSettingsPage, RegisterPage, ReportsPage,
  ResetPasswordPage, SegmentBuilderPage, SegmentContactsPage, SegmentsPage, SendersPage,
  DltRegistrationPage, SuppressionPage, TagsPage, TasksPage, TeamPage,
  TemplateEditorPage, TemplatesPage, UnsubscribePage, ManageDataPage, VerifyEmailPage, VerifyEmailSentPage, VerifySenderPage, VoiceAgentEditorPage, VoiceAgentsPage,
  VoiceCampaignEditorPage, VoiceCampaignsPage, VoiceOverviewPage, VoiceReportPage, WorkflowBuilderPage,
  SuspenseOutlet, AgentsPage, AgentDetailPage, ApprovalsPage, IntegrationsPage, DevSlackLogPage,
  WhatsAppInboxPage, WhatsAppSetupPage, WhatsAppTemplatesPage, WhatsAppCampaignsPage, WhatsAppNewCampaignRoute, WhatsAppCampaignPage, WhatsAppJourneysPage, WhatsAppJourneyPage,
} from './pages'

/** Old links to a removed page (e.g. SMS) lead to the application overview. */
function ToAppOverview() {
  const { appId } = useParams()
  return <Navigate to={`/apps/${appId}`} replace />
}

function RequireAuth() {
  const { status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageSpinner />
  if (status === 'anonymous')
    return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  return <Outlet />
}

function GuestOnly() {
  const { status } = useAuth()
  if (status === 'loading') return <FullPageSpinner />
  if (status === 'authenticated') return <Navigate to="/workspace" replace />
  return <Outlet />
}

/** Sends a signed-in user to the right place: verification, onboarding or their last application. */
function HomeRedirect() {
  const { user } = useAuth()
  const orgs = useOrganizations()
  // "My workspace" in the admin console links here with ?workspace: then platform staff without an organization
  // of their own are offered to create one, instead of being sent back to the console.
  const wantsWorkspace = new URLSearchParams(useLocation().search).has('workspace')
  if (orgs.isLoading) return <FullPageSpinner />
  const list = orgs.data ?? []
  if (list.length === 0 && user?.platform_role && !wantsWorkspace) return <Navigate to="/admin" replace />
  if (list.length === 0) return <Navigate to={user?.email_verified ? '/onboarding/organization' : '/verify-email-sent'} replace />
  if (user?.last_application_id) return <Navigate to={`/apps/${user.last_application_id}`} replace />
  const org = list.find((o) => o.id === user?.last_organization_id) ?? list[0]!
  if (org.application_count === 0 && org.permissions.includes('apps.create'))
    return <Navigate to={`/onboarding/application?org=${org.id}`} replace />
  return <Navigate to={`/orgs/${org.id}/applications`} replace />
}

/**
 * The public marketing site's layout route. "/" is the home page for everyone, signed in or not, so the
 * website stays reachable; the workspace home is /workspace. On an app host or an agency's own address
 * "/" is the workspace instead, and the marketing chunk is not downloaded there.
 */
function HomeGate() {
  const { status } = useAuth()
  const { pathname } = useLocation()
  // An agency's own address (white label) has no Lead Orbit website: home is the workspace or the sign-in page.
  if (whiteLabel()) {
    if (status === 'loading') return <FullPageSpinner />
    if (pathname === '/' && status === 'authenticated') return <HomeRedirect />
    return <Navigate to="/login" replace />
  }
  // "/" is the website's home page, signed in or not (the header offers "Open workspace", which is /workspace).
  // Only on the app host of a split (app.leadorbit.si) is "/" the workspace or the sign-in page.
  if (pathname === '/' && onApp()) {
    if (status === 'loading') return <FullPageSpinner />
    if (status === 'authenticated') return <HomeRedirect />
    return <Navigate to="/login" replace />
  }
  return <MarketingLayout />
}

/**
 * Keeps each page on its own host when the website and the app are split (lib/hosts.ts): a workspace page
 * opened on the website moves to the app host, and a website page opened on the app host moves to the
 * website, with the same path, query and hash. Before leaving the website it waits for the session check,
 * which moves an older sign-in cookie to the shared one, so the person arrives signed in.
 */
function HostGate() {
  const { status } = useAuth()
  const { pathname, search, hash } = useLocation()
  const target = wrongHost(pathname, search, hash)
  const ready = !target || status !== 'loading'
  useEffect(() => {
    if (target && ready) window.location.replace(target)
  }, [target, ready])
  if (target) return <FullPageSpinner />
  return <SuspenseOutlet />
}

/** App-scoped pages need a resolved application. */
function AppScoped({ children }: { children: React.ReactNode }) {
  const { app } = useWorkspace()
  return app ? <>{children}</> : <FullPageSpinner />
}

/**
 * The old per-application billing address. Billing now lives in one place (the organization), so this
 * opens it filtered to the application, or the application overview (with its usage card) for people
 * who can see only this application.
 */
function AppBillingRedirect() {
  const { app, org, canOrg } = useWorkspace()
  if (!app || !org) return <FullPageSpinner />
  return <Navigate to={canOrg('billing.read') ? `/orgs/${org.id}/billing?app=${app.id}` : `/apps/${app.id}`} replace />
}

function NotFound() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
      <p className="text-sm font-semibold text-primary">404</p>
      <h1 className="text-2xl font-semibold tracking-tight">Page not found</h1>
      <p className="text-sm text-muted-foreground">The page you're looking for doesn't exist or has moved.</p>
      <Button asChild className="mt-3">
        <Link to="/workspace">Back to workspace</Link>
      </Button>
    </div>
  )
}

const routes: RouteObject[] = [
  {
    element: <GuestOnly />,
    children: [
      { path: '/login', element: <LoginPage /> },
      { path: '/register', element: <RegisterPage /> },
      { path: '/forgot-password', element: <ForgotPasswordPage /> },
    ],
  },
  { path: '/reset-password', element: <ResetPasswordPage /> },
  { path: '/verify-email', element: <VerifyEmailPage /> },
  { path: '/invite', element: <AcceptInvitePage /> },
  { path: '/m/:token', element: <PublicMeetPage /> },
  // A client report's share link (agencies), no login.
  { path: '/r/:token', element: <PublicReportPage /> },
  { path: '/dev/mailbox', element: <DevMailboxPage /> },
  { path: '/dev/calls', element: <DevCallLogPage /> },
  { path: '/dev/slack', element: <DevSlackLogPage /> },
  { path: '/verify-sender', element: <VerifySenderPage /> },
  { path: '/unsubscribe', element: <UnsubscribePage /> },
  { path: '/privacy/:key', element: <ManageDataPage /> },
  {
    element: <HomeGate />,
    children: [
      { path: '/', element: <HomePage /> },
      // The home page, even when signed in (preview, sharing).
      { path: '/welcome', element: <HomePage /> },
      { path: '/pricing', element: <PricingPage /> },
      { path: '/agencies', element: <AgenciesPage /> },
      { path: '/blog', element: <BlogPage /> },
      { path: '/blog/:slug', element: <BlogPostPage /> },
      { path: '/products/:slug', element: <ProductPage /> },
      // Policy pages (payment gateway requirements).
      { path: '/contact', element: <ContactPage /> },
      { path: '/terms', element: <TermsPage /> },
      { path: '/refund-policy', element: <RefundPolicyPage /> },
      { path: '/privacy-policy', element: <PrivacyPolicyPage /> },
    ],
  },
  {
    element: <RequireAuth />,
    children: [
      // The workspace home: the last application used, or onboarding (see HomeRedirect).
      { path: '/workspace', element: <HomeRedirect /> },
      { path: '/verify-email-sent', element: <VerifyEmailSentPage /> },
      { path: '/onboarding/organization', element: <CreateOrganizationPage /> },
      { path: '/onboarding/application', element: <CreateApplicationPage /> },
      { path: '/transfer/:token', element: <TransferPage /> },
      // Claude (or another MCP client) asks to connect: the Claude connector's OAuth consent page.
      { path: '/oauth/authorize', element: <AuthorizePage /> },
      {
        element: <AppLayout />,
        // Pages load lazily inside the layout, so the sidebar and header stay while a page's chunk loads.
        children: [{ element: <SuspenseOutlet />, children: [
          { path: '/apps/:appId', element: <AppScoped><DashboardPage /></AppScoped> },
          { path: '/apps/:appId/settings', element: <AppScoped><AppSettingsPage /></AppScoped> },
          { path: '/apps/:appId/domains', element: <AppScoped><DomainsPage /></AppScoped> },
          { path: '/apps/:appId/domains/:domainId', element: <AppScoped><DomainDetailPage /></AppScoped> },
          { path: '/apps/:appId/sites', element: <AppScoped><SitesPage /></AppScoped> },
          { path: '/apps/:appId/sites/:siteId', element: <AppScoped><SiteEditorPage /></AppScoped> },
          { path: '/apps/:appId/developers', element: <AppScoped><DevelopersPage /></AppScoped> },
          { path: '/apps/:appId/integrations', element: <AppScoped><AppIntegrationsPage /></AppScoped> },
          { path: '/apps/:appId/meetings', element: <AppScoped><MeetingsPage /></AppScoped> },
          { path: '/apps/:appId/meetings/:meetingId', element: <AppScoped><MeetingDetailPage /></AppScoped> },
          { path: '/apps/:appId/meetings/:meetingId/room', element: <AppScoped><HostRoomPage /></AppScoped> },
          { path: '/apps/:appId/audience', element: <AppScoped><AudienceOverviewPage /></AppScoped> },
          { path: '/apps/:appId/audience/contacts', element: <AppScoped><ContactsPage /></AppScoped> },
          { path: '/apps/:appId/audience/contacts/:contactId', element: <AppScoped><ContactProfilePage /></AppScoped> },
          { path: '/apps/:appId/audience/segments', element: <AppScoped><SegmentsPage /></AppScoped> },
          { path: '/apps/:appId/audience/segments/new', element: <AppScoped><SegmentBuilderPage /></AppScoped> },
          { path: '/apps/:appId/audience/segments/:segmentId', element: <AppScoped><SegmentBuilderPage /></AppScoped> },
          { path: '/apps/:appId/audience/segments/:segmentId/contacts', element: <AppScoped><SegmentContactsPage /></AppScoped> },
          { path: '/apps/:appId/audience/lists', element: <AppScoped><ListsPage /></AppScoped> },
          { path: '/apps/:appId/audience/lists/:listId', element: <AppScoped><ListDetailPage /></AppScoped> },
          { path: '/apps/:appId/audience/tags', element: <AppScoped><TagsPage /></AppScoped> },
          { path: '/apps/:appId/audience/fields', element: <AppScoped><FieldsPage /></AppScoped> },
          { path: '/apps/:appId/audience/import', element: <AppScoped><ImportPage /></AppScoped> },
          { path: '/apps/:appId/audience/import/:importId', element: <AppScoped><ImportPage /></AppScoped> },
          { path: '/apps/:appId/audience/suppression', element: <AppScoped><SuppressionPage /></AppScoped> },
          { path: '/apps/:appId/email', element: <AppScoped><EmailOverviewPage /></AppScoped> },
          { path: '/apps/:appId/email/campaigns', element: <AppScoped><CampaignsPage /></AppScoped> },
          { path: '/apps/:appId/email/campaigns/new', element: <AppScoped><NewCampaignRoute channel="email" /></AppScoped> },
          { path: '/apps/:appId/email/campaigns/:campaignId', element: <AppScoped><CampaignReportPage /></AppScoped> },
          { path: '/apps/:appId/email/campaigns/:campaignId/edit', element: <AppScoped><CampaignEditorPage /></AppScoped> },
          { path: '/apps/:appId/email/templates', element: <AppScoped><TemplatesPage /></AppScoped> },
          { path: '/apps/:appId/email/templates/:templateId', element: <AppScoped><TemplateEditorPage /></AppScoped> },
          { path: '/apps/:appId/email/senders', element: <AppScoped><SendersPage /></AppScoped> },
          // SMS is not offered: old SMS links lead to the application overview.
          { path: '/apps/:appId/sms', element: <ToAppOverview /> },
          { path: '/apps/:appId/sms/*', element: <ToAppOverview /> },
          { path: '/apps/:appId/voice', element: <AppScoped><VoiceGate><VoiceOverviewPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/campaigns', element: <AppScoped><VoiceGate><VoiceCampaignsPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/receptionist', element: <AppScoped><VoiceGate><ReceptionistPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/campaigns/new', element: <AppScoped><VoiceGate><NewCampaignRoute channel="voice" /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/campaigns/:campaignId', element: <AppScoped><VoiceGate><VoiceReportPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/campaigns/:campaignId/edit', element: <AppScoped><VoiceGate><VoiceCampaignEditorPage /></VoiceGate></AppScoped> },
          // Voice campaigns are AI calls only: the old audio library leads to the voice overview.
          { path: '/apps/:appId/voice/audio', element: <Navigate to=".." relative="path" replace /> },
          { path: '/apps/:appId/voice/numbers', element: <AppScoped><VoiceGate><NumbersPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/callers', element: <Navigate to="../numbers" relative="path" replace /> },
          { path: '/apps/:appId/voice/agents', element: <AppScoped><VoiceGate><VoiceAgentsPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/agents/:agentId', element: <AppScoped><VoiceGate><VoiceAgentEditorPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/voice/registration', element: <AppScoped><VoiceGate><DltRegistrationPage /></VoiceGate></AppScoped> },
          { path: '/apps/:appId/prospects', element: <AppScoped><ProspectsPage /></AppScoped> },
          { path: '/apps/:appId/prospects/sequences/:sequenceId', element: <AppScoped><SequenceDetailPage /></AppScoped> },
          { path: '/apps/:appId/forms', element: <AppScoped><FormsPage /></AppScoped> },
          { path: '/apps/:appId/forms/:formId', element: <AppScoped><FormDetailPage /></AppScoped> },
          { path: '/apps/:appId/onboarding', element: <AppScoped><SetupPackPage /></AppScoped> },
          { path: '/apps/:appId/lead-sources', element: <AppScoped><LeadSourcesPage /></AppScoped> },
          { path: '/apps/:appId/lead-sources/:sourceId', element: <AppScoped><LeadSourceDetailPage /></AppScoped> },
          { path: '/apps/:appId/bookings', element: <AppScoped><BookingsPage /></AppScoped> },
          { path: '/apps/:appId/bookings/pages/:pageId', element: <AppScoped><BookingPageEditor /></AppScoped> },
          { path: '/apps/:appId/chat', element: <AppScoped><ChatAnalyticsPage /></AppScoped> },
          { path: '/apps/:appId/chat/inbox', element: <AppScoped><ChatInboxPage /></AppScoped> },
          { path: '/apps/:appId/chat/social', element: <AppScoped><ChatSocialSetupPage /></AppScoped> },
          { path: '/apps/:appId/chat/bots', element: <AppScoped><ChatBotsPage /></AppScoped> },
          { path: '/apps/:appId/chat/bots/:botId', element: <AppScoped><ChatBotEditorPage /></AppScoped> },
          { path: '/apps/:appId/whatsapp', element: <AppScoped><WhatsAppInboxPage /></AppScoped> },
          { path: '/apps/:appId/whatsapp/setup', element: <AppScoped><WhatsAppSetupPage /></AppScoped> },
          { path: '/apps/:appId/whatsapp/templates', element: <AppScoped><WhatsAppTemplatesPage /></AppScoped> },
          { path: '/apps/:appId/whatsapp/campaigns', element: <AppScoped><WhatsAppCampaignsPage /></AppScoped> },
          { path: '/apps/:appId/whatsapp/campaigns/new', element: <AppScoped><WhatsAppNewCampaignRoute /></AppScoped> },
          { path: '/apps/:appId/whatsapp/campaigns/:campaignId', element: <AppScoped><WhatsAppCampaignPage /></AppScoped> },
          { path: '/apps/:appId/whatsapp/journeys', element: <AppScoped><WhatsAppJourneysPage /></AppScoped> },
          { path: '/apps/:appId/whatsapp/journeys/:workflowId', element: <AppScoped><WhatsAppJourneyPage /></AppScoped> },
          { path: '/apps/:appId/automation', element: <AppScoped><AutomationPage /></AppScoped> },
          { path: '/apps/:appId/analytics', element: <AppScoped><AnalyticsPage /></AppScoped> },
          { path: '/apps/:appId/billing', element: <AppBillingRedirect /> },
          { path: '/apps/:appId/automation/new', element: <AppScoped><NewWorkflowFromLinkPage /></AppScoped> },
          { path: '/apps/:appId/automation/:workflowId', element: <AppScoped><WorkflowBuilderPage /></AppScoped> },
          { path: '/apps/:appId/ai', element: <Navigate to="agents" replace /> },
          { path: '/apps/:appId/ai/agents', element: <AppScoped><AgentsPage /></AppScoped> },
          { path: '/apps/:appId/ai/agents/:agentId', element: <AppScoped><AgentDetailPage /></AppScoped> },
          { path: '/apps/:appId/ai/approvals', element: <AppScoped><ApprovalsPage /></AppScoped> },
          { path: '/apps/:appId/ai/integrations', element: <AppScoped><IntegrationsPage /></AppScoped> },
          { path: '/apps/:appId/crm', element: <Navigate to="deals" replace /> },
          {
            element: <CrmCrumbs />,
            children: [
              { path: '/apps/:appId/crm/deals', element: <AppScoped><DealsPage /></AppScoped> },
              { path: '/apps/:appId/crm/deals/:dealId', element: <AppScoped><DealDetailPage /></AppScoped> },
              { path: '/apps/:appId/crm/leads', element: <AppScoped><LeadsPage /></AppScoped> },
              { path: '/apps/:appId/crm/companies', element: <AppScoped><CompaniesPage /></AppScoped> },
              { path: '/apps/:appId/crm/companies/:companyId', element: <AppScoped><CompanyDetailPage /></AppScoped> },
              { path: '/apps/:appId/crm/today', element: <AppScoped><MyDayPage /></AppScoped> },
          { path: '/apps/:appId/crm/tasks', element: <AppScoped><TasksPage /></AppScoped> },
              { path: '/apps/:appId/crm/reports', element: <AppScoped><ReportsPage /></AppScoped> },
              { path: '/apps/:appId/crm/settings', element: <AppScoped><CrmSettingsPage /></AppScoped> },
            ],
          },
          { path: '/orgs/:orgId/applications', element: <ApplicationsPage /> },
          { path: '/orgs/:orgId/team', element: <TeamPage /> },
          { path: '/orgs/:orgId/settings', element: <OrgSettingsPage /> },
          { path: '/orgs/:orgId/audit-log', element: <AuditLogPage /> },
          { path: '/orgs/:orgId/billing', element: <BillingPage /> },
          { path: '/orgs/:orgId/referrals', element: <ReferralsPage /> },
          { path: '/orgs/:orgId/clients', element: <ClientsPage /> },
          { path: '/orgs/:orgId/white-label', element: <WhiteLabelPage /> },
          { path: '/account', element: <AccountPage /> },
          { path: '/support', element: <SupportPage /> },
          { path: '/support/:ticketId', element: <SupportTicketPage /> },
          { path: '/admin', element: <AdminGuard /> },
          { path: '/admin/assistant', element: <SiteAssistantEntry /> },
          { path: '/admin/assistant/:appId/:botId', element: <AppScoped><SiteAssistantPage /></AppScoped> },
        ] }],
      },
    ],
  },
  { path: '*', element: <NotFound /> },
]

// The outer Suspense covers pages outside the app layout (sign-in, onboarding, public pages). A chunk that
// fails to load throws to RouteError like any other route error.
export const router = createBrowserRouter([{ errorElement: <RouteError />, element: <HostGate />, children: routes }])
