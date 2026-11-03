import { lazy, Suspense, useEffect, useState } from 'react';
import { Routes, Route, Navigate, useNavigate } from 'react-router-dom';
import { useApp } from './context/AppContext';
import { clearTokens, getAccessToken, onAuthFailure, resumeSession } from './services/api';
import { clearFounderScopedState } from './services/founderScope';
import { startDevSession } from './services/auth';
import { setPresenceHint } from './services/presenceHint';
import { supabaseConfigured, WAITLIST_URL } from './services/supabaseConfig';
import { resolveLandingPath } from './services/journey';
import { loadChunk } from './utils/loadChunk';
import AccountBlockedGate from './components/AccountBlockedGate';
import ErrorBoundary from './components/ErrorBoundary';
import LaunchGate from './components/LaunchGate';
import RequireAuth from './components/RequireAuth';
import RequireProfile from './components/RequireProfile';
import RouteTitle from './components/RouteTitle';
import SplashScreen from './components/SplashScreen';
import Toast from './components/ui/Toast';
import CookieBanner from './components/CookieBanner';

/* Login stays in the main chunk: it is the entry point, and a lazy boundary on
   it would trade a 30 kB saving for a blank frame on the very first paint.
   Everything below is behind a route the visitor navigates to, so its chunk
   downloads while they are still reading the page before it. This took the
   initial bundle from 827 kB to a fraction of that -- see the route chunks in
   `npm run build`. */
import GuidedLayout from './layouts/GuidedLayout';
import Login from './pages/guided/Login';
import NotFound from './pages/NotFound';

const PlatformLayout = lazy(() => loadChunk(() => import('./layouts/PlatformLayout')));

const Resume = lazy(() => loadChunk(() => import('./pages/guided/Resume')));
const Expectation = lazy(() => loadChunk(() => import('./pages/guided/Expectation')));
const Welcome = lazy(() => loadChunk(() => import('./pages/guided/Welcome')));
const AllyIntro = lazy(() => loadChunk(() => import('./pages/guided/AllyIntro')));
const ProfileBuild = lazy(() => loadChunk(() => import('./pages/guided/ProfileBuild')));
const Tour = lazy(() => loadChunk(() => import('./pages/guided/Tour')));
const Summary = lazy(() => loadChunk(() => import('./pages/guided/Summary')));
const Validate = lazy(() => loadChunk(() => import('./pages/guided/Validate')));
const Problem = lazy(() => loadChunk(() => import('./pages/guided/Problem')));

const Dashboard = lazy(() => loadChunk(() => import('./pages/Dashboard')));
/* The authenticated landing destination: Ally's conversation, inside the
   workspace. Lazy like every other /app route -- it sits behind PlatformLayout,
   whose own chunk has to arrive first either way. */
const AllyStart = lazy(() => loadChunk(() => import('./pages/AllyStart')));
const AllyChat = lazy(() => loadChunk(() => import('./pages/AllyChat')));
const DiagnosisChat = lazy(() => loadChunk(() => import('./pages/DiagnosisChat')));
const FounderDnaChat = lazy(() => loadChunk(() => import('./pages/FounderDnaChat')));
const CurrentProblemChat = lazy(() => loadChunk(() => import('./pages/CurrentProblemChat')));
const Thinking = lazy(() => loadChunk(() => import('./pages/Thinking')));
const FounderProfile = lazy(() => loadChunk(() => import('./pages/FounderProfile')));
const FounderDNA = lazy(() => loadChunk(() => import('./pages/FounderDNA')));
const VisionPage = lazy(() => loadChunk(() => import('./pages/VisionPage')));
const JourneyPage = lazy(() => loadChunk(() => import('./pages/JourneyPage')));
const AchievementsPage = lazy(() => loadChunk(() => import('./pages/AchievementsPage')));
const GoalsPage = lazy(() => loadChunk(() => import('./pages/GoalsPage')));
const RecommendationsPage = lazy(() => loadChunk(() => import('./pages/RecommendationsPage')));
const FrameworksPage = lazy(() => loadChunk(() => import('./pages/FrameworksPage')));
const FrameworkDetail = lazy(() => loadChunk(() => import('./pages/FrameworkDetail')));
const KnowledgePage = lazy(() => loadChunk(() => import('./pages/KnowledgePage')));
const BusinessDNA = lazy(() => loadChunk(() => import('./pages/BusinessDNA')));
const NextSteps = lazy(() => loadChunk(() => import('./pages/NextSteps')));
const DiscoveryCall = lazy(() => loadChunk(() => import('./pages/DiscoveryCall')));
const PlanYourDay = lazy(() => loadChunk(() => import('./pages/PlanYourDay')));
const KnowMyEnergy = lazy(() => loadChunk(() => import('./pages/KnowMyEnergy')));
const Report = lazy(() => loadChunk(() => import('./pages/Report')));
const Billing = lazy(() => loadChunk(() => import('./pages/Billing')));
const HelpSupport = lazy(() => loadChunk(() => import('./pages/HelpSupport')));
const Feedback = lazy(() => loadChunk(() => import('./pages/Feedback')));
const TermsOfService = lazy(() => loadChunk(() => import('./pages/TermsOfService')));
const PrivacyPolicy = lazy(() => loadChunk(() => import('./pages/PrivacyPolicy')));
const AwsMarketplaceLink = lazy(() => loadChunk(() => import('./pages/AwsMarketplaceLink')));

// Admin Panel — internal only. Access is decided by the backend (/admin/me);
// AdminLayout renders an access error for anyone the server does not recognise.
const AdminLayout = lazy(() => loadChunk(() => import('./pages/admin/AdminLayout')));
const AdminDashboard = lazy(() => loadChunk(() => import('./pages/admin/AdminDashboard')));
const AdminUsers = lazy(() => loadChunk(() => import('./pages/admin/AdminUsers')));
const AdminUserDetail = lazy(() => loadChunk(() => import('./pages/admin/AdminUserDetail')));
const AdminAuditLog = lazy(() => loadChunk(() => import('./pages/admin/AdminAuditLog')));
const AdminSystem = lazy(() => loadChunk(() => import('./pages/admin/AdminSystem')));
const AdminCoupons = lazy(() => loadChunk(() => import('./pages/admin/AdminCoupons')));
const AdminUsage = lazy(() => loadChunk(() => import('./pages/admin/AdminUsage')));
const AdminAISpend = lazy(() => loadChunk(() => import('./pages/admin/AdminAISpend')));
const AdminCalls = lazy(() => loadChunk(() => import('./pages/admin/AdminCalls')));
const AdminWaitlist = lazy(() => loadChunk(() => import('./pages/admin/AdminWaitlist')));
const AdminPrivacy = lazy(() => loadChunk(() => import('./pages/admin/AdminPrivacy')));
const AdminFeedback = lazy(() => loadChunk(() => import('./pages/admin/AdminFeedback')));
const AdminLaunch = lazy(() => loadChunk(() => import('./pages/admin/AdminLaunch')));

/* Show splash only once per session (won't replay on route changes).
   Wrapped because storage access throws outright -- not returns null -- in
   Safari's Lock Mode and in any embedded/third-party context where cookies are
   blocked. At module scope that exception escapes before React mounts, so the
   whole app renders a blank page rather than just losing the splash. */
function splashAlreadyShown() {
  try {
    return sessionStorage.getItem('splashShown') === 'true';
  } catch {
    return true;
  }
}

/* The landing site's /go/login redirect sends founders here as
   /guided/login?from=landing. That, and only that, is the arrival the splash
   marks: a direct visit, a bookmark, a refresh or a link from an email gets
   the page straight away. Read once at mount, then taken back out of the URL
   so that a refresh, a copied link or the back button does not carry the mark
   around -- it describes an arrival, not an address. */
const ARRIVAL_KEY = 'from';
const ARRIVAL_FROM_LANDING = 'landing';

function arrivedFromLanding() {
  try {
    return new URLSearchParams(window.location.search).get(ARRIVAL_KEY) === ARRIVAL_FROM_LANDING;
  } catch {
    return false;
  }
}

function dropArrivalMark() {
  try {
    const url = new URL(window.location.href);
    if (!url.searchParams.has(ARRIVAL_KEY)) return;
    url.searchParams.delete(ARRIVAL_KEY);
    /* history.state is React Router's; the hash may be an invite's #email=. Both kept. */
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
  } catch {
    /* the mark stays in the address bar; nothing else reads it */
  }
}

/* Route chunks are small and served from the same origin, so this is visible
   for a frame or two at most -- long enough to avoid a flash of nothing, short
   enough that a spinner would be more distracting than the blank it replaces. */
function RouteFallback() {
  return <div style={{ minHeight: '100dvh', background: 'var(--color-forest-night, #06140d)' }} />;
}

/* The platform has no public page of its own any more. Its public face -- and
   the only way to get an account -- is the waitlist at join.goxlally.ai, so the
   root sends a founder with a session into Ally's conversation and everyone
   else to the waitlist site. Someone who searched "GoXL Ally" and typed this domain
   lands where they can actually do something. (The marketing landing that
   used to live here duplicated join.goxlally.ai, and every one of its buttons
   led to sign-in anyway.)

   "No access token" is not "no session": the token lives 30 minutes, the
   refresh cookie 30 days. A founder who was here yesterday and types the
   domain again must not be bounced to a marketing site, so the cookie is
   tried first -- the same resume RequireAuth does for /app -- and only a
   genuine stranger is redirected. Sign-in itself stays at /guided/login,
   reached from the invite email and the waitlist site's "Log in". */
function HomeGate() {
  const [status, setStatus] = useState(() => (getAccessToken() ? 'in' : 'checking'));
  /* Null until the journey state has been read. The same rule sign-in uses --
     see services/journey.js::landingPath -- so typing the domain and signing
     in land a founder in the same place. */
  const [to, setTo] = useState(null);

  useEffect(() => {
    if (status !== 'checking') return undefined;
    let cancelled = false;
    resumeSession().then((founder) => {
      if (cancelled) return;
      if (founder) setStatus('in');
      else window.location.replace(WAITLIST_URL);
    });
    return () => { cancelled = true; };
  }, [status]);

  useEffect(() => {
    if (status !== 'in') return undefined;
    let cancelled = false;
    resolveLandingPath().then((path) => { if (!cancelled) setTo(path); });
    return () => { cancelled = true; };
  }, [status]);

  if (status === 'in' && to) return <Navigate to={to} replace />;
  // One round-trip, then either the dashboard or another site: a blank frame,
  // not a spinner, for the same reason RequireAuth gives.
  return <RouteFallback />;
}

export default function App() {
  const { toast } = useApp();
  const [showSplash, setShowSplash] = useState(
    /* Only for a founder who has just come over from the landing site by way
       of its Sign in button -- see arrivedFromLanding. Once per session on top
       of that, so going back to the landing site and returning does not
       replay it. */
    () => !splashAlreadyShown() && arrivedFromLanding(),
  );
  useEffect(() => { dropArrivalMark(); }, []);
  const navigate = useNavigate();

  // A session that can't be recovered (no refresh token, or the server rejects
  // it) used to fail every request silently on whatever page the founder was
  // on -- each page showing its own generic "couldn't reach the server"
  // message, which reads as a network problem rather than "please sign in
  // again." This sends them to login instead, which is what actually fixes it.
  useEffect(() => {
    onAuthFailure(async () => {
      /* Local development has no Supabase, so "sign in again" means clicking
         through the login page to re-mint the same dev session -- which is
         exactly what happens automatically here instead. Access tokens last 30
         minutes, and walking the guided flow at reading speed takes longer than
         that, so without this a founder gets dumped back at login mid-journey
         and loses their place. Never runs in production, where Supabase is
         configured and a real sign-in is genuinely required. */
      if (!supabaseConfigured) {
        try {
          if (await startDevSession()) return;
        } catch { /* fall through to the real sign-out below */ }
      }
      clearTokens();
      setPresenceHint('out');
      /* The SAME clear-down the Sign Out button runs. This path used to clear
         strictly less -- the tokens and the identity cache, but none of the
         module-level caches -- and since it ends in an SPA navigate() with no
         page reload, an expired session left the next founder to sign in in
         this tab holding the previous one's profile-complete verdict (which
         RequireProfile gates on), call quote, drafts and re-consent snooze.
         Two sign-out paths must not forget different amounts. */
      clearFounderScopedState();
      navigate('/guided/login', { replace: true });
    });
  }, [navigate]);

  const handleSplashDone = () => {
    try { sessionStorage.setItem('splashShown', 'true'); } catch { /* see above */ }
    setShowSplash(false);
  };

  return (
    <>
      {/* First focusable thing on every route. Every /app/* screen puts a
          12-item sidebar and a topbar ahead of the content; without this a
          keyboard or screen-reader user tabs through all of it on every
          navigation. */}
      <a href="#main-content" className="skip-link">Skip to main content</a>
      <RouteTitle />
      {/* Mounted HERE, not in PlatformLayout beside the other two gates, and
          above LaunchGate: a suspended or erased account is refused on every
          authenticated route, so the explanation has to be able to appear
          wherever the founder was when it happened -- including the guided
          flow and the admin panel, neither of which is inside
          PlatformLayout. It renders nothing at all until a 403 names one of
          those two states, so it costs every other founder a mounted
          component and no requests. */}
      <AccountBlockedGate />
      {showSplash && <SplashScreen onDone={handleSplashDone} />}
      {/* Everything a founder can reach sits behind the go-live gate. It
          exempts /admin (the launch button lives there, and gating it would
          make the ceremony unstartable) and the legal pages, and it fails
          open, so a status request that does not answer leaves the platform
          serving rather than putting a holding screen in front of it. Until
          somebody arms the gate from the panel, this renders nothing at all
          -- see components/LaunchGate.jsx. */}
      <LaunchGate>
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          {/* ── Root: dashboard or sign-in, never a page of its own ── */}
          <Route path="/" element={<HomeGate />} />

          {/* ── Legal pages ── */}
          <Route path="/terms" element={
            <ErrorBoundary label="Terms of Service" fallbackPath="/">
              <TermsOfService />
            </ErrorBoundary>
          } />
          <Route path="/privacy" element={
            <ErrorBoundary label="Privacy Policy" fallbackPath="/">
              <PrivacyPolicy />
            </ErrorBoundary>
          } />

          {/* ── AWS Marketplace: where a buyer lands after subscribing ──
              Public: they may not have an Ally account yet. The page sends them
              through the normal sign-in and back, and links only on an explicit,
              signed-in confirmation. NOT /aws-marketplace/register -- that path
              is AWS's form POST, which vercel.json hands to the API. */}
          <Route path="/aws-marketplace/link" element={
            <ErrorBoundary label="AWS Marketplace" fallbackPath="/">
              <AwsMarketplaceLink />
            </ErrorBoundary>
          } />

          {/* ── Guided onboarding ── */}
          <Route path="/guided" element={
            <ErrorBoundary label="Guided Onboarding" fallbackPath="/">
              <GuidedLayout />
            </ErrorBoundary>
          }>
            <Route index element={<Navigate to="login" replace />} />
            <Route path="login" element={<Login />} />
            <Route path="resume" element={<Resume />} />
            <Route path="expectation" element={<Expectation />} />
            <Route path="welcome" element={<Welcome />} />
            <Route path="ally-intro" element={<AllyIntro />} />
            <Route path="profile" element={<ProfileBuild />} />
            <Route path="tour" element={<Tour />} />
            <Route path="summary" element={<Summary />} />
            <Route path="validate" element={<Validate />} />
            <Route path="problem" element={<Problem />} />
            {/* reveal / root-cause / conclusion / report used to sit here: a fully
                scripted "Ally reasons through your problem" sequence with fixed
                dialogue and a fixed root cause for every founder, ending in a canned
                report. Problem.jsx now hands off straight to the real, backend-driven
                diagnosis at /app/diagnosis instead. */}
            <Route path="*" element={<Navigate to="/guided/login" replace />} />
          </Route>

          {/* ── Main platform ── */}
          <Route path="/app" element={
            <ErrorBoundary label="Platform" fallbackPath="/app">
              <RequireAuth>
                <PlatformLayout />
              </RequireAuth>
            </ErrorBoundary>
          }>
            <Route index element={<Dashboard />} />
            {/* Where sign-in lands. Ally's conversation rather than a form or
                a dashboard -- it decides for itself which conversation the
                founder needs from the journey state the server already
                computes (services/journey.js). The Compass dashboard stays
                exactly where it was, at /app. */}
            <Route path="start" element={<AllyStart />} />
            <Route path="ally-chat" element={<AllyChat />} />
            {/* The identity phase, asked BEFORE the business diagnosis --
                /diagnosis/start 409s until it completes. Distinct from
                "founder-dna" below, which is the read-only result card:
                this one is where the founder answers. */}
            <Route path="founder-dna-journey" element={<RequireProfile><FounderDnaChat /></RequireProfile>} />
            {/* Phase 2 of 3. Reached from the Founder DNA journey rather than
                linked directly -- see PlatformLayout, where the one "Start
                Diagnosis" entry point still points at founder-dna-journey and
                each phase passes through once complete. */}
            <Route path="current-problem" element={<RequireProfile><CurrentProblemChat /></RequireProfile>} />
            <Route path="diagnosis" element={<RequireProfile><DiagnosisChat /></RequireProfile>} />
            <Route path="thinking" element={<RequireProfile><Thinking /></RequireProfile>} />
            <Route path="founder-dna" element={<FounderDNA />} />
            <Route path="vision" element={<VisionPage />} />
            <Route path="business-dna" element={<BusinessDNA />} />
            <Route path="journey" element={<JourneyPage />} />
            <Route path="achievements" element={<AchievementsPage />} />
            <Route path="goals" element={<GoalsPage />} />
            <Route path="recommendations" element={<RecommendationsPage />} />
            <Route path="frameworks" element={<FrameworksPage />} />
            <Route path="frameworks/:id" element={<FrameworkDetail />} />
            {/* read | watch | learn -- one component, section chosen by the
                param. An unknown section renders its own "not found"
                rather than an empty page pretending to be real. */}
            <Route path="knowledge/:section" element={<KnowledgePage />} />
            <Route path="profile" element={<FounderProfile />} />
            <Route path="plan" element={<PlanYourDay />} />
            <Route path="know-my-energy" element={<KnowMyEnergy />} />
            <Route path="next-steps" element={<NextSteps />} />
            <Route path="discovery-call" element={<DiscoveryCall />} />
            <Route path="feedback" element={<Feedback />} />
            <Route path="report" element={<Report />} />
            <Route path="billing" element={<Billing />} />
            <Route path="help" element={<HelpSupport />} />
          </Route>

          {/* ── Admin Panel (internal) ── */}
          <Route path="/admin" element={
            <ErrorBoundary label="Admin" fallbackPath="/admin">
              <AdminLayout />
            </ErrorBoundary>
          }>
            <Route index element={<AdminDashboard />} />
            <Route path="users" element={<AdminUsers />} />
            <Route path="users/:id" element={<AdminUserDetail />} />
            <Route path="usage" element={<AdminUsage />} />
            <Route path="ai-spend" element={<AdminAISpend />} />
            <Route path="calls" element={<AdminCalls />} />
            <Route path="waitlist" element={<AdminWaitlist />} />
            <Route path="privacy" element={<AdminPrivacy />} />
            <Route path="feedback" element={<AdminFeedback />} />
            <Route path="audit" element={<AdminAuditLog />} />
            <Route path="coupons" element={<AdminCoupons />} />
            <Route path="launch" element={<AdminLaunch />} />
            <Route path="system" element={<AdminSystem />} />
          </Route>

          {/* Unknown routes get a real 404 rather than a silent <Navigate to="/">,
              which erased the failing URL from history before anyone could read
              it and made a dead link look like a deliberate trip home. */}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </Suspense>
      </LaunchGate>
      <Toast message={toast} />
      <CookieBanner />
    </>
  );
}
