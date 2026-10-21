import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { FEATURES, getMyPlan } from '../services/plans';
import { getReportStatus } from '../services/reports';

/**
 * Keeps a founder who has not paid inside the diagnosis, and sends them to the
 * report's unlock screen once it is written.
 *
 * PAY-TO-REVEAL (2026-10). The price used to be asked at the door: a founder
 * with no plan was sent to billing before they had seen anything. Now the
 * diagnosis is free (app/plans/catalog.py, _FREE_AT_LAUNCH) and the price is
 * asked when the report is ready -- /app/report shows the unlock screen and the
 * plan ladder. So this gate no longer redirects to billing. A founder without
 * the Reports feature may walk the whole diagnosis flow (DIAGNOSIS_FLOW below);
 * anywhere else sends them to their report if it exists, or back into the
 * diagnosis if it does not.
 *
 * The condition is "no REPORTS", not "no features": Free at launch carries the
 * diagnosis, so its feature set is no longer empty, and the report is the line
 * every paid tier crosses. During testing Free carries REPORTS, so this stays
 * inert until PUBLIC_LAUNCH, exactly as before.
 *
 * The history below is from the pay-at-the-door version and still explains
 * why the gate exists and why it fails open.
 *
 * Original: sends a founder with no plan to the plans page.
 *
 * Nothing is free once we launch, so a founder who has not chosen a plan can
 * sign in and then do precisely nothing. Without this they would meet that as a
 * series of locked pages and 402s, one feature at a time, and have to work out
 * for themselves that the answer is "pick a plan". This says it once, at the
 * door.
 *
 * The condition is an EMPTY FEATURE SET, not `tier === 'free'`. That is the
 * thing that actually matters — a founder who can do nothing needs a plan,
 * whatever the tier happens to be called — and it keeps working if the tiers are
 * renamed, which they already have been once.
 *
 * While we are still testing, Free carries almost the whole product, so this
 * gate is inert for everyone: the feature set is not empty, and nobody is
 * redirected. It starts working the day PUBLIC_LAUNCH is switched on, from the
 * same one setting.
 *
 * FAILS OPEN. If the plan lookup errors we let the founder through: being
 * unable to read a plan is our problem, and locking someone out of a product
 * they have paid for is far worse than briefly showing a page they cannot use.
 */
/**
 * Paths this gate never redirects away from.
 *
 * Billing is here because it is the destination -- redirecting it would loop.
 *
 * Profile and Help are here because a plan decides what a founder can DO with
 * Ally, not whether they can reach their own account. Bouncing them to billing
 * left someone with no plan unable to see the details we hold about them, edit
 * them, use the Privacy Center to export or delete their data, or reach support
 * -- including to ask a question ABOUT buying a plan. A paywall in front of
 * "contact us" answers a founder's question with the thing they were trying to
 * ask about.
 *
 * The Knowledge library -- Frameworks and the read/watch/learn lists -- is here
 * because it is open to every founder on every plan, which is a product
 * decision and not an oversight. Nothing else gates it: the KNOWLEDGE group in
 * PlatformLayout carries no feature check, the pages are static content
 * imported at build time, and app/plans/catalog.py has no Feature covering
 * them. This gate was the one thing that did, and it was invisible from all of
 * those places -- the sidebar rows show no padlock and look open, and then
 * every click on one landed on the plans page instead. Live-reported three
 * times as "the knowledge section is still not accessible", and the plans page
 * now says in as many words that the library is free for everyone, so leaving
 * this out would have made that a false promise in our own UI.
 *
 * (Feature.KNOWLEDGE_CHAT is a different thing and stays gated: Ally REASONING
 * over this material is the Rs 999 tier's "Work a framework with Ally". Reading
 * the material is what is free.)
 *
 * Anything added here must be genuinely free of plan-gated content, since the
 * gate is the only thing standing between it and a founder with no entitlements.
 */
/**
 * The free part of the product at launch: the three diagnosis phases, the
 * wait while the report is written, and the report page itself (which shows
 * the unlock screen when the plan does not include it). Never redirected away
 * from -- a founder mid-diagnosis must never be bounced out of it.
 */
const DIAGNOSIS_FLOW = [
  '/app/founder-dna-journey',
  '/app/current-problem',
  '/app/diagnosis',
  '/app/thinking',
  '/app/report',
];

const ALWAYS_REACHABLE = [
  '/app/billing',
  '/app/profile',
  '/app/help',
  // Covers /app/frameworks and /app/frameworks/:id.
  '/app/frameworks',
  // Covers all three of /app/knowledge/read | watch | learn.
  '/app/knowledge',
];

export default function PlanRequiredGate() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    if ([...ALWAYS_REACHABLE, ...DIAGNOSIS_FLOW].some(p => pathname.startsWith(p))) {
      return undefined;
    }

    let cancelled = false;
    getMyPlan()
      .then(async (plan) => {
        if (cancelled) return;
        const features = Array.isArray(plan?.features) ? plan.features : null;
        // `null` means we could not tell — treat that as "let them through",
        // the same as an error. Only a plan we can read, and which lacks the
        // report, is a founder who has not paid.
        if (!features || features.includes(FEATURES.REPORTS)) return;
        const status = await getReportStatus().catch(() => null);
        if (cancelled) return;
        navigate(status?.ready ? '/app/report' : '/app/founder-dna-journey', { replace: true });
      })
      .catch(() => { /* fail open — see the note above */ })
      .finally(() => { if (!cancelled) setChecked(true); });

    return () => { cancelled = true; };
  }, [pathname, navigate]);

  // Renders nothing either way. The redirect is the whole behaviour, and
  // blocking the app behind a spinner while this resolves would make every page
  // load feel slower for the paying majority who are never redirected.
  void checked;
  return null;
}
