/**
 * AllyStart — the authenticated landing destination: Ally's conversation.
 *
 * WHAT CHANGED AND WHY. Signing in used to drop a new founder into
 * /guided/welcome -- a full-screen "here's how the next ~21 minutes work"
 * page, outside the workspace, with no navigation -- and a returning founder
 * onto the dashboard. Neither is a conversation. This page is where both land
 * now: it sits inside PlatformLayout, so the sidebar (Ally, Clarity Report,
 * Action Plan, Settings) is there the whole way through, and it opens by
 * saying what Ally is for and asking one thing.
 *
 * IT OWNS NO JOURNEY LOGIC OF ITS OWN. Which conversation a founder needs is
 * decided from `GET /dashboard/overview`, the state the server already
 * computes; services/journey.js translates it. This file renders.
 *
 * IT ADDS NO QUESTIONS. The business-context conversation below IS the
 * existing onboarding chat (pages/guided/ProfileBuild.jsx), embedded -- the
 * same eleven path-branched questions, the same per-answer PATCH to
 * /profile/*, the same resume-from-the-server behaviour. Rendering a second
 * copy of that flow would be two question banks to keep in step, and the one
 * that drifted would be the one the diagnosis reads.
 *
 * CONSENT IS ASKED HERE, AND IT HAS TO BE. The Welcome screen this replaces
 * was where diagnosis consent was collected. POST /diagnosis/start is the only
 * phase gated by `require_diagnosis_consent`, so skipping that ask does not
 * surface until a founder has answered business context, the Founder DNA
 * interview AND the current-problem phase -- then 403s. Asked up front, in one
 * sentence, before any of it.
 */

import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../context/AppContext';
import JourneyMilestones from '../components/JourneyMilestones';
import { getConsents, grantDiagnosisConsent } from '../services/consents';
import { getCurrentSession, normalise } from '../services/diagnosis';
import { getFirstImpression } from '../services/impression';
import { loadJourney, milestones, nextStep, STATE } from '../services/journey';
import { loadChunk } from '../utils/loadChunk';

/* The business-context conversation is ~55 kB of question bank and controls
   that a founder who finished onboarding will never render. Lazy, like every
   other route-sized chunk in this app. */
const ProfileBuild = lazy(() => loadChunk(() => import('./guided/ProfileBuild')));

/**
 * Remembering that a founder already answered "did I get this right?".
 *
 * Per-browser, and that is the honest scope: there is no endpoint that stores
 * a verdict on the impression, so this suppresses a repeated ASK and claims
 * nothing more. It is keyed on the impression's own generated_at, so a
 * regenerated read is put to them again rather than silently inheriting an
 * answer given about different words. Wrapped because storage access throws
 * outright in Safari's Lock Mode and in blocked third-party contexts.
 */
const ACK_KEY = 'ally_insight_ack';

function readAck() {
  try { return localStorage.getItem(ACK_KEY); } catch { return null; }
}

function writeAck(stamp) {
  try { localStorage.setItem(ACK_KEY, stamp); } catch { /* asked again next time */ }
}

export default function AllyStart() {
  const navigate = useNavigate();
  const { user, showToast } = useApp();

  const [status, setStatus] = useState('loading');  // loading | ready | error
  const [state, setState] = useState(null);
  const [progress, setProgress] = useState(null);
  const [needsConsent, setNeedsConsent] = useState(false);
  const [consenting, setConsenting] = useState(false);
  const [impression, setImpression] = useState(null);
  const [answered, setAnswered] = useState(null);
  const [ack, setAck] = useState(() => readAck());

  const firstName = user?.name ? user.name.split(' ')[0] : null;

  const load = useCallback(async () => {
    setStatus('loading');
    const [journey, consents] = await Promise.all([
      loadJourney(),
      getConsents().catch(() => null),
    ]);
    /* The overview is the one call this page cannot do without: without a
       state there is no way to know which conversation a founder needs, and
       guessing would mean either re-asking answered questions or offering a
       report that does not exist. */
    if (!journey.state) {
      setStatus('error');
      return;
    }
    setState(journey.state);
    setProgress(journey.progress);
    /* Null consents = the request failed, not "no consent". Treating a failed
       read as missing would put a consent screen in front of a founder who
       already gave it; the API still refuses anyone who really has not. */
    setNeedsConsent(consents ? !consents?.current?.agree_diagnosis : false);
    setStatus('ready');
  }, []);

  useEffect(() => { load(); }, [load]);

  /* The early read, once there is something to read. `available: false` is the
     server saying onboarding has not produced enough yet -- so nothing is
     shown, rather than a sentence assembled from a half-filled profile. */
  useEffect(() => {
    if (status !== 'ready' || !state || state === STATE.NEW) return undefined;
    let cancelled = false;
    getFirstImpression().then(({ available, impression: read }) => {
      if (!cancelled && available && read) setImpression(read);
    });
    return () => { cancelled = true; };
  }, [status, state]);

  /* The real answered count for the diagnosis milestone, and only when the
     server says there is a session to count. Without it the rail can say no
     more than "Underway" -- true, but a founder coming back after a week wants
     to know how far in they got. GET /diagnosis/current answers 404 when there
     is no session, which getCurrentSession already turns into null, so a
     founder between phases is simply not counted rather than shown a zero. */
  useEffect(() => {
    if (status !== 'ready' || state !== STATE.DIAGNOSIS_IN_PROGRESS) return undefined;
    let cancelled = false;
    getCurrentSession()
      .then((raw) => {
        if (cancelled || !raw) return;
        const count = normalise(raw, true).answered;
        if (typeof count === 'number') setAnswered(count);
      })
      .catch(() => { /* the rail says "Underway" instead -- see milestones() */ });
    return () => { cancelled = true; };
  }, [status, state]);

  const giveConsent = async () => {
    if (consenting) return;
    setConsenting(true);
    try {
      await grantDiagnosisConsent();
    } catch {
      showToast('Could not save your consent just now. Please try again.');
      setConsenting(false);
      return;
    }
    setConsenting(false);
    setNeedsConsent(false);
  };

  /* Business context just finished. Re-read rather than assuming the next
     state: the server decides whether the profile is complete, and a founder
     who skipped an optional-looking required answer is not done. */
  const contextDone = useCallback(() => { load(); }, [load]);

  const rail = (
    <JourneyMilestones
      items={milestones({
        state: state ?? STATE.NEW,
        progress,
        answered,
      })}
    />
  );

  if (status === 'loading') {
    /* A blank frame, not a spinner -- the same choice RequireAuth and
       RouteFallback make, for the same reason: two small requests resolve
       well under a second and a spinner that flashes reads as broken. */
    return <div style={{ height: '100%' }} />;
  }

  if (status === 'error') {
    return (
      <div className="as-wrap">
        <div className="as-body">
          <div className="as-intro">
            <h1>I couldn&rsquo;t pick up where we left off.</h1>
            <p className="as-error">
              Nothing you have told me is lost &mdash; your answers are saved on the server, not
              in this tab. This is just me failing to read them back right now.
            </p>
            <div className="as-actions">
              <button type="button" className="btn btn-em" onClick={load}>Try again</button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  /* --- the consent ask, before any question is put ------------------------ */
  if (needsConsent) {
    return (
      <div className="as-wrap">
        {rail}
        <div className="as-body">
          <div className="as-intro">
            <h1>{firstName ? `Good to meet you, ${firstName}.` : 'Good to meet you.'}</h1>
            <p>
              I&rsquo;m Ally. I diagnose the founder first, then the business, then the
              root cause sitting where the two meet &mdash; and I do it by talking, not by
              handing you a form. Everything you tell me is saved as we go, so you can
              stop whenever you like and pick it back up here.
            </p>
            <p className="as-ask">
              Before we start: may I analyse your answers to produce your diagnosis and
              Clarity Report?
            </p>
            <p className="as-insight-note">
              You can withdraw this at any time from your Privacy Center. Without it I can
              still talk with you, but I cannot run the diagnosis.
            </p>
            <div className="as-actions">
              <button
                type="button"
                className="btn btn-em"
                disabled={consenting}
                onClick={giveConsent}
              >
                {consenting ? 'Saving…' : 'Yes — let’s begin'}
              </button>
              <button type="button" className="btn btn-dark-ghost" onClick={() => navigate('/privacy')}>
                Read the privacy policy
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  /* --- business context: the existing onboarding conversation ------------- */
  if (state === STATE.NEW) {
    return (
      <div className="as-wrap">
        {rail}
        <Suspense fallback={<div style={{ flex: 1 }} />}>
          <ProfileBuild embedded onComplete={contextDone} />
        </Suspense>
      </div>
    );
  }

  /* --- everything after business context ---------------------------------- */
  const next = nextStep(state);
  const hasReport = state === STATE.REPORT_READY || state === STATE.RETURNING;
  const showInsight = Boolean(impression?.instinct) && ack !== (impression.generated_at || 'read');

  return (
    <div className="as-wrap">
      {rail}
      <div className="as-body">
        <div className="as-intro">
          <h1>
            {firstName ? `Welcome back, ${firstName}.` : 'Welcome back.'}
          </h1>
          {hasReport ? (
            <p>
              Your Clarity Report is ready. We can go through what it found, or pick up
              a thread you want to think about &mdash; your call.
            </p>
          ) : state === STATE.DIAGNOSIS_IN_PROGRESS ? (
            <p>
              Your diagnosis is underway and every answer is already saved. We can carry
              on from the question you left off on.
            </p>
          ) : (
            <p>
              I have your business context. Next I ask about the challenges you are
              actually living with &mdash; that is what the Clarity Report is built from.
            </p>
          )}
          <p className="as-ask">
            {hasReport
              ? 'Where would you like to start?'
              : 'Shall we carry on?'}
          </p>
          <div className="as-actions">
            {next && (
              <button type="button" className="btn btn-em" onClick={() => navigate(next.to)}>
                {next.label}
              </button>
            )}
            <button
              type="button"
              className="btn btn-dark-ghost"
              onClick={() => navigate('/app/ally-chat')}
            >
              Just talk to Ally
            </button>
            {hasReport && (
              <button
                type="button"
                className="btn btn-dark-ghost"
                onClick={() => navigate('/app/next-steps')}
              >
                Your Action Plan
              </button>
            )}
          </div>
        </div>

        {/* An early read, offered as one. It is not part of the diagnosis and
            does not become one by being agreed with -- the Clarity Report is
            built from the answers, not from this. Which is exactly why it can
            be shown before the assessment is finished without claiming that
            it is. */}
        {showInsight && (
          <div className="as-insight">
            <span className="as-insight-k">An early read &mdash; not a diagnosis</span>
            <p className="as-insight-t">&ldquo;{impression.instinct}&rdquo;</p>
            <p className="as-insight-note">
              This is a first impression from what you have told me so far, and it may be
              wrong. Tell me either way &mdash; correcting it changes the answers the
              diagnosis actually reads.
            </p>
            <div className="as-insight-actions">
              <button
                type="button"
                className="btn btn-em"
                onClick={() => {
                  const stamp = impression.generated_at || 'read';
                  writeAck(stamp);
                  setAck(stamp);
                }}
              >
                That&rsquo;s about right
              </button>
              {/* The honest correction surface is the founder's own answers,
                  which the diagnosis reads -- not an annotation on this
                  sentence, which nothing does. ?review=1 is the existing
                  route into them, saving each edit as it is made. */}
              <button
                type="button"
                className="btn btn-dark-ghost"
                onClick={() => navigate('/guided/profile?review=1')}
              >
                Not quite &mdash; let me correct it
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
