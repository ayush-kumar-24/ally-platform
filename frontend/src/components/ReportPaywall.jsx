/**
 * ReportPaywall — the unlock screen a founder meets when their diagnosis is
 * done and their plan does not include the Clarity Report.
 *
 * Pay-to-reveal: the diagnosis is free at launch, and the price is asked for
 * here, at the moment the report exists and is waiting. Each tier is offered
 * by what it ADDS over the one below, so "pay more for more" reads as a ladder
 * the founder climbs to their need rather than three unrelated bundles.
 *
 * Nothing about the report's content is shown. The preview is decorative
 * (placeholder bars under a lock) and the only real numbers are the counts
 * GET /reports/status returns. The server refuses the report itself without
 * Feature.REPORTS, so this screen explains a boundary rather than enforcing it.
 *
 * Checkout is not reimplemented here: each card hands off to the Billing page
 * with the plan preselected and a way back to /app/report, so coupons, trials,
 * activation and receipts keep one implementation.
 */

import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getCatalog } from '../services/plans';

/* What each feature is called on this screen. Only features a founder would
   recognise as a reason to pay more are listed; the rest stay on the full
   comparison table in Billing. Order is display order. */
const ADD_ON_LABELS = [
  ['ally_chat', 'Talk to Ally about your report'],
  ['next_steps', 'Your Next Critical Steps, tracked'],
  ['goals', 'Set and track Goals'],
  ['plan_your_day', 'Plan Your Day with Ally'],
  ['voice_chat', 'Voice in chat'],
  ['recommendations', 'Ally recommends your next moves'],
  ['vision', 'Build your Vision Board'],
  ['knowledge_chat', 'Work a framework with Ally'],
  ['email_notifications', 'Email reminders from Ally'],
  ['know_my_energy', 'Know My Energy'],
  ['priority_call', 'Priority call booking'],
];

const REPORT_INCLUDES = [
  'Your full Clarity Report',
  'Founder DNA and Business DNA',
  'Root cause and action plan',
  'Download as PDF and share',
];

/* Used only until the live catalog answers, so the screen is never empty. The
   live catalog replaces it, so prices here cannot outlive a price change. */
const FALLBACK_PLANS = [
  { tier: 'basic', name: 'Starter', price_inr: 199, mrp_inr: 300, one_time: true,
    features: ['diagnosis', 'voice_diagnosis', 'reports', 'call_booking'] },
  { tier: 'starter', name: 'Plus', price_inr: 499, mrp_inr: 600, one_time: false,
    features: ['diagnosis', 'voice_diagnosis', 'reports', 'call_booking',
               'ally_chat', 'voice_chat', 'next_steps', 'goals', 'plan_your_day'] },
  { tier: 'pro', name: 'Pro', price_inr: 999, mrp_inr: 1200, one_time: false,
    features: ['diagnosis', 'voice_diagnosis', 'reports', 'call_booking',
               'ally_chat', 'voice_chat', 'next_steps', 'goals', 'plan_your_day',
               'recommendations', 'vision', 'knowledge_chat', 'email_notifications',
               'priority_call', 'know_my_energy'] },
];

const CTA = {
  basic: 'Unlock my report',
  starter: 'Unlock report + workspace',
  pro: 'Unlock report + advisor',
};

const PREVIEW_SECTIONS = ['Founder DNA', 'Business DNA', 'Root cause', 'Your action plan'];

/** Plans that open the report, cheapest first, each with what it adds. */
function ladder(plans) {
  const opening = plans
    .filter(p => p.price_inr > 0 && p.features?.includes('reports'))
    .sort((a, b) => a.price_inr - b.price_inr);
  return opening.map((plan, i) => {
    const below = opening[i - 1];
    const adds = ADD_ON_LABELS
      .filter(([f]) => plan.features.includes(f) && !below?.features.includes(f))
      .map(([, label]) => label);
    return { plan, below, adds };
  });
}

function Check() {
  return (
    <span className="fk" aria-hidden="true">
      <svg viewBox="0 0 12 12"><polyline points="2 6 5 9 10 3" /></svg>
    </span>
  );
}

function LockIcon({ size = 18 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor"
         strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 018 0v4" />
    </svg>
  );
}

export default function ReportPaywall({ status }) {
  const navigate = useNavigate();
  const [plans, setPlans] = useState(FALLBACK_PLANS);

  useEffect(() => {
    let cancelled = false;
    getCatalog()
      .then((c) => { if (!cancelled && c?.plans?.length) setPlans(c.plans); })
      .catch(() => { /* keep the fallback -- an unlock screen must always render */ });
    return () => { cancelled = true; };
  }, []);

  const rungs = ladder(plans);
  const rootCauses = status?.root_cause_count ?? 0;
  const actions = status?.action_count ?? 0;
  const popularTier = 'pro';

  const choose = (tier) => navigate('/app/billing', {
    state: { selectPlan: tier, returnTo: '/app/report' },
  });

  return (
    <div className="pw-wrap">
      <section className="pw-hero stagger d1" aria-labelledby="pw-title">
        <div className="pw-kicker">
          <span className="pw-dot" aria-hidden="true" />
          Diagnosis complete
        </div>
        <h2 id="pw-title">Your Clarity Report is <em>ready</em></h2>
        <p>
          Ally has read your answers and written your report.
          {' '}Pick how much of Ally you want and unlock it now.
        </p>
        {(rootCauses > 0 || actions > 0) && (
          <ul className="pw-stats" aria-label="What your report contains">
            {rootCauses > 0 && (
              <li><strong>{rootCauses}</strong> root cause{rootCauses === 1 ? '' : 's'} found</li>
            )}
            {actions > 0 && (
              <li><strong>{actions}</strong> action{actions === 1 ? '' : 's'} written for you</li>
            )}
            <li><strong>1</strong> Clarity Score</li>
          </ul>
        )}
      </section>

      <section className="pw-preview stagger d2" aria-label="Locked report preview">
        <div className="pw-preview-body" aria-hidden="true">
          {PREVIEW_SECTIONS.map((title, i) => (
            <div key={title} className="pw-ps">
              <div className="pw-ps-h">
                <span className="pw-ps-n">{String(i + 1).padStart(2, '0')}</span>
                {title}
              </div>
              <div className="pw-bar" style={{ width: '92%' }} />
              <div className="pw-bar" style={{ width: '78%' }} />
              <div className="pw-bar" style={{ width: '64%' }} />
            </div>
          ))}
        </div>
        <div className="pw-lock">
          <span className="pw-lock-i"><LockIcon size={20} /></span>
          <strong>Your report is locked</strong>
          <span>Unlock it with any plan below.</span>
        </div>
      </section>

      <div className="pw-plans-head stagger d3">
        <h3>Choose your plan</h3>
        <p>Every plan unlocks your full report. Go higher for Ally to keep working with you.</p>
      </div>

      <div className="plans pw-plans stagger d3">
        {rungs.map(({ plan, below, adds }) => {
          const popular = plan.tier === popularTier;
          const hasOffer = plan.mrp_inr && plan.mrp_inr > plan.price_inr;
          return (
            <div key={plan.tier} className={`plan-card${popular ? ' popular' : ''}`}>
              {popular && <div className="pc-ribbon">⭐ Most Popular</div>}
              <div className="pc-name">{plan.name}</div>
              <div className="pc-tag">
                {below ? `Everything in ${below.name}, plus:` : 'Just the report.'}
              </div>
              <div className="pc-price">
                {hasOffer && (
                  <span className="pc-mrp" aria-label={`Was ₹${plan.mrp_inr.toLocaleString('en-IN')}`}>
                    ₹{plan.mrp_inr.toLocaleString('en-IN')}
                  </span>
                )}
                <span className="cur">₹</span>
                <span className="amt">{plan.price_inr.toLocaleString('en-IN')}</span>
                <span className="per">{plan.one_time ? ' once' : '/mo'}</span>
              </div>
              <div className="pc-sub">{plan.one_time ? 'one-time payment' : 'billed monthly · cancel anytime'}</div>
              <button
                type="button"
                id={`pw-cta-${plan.tier}`}
                className="pc-cta primary"
                onClick={() => choose(plan.tier)}
              >
                <LockIcon size={14} /> {CTA[plan.tier] || `Unlock with ${plan.name}`}
              </button>
              <ul className="pc-feats">
                {(below ? adds : REPORT_INCLUDES).map(f => (
                  <li key={f}><Check />{f}</li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>

      <div className="pr-trust stagger d4">
        <span>
          <svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></svg>
          Payments secured by Razorpay
        </span>
        <span>
          <svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="M9 12l2 2 4-4" /></svg>
          GST included
        </span>
        <span>
          <svg viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12" /></svg>
          Your report is saved — unlock it any time
        </span>
      </div>
    </div>
  );
}
