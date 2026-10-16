import { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { get, getAccessToken, resumeSession } from '../services/api';
import { logout } from '../services/auth';
import {
  forgetRegistration,
  getRegistrationState,
  linkMarketplaceSubscription,
} from '../services/awsMarketplace';

/**
 * Where an AWS Marketplace buyer lands after subscribing.
 *
 * AWS POSTs the browser to /aws-marketplace/register, which vercel.json hands to
 * the API -- a static page cannot read a form body. The API resolves the AWS
 * token, sets a short-lived HttpOnly cookie and redirects here, adding
 * ?outcome=<reason> only when it could not accept the registration. This page
 * never sees the token or the cookie, and stores nothing about the registration.
 *
 * Linking is always an explicit, signed-in choice. Sign-in and sign-up are the
 * normal Ally ones (/guided/login), which bring the founder back here; the
 * account email is shown so they know which account they are linking, and is
 * never used to pick one for them.
 */

export const LINK_PATH = '/aws-marketplace/link';

const OUTCOME_COPY = {
  invalid: {
    title: 'We couldn’t read that AWS Marketplace registration',
    body: 'The link from AWS Marketplace was incomplete or wasn’t accepted. Open GoXL Ally again from your subscription in the AWS Marketplace console.',
  },
  expired: {
    title: 'That AWS Marketplace registration has expired',
    body: 'Registration links from AWS Marketplace only last a few hours. Open GoXL Ally again from your subscription in the AWS Marketplace console to get a fresh one.',
  },
  unsupported: {
    title: 'That subscription isn’t for GoXL Ally',
    body: 'The AWS Marketplace subscription you came from belongs to a different product. Check that you opened GoXL Ally from the right subscription.',
  },
  unavailable: {
    title: 'We couldn’t complete your registration just now',
    body: 'Something went wrong on our side or at AWS. Please try again in a few minutes by opening GoXL Ally from your subscription in the AWS Marketplace console.',
  },
};

const STATE_COPY = {
  none: {
    title: 'No AWS Marketplace registration in progress',
    body: 'To link a subscription, open GoXL Ally from your subscription in the AWS Marketplace console. That brings you back here with everything we need.',
  },
  expired: OUTCOME_COPY.expired,
  used: {
    title: 'This registration has already been used',
    body: 'If you linked it a moment ago, you’re all set. Otherwise, open GoXL Ally again from your subscription in the AWS Marketplace console.',
  },
};

const primaryBtn =
  'rounded-[10px] bg-linear-to-br from-emerald to-emerald-bright px-6 py-2.5 text-sm font-bold text-forest-night transition-opacity hover:opacity-90 disabled:opacity-60';
const secondaryBtn =
  'rounded-[10px] border border-line-2 bg-white/6 px-6 py-2.5 text-sm font-semibold text-on-dark transition-colors hover:bg-white/10 disabled:opacity-60';

async function signedInEmail() {
  if (!getAccessToken()) {
    const founder = await resumeSession();
    if (!founder) return null;
  }
  try {
    const me = await get('/auth/me');
    return me?.email || '';
  } catch {
    return null;
  }
}

export default function AwsMarketplaceLink() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const outcome = params.get('outcome');

  // loading | message | signin | confirm | linking | linked | failed
  const [view, setView] = useState('loading');
  const [message, setMessage] = useState(null);
  const [email, setEmail] = useState('');
  const [linked, setLinked] = useState(null);
  const [failure, setFailure] = useState(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);

  const load = async () => {
    setView('loading');
    setFailure(null);
    if (outcome && OUTCOME_COPY[outcome]) {
      setMessage(OUTCOME_COPY[outcome]);
      setView('message');
      return;
    }
    let state;
    try {
      state = await getRegistrationState();
    } catch (err) {
      setFailure({ retry: true, text: err?.isNetwork
        ? 'We couldn’t reach GoXL Ally. Check your connection and try again.'
        : 'Something went wrong loading your registration. Please try again.' });
      setView('failed');
      return;
    }
    if (state !== 'pending') {
      setMessage(STATE_COPY[state] || STATE_COPY.none);
      setView('message');
      return;
    }
    const who = await signedInEmail();
    if (who === null) {
      setView('signin');
      return;
    }
    setEmail(who);
    setView('confirm');
  };

  useEffect(() => {
    load();
    // Runs once per arrival; `outcome` only changes on a fresh navigation.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [outcome]);

  const goSignIn = () => navigate('/guided/login', { state: { from: LINK_PATH } });

  const useAnotherAccount = async () => {
    setBusy(true);
    await logout();
    setBusy(false);
    goSignIn();
  };

  const confirmLink = async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setView('linking');
    try {
      const result = await linkMarketplaceSubscription();
      setLinked(result);
      setView('linked');
    } catch (err) {
      const byCode = {
        MarketplaceAccountAlreadyLinkedError: { retry: false },
        RegistrationExpiredError: { retry: false },
        RegistrationNotFoundError: { retry: false },
      };
      const known = byCode[err?.code];
      setFailure({
        retry: !known && !err?.isAuth,
        text: known || (err?.status && err.status < 500)
          ? err.detail
          : 'We couldn’t link your subscription just now. Nothing was changed — please try again.',
      });
      setView('failed');
    } finally {
      inFlight.current = false;
    }
  };

  const startOver = async () => {
    setBusy(true);
    try { await forgetRegistration(); } catch { /* the cookie expires on its own */ }
    setBusy(false);
    navigate('/', { replace: true });
  };

  const continueToApp = async () => {
    setBusy(true);
    let profile = null;
    try { profile = await get('/profile'); } catch { /* the app re-checks on its own */ }
    setBusy(false);
    navigate(profile?.profile_completed ? '/app' : '/guided/welcome', { replace: true });
  };

  return (
    <main
      id="main-content"
      tabIndex={-1}
      className="min-h-dvh bg-forest-night text-on-dark font-body flex items-center justify-center px-6 py-16"
    >
      <div className="w-full max-w-lg text-center" aria-live="polite">
        <img src="/goxl-ally-logo.png" alt="GoXL Ally" className="mx-auto h-12 w-auto" />
        <p className="mt-6 text-xs font-semibold uppercase tracking-[0.14em] text-emerald-bright/90">
          AWS Marketplace
        </p>

        {view === 'loading' && (
          <p className="mt-6 text-[0.95rem] text-on-dark-muted">Checking your registration…</p>
        )}

        {view === 'message' && message && (
          <>
            <h1 className="mt-3 font-display text-2xl font-bold tracking-tight">{message.title}</h1>
            <p className="mt-3 text-[0.95rem] leading-relaxed text-on-dark-muted">{message.body}</p>
            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              <button type="button" className={secondaryBtn} onClick={() => navigate('/')}>
                Go to GoXL Ally
              </button>
            </div>
          </>
        )}

        {view === 'signin' && (
          <>
            <h1 className="mt-3 font-display text-2xl font-bold tracking-tight">
              Link your AWS Marketplace subscription
            </h1>
            <p className="mt-3 text-[0.95rem] leading-relaxed text-on-dark-muted">
              Sign in to your GoXL Ally account, or create one, and we’ll bring you back here to
              confirm the link. Nothing is linked until you confirm.
            </p>
            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              <button type="button" className={primaryBtn} onClick={goSignIn}>
                Sign in or create an account
              </button>
              <button type="button" className={secondaryBtn} onClick={startOver} disabled={busy}>
                Cancel
              </button>
            </div>
          </>
        )}

        {(view === 'confirm' || view === 'linking') && (
          <>
            <h1 className="mt-3 font-display text-2xl font-bold tracking-tight">
              Link this subscription to your account?
            </h1>
            <p className="mt-3 text-[0.95rem] leading-relaxed text-on-dark-muted">
              Your AWS Marketplace subscription will be linked to the GoXL Ally account
              {email ? (
                <> signed in as <strong className="text-on-dark break-all">{email}</strong></>
              ) : ' you are signed in to'}
              . Only link an account you own.
            </p>
            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              <button type="button" className={primaryBtn} onClick={confirmLink}
                      disabled={view === 'linking'}>
                {view === 'linking' ? 'Linking…' : 'Link subscription'}
              </button>
              <button type="button" className={secondaryBtn} onClick={useAnotherAccount}
                      disabled={view === 'linking' || busy}>
                Use a different account
              </button>
            </div>
          </>
        )}

        {view === 'linked' && linked && (
          <>
            <h1 className="mt-3 font-display text-2xl font-bold tracking-tight">Subscription linked</h1>
            <p className="mt-3 text-[0.95rem] leading-relaxed text-on-dark-muted">
              The AWS account ending {linked.aws_account_hint.replace(/^•+/, '')} is now linked to your
              GoXL Ally account.
            </p>
            {linked.subscription_status === 'pending_verification' && (
              <p className="mt-3 text-[0.9rem] leading-relaxed text-on-dark-muted">
                We’re confirming your subscription with AWS. Your plan updates as soon as that’s
                done — there’s nothing more you need to do.
              </p>
            )}
            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              <button type="button" className={primaryBtn} onClick={continueToApp} disabled={busy}>
                Continue to GoXL Ally
              </button>
            </div>
          </>
        )}

        {view === 'failed' && failure && (
          <>
            <h1 className="mt-3 font-display text-2xl font-bold tracking-tight">
              We couldn’t link your subscription
            </h1>
            <p className="mt-3 text-[0.95rem] leading-relaxed text-on-dark-muted" role="alert">
              {failure.text}
            </p>
            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              {failure.retry && (
                <button type="button" className={primaryBtn} onClick={load}>Try again</button>
              )}
              <button type="button" className={secondaryBtn} onClick={() => navigate('/')}>
                Go to GoXL Ally
              </button>
            </div>
          </>
        )}

        <p className="mt-10 text-[0.8rem] text-on-dark-dim">
          Need help?{' '}
          <a className="text-emerald-bright underline underline-offset-2" href="mailto:info@goxl.in">
            info@goxl.in
          </a>
        </p>
      </div>
    </main>
  );
}
