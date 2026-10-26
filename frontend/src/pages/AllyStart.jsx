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
 * IT SHOWS NO EARLY READ. There was an "an early read -- not a diagnosis"
 * card here, with confirm-and-correct actions. It is gone on a product
 * decision, and the reason is worth keeping written down: nothing in the
 * backend stores a verdict on an impression, so the confirmation could only
 * ever have lived in one browser. A card that invites a founder to settle
 * something, and then cannot remember what they settled, is worse than no
 * card. GET /impression still exists and is still read by the guided summary
 * screens; this page simply does not surface it.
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
import { loadJourney, milestones, nextStep, STATE } from '../services/journey';
import { loadChunk } from '../utils/loadChunk';

/* The business-context conversation is ~55 kB of question bank and controls
   that a founder who finished onboarding will never render. Lazy, like every
   other route-sized chunk in this app. */
const ProfileBuild = lazy(() => loadChunk(() => import('./guided/ProfileBuild')));

export default function AllyStart() {
  const navigate = useNavigate();
  const { user, showToast } = useApp();

  const [status, setStatus] = useState('loading');  // loading | ready | error
  const [state, setState] = useState(null);
  const [progress, setProgress] = useState(null);
  const [needsConsent, setNeedsConsent] = useState(false);
  const [consenting, setConsenting] = useState(false);
  const [answered, setAnswered] = useState(null);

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
              I&rsquo;m Ally. Most tools diagnose a business. I diagnose the founder first,
              then the business, then the root cause sitting where the two meet &mdash;
              because the thing holding a company back is usually not the thing its
              numbers are pointing at.
            </p>
            {/* What it involves, what is asked, what comes out. Three short
                lines rather than a page of terms: a founder about to be asked
                personal questions is owed the shape of it before the first
                one, and the milestone rail above already names the phases. */}
            <ul className="as-steps">
              <li>
                <b>You talk, I listen.</b> First about your business &mdash; stage, what
                you are building, who you serve, where the pressure sits. Then about the
                challenges you are actually living with. Questions, in your own words,
                not a form.
              </li>
              <li>
                <b>I choose what to ask next from what you say.</b> There is no fixed
                list and no score to chase, so it takes as long as your answers make it.
              </li>
              <li>
                <b>You get a Clarity Report.</b> Your root constraint, the evidence
                behind it, and the specific next steps that follow &mdash; plus a
                dashboard that keeps reading your business afterwards.
              </li>
            </ul>
            <p>
              Everything is saved as you go, so you can stop whenever you like, go and
              look round the product, and pick up exactly where you left off.
            </p>
            <p className="as-ask">
              Before we start: may I analyse your answers to produce your diagnosis and
              Clarity Report?
            </p>
            <p className="as-note">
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
            {/* The Compass, named as the sidebar names it. A founder
                part-way through a diagnosis is explicitly allowed to go and
                look at it; this is the door, so it does not have to be found
                in the sidebar. */}
            <button
              type="button"
              className="btn btn-dark-ghost"
              onClick={() => navigate('/app')}
            >
              Open your Compass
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
            {/* The ongoing conversation, offered the moment there is a report
                -- which is the moment the guided one has nothing left to ask.
                It is a SEPARATE conversation at /app/ally-chat, not this
                screen renamed and not the assessment transcript reopened:
                the diagnosis writes no `conversations` row at all, and the
                chat repository only ever reads rows of type 'chat'. The
                sidebar carries the same row at every stage; this is the door
                at the moment it becomes most useful. */}
            {hasReport && (
              <button
                type="button"
                className="btn btn-dark-ghost"
                onClick={() => navigate('/app/ally-chat')}
              >
                Talk to Ally
              </button>
            )}
          </div>
        </div>

      </div>
    </div>
  );
}
