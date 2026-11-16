import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { MOCK_PLANS } from '../data/mockData';
import { getProfile } from '../services/profile';
import { getCatalog, getMyPlan } from '../services/plans';
import { refreshPlanName } from '../hooks/usePlanName';
import { reportError } from '../services/errorReporting';
import { rupees, track } from '../utils/track';
import {
  cancelAutopay, confirmPayment, confirmTrial, openCheckout, startCheckout, startTrial,
  settleTrial, validateCoupon, waitForPlanActivation,
} from '../services/payments';

/** The Knowledge libraries, in the order the sidebar lists them.
 *
 *  NOT a per-plan feature, and no longer listed as one. Nothing gates these:
 *  the KNOWLEDGE group in PlatformLayout carries no feature check and no plan
 *  lock, the pages are static content imported at build time, and there is no
 *  Feature in app/plans/catalog.py that covers them -- so a founder on Free has
 *  exactly the same access as one on Rs 999. (Feature.KNOWLEDGE_CHAT is a
 *  different thing: Ally REASONING over this material, which is the Rs 999
 *  "Work a framework with Ally" row.)
 *
 *  They used to be appended to every paid tier's bullet list, which read as
 *  four things you get by paying. GET /plans returns only the tiers on sale, so
 *  there is no Free card to balance that -- a founder on Free saw the whole
 *  Knowledge section priced at Rs 199 and up, and was being asked to buy what
 *  they already had. Stated once below instead, as open to everyone.
 */
const KNOWLEDGE_LIBRARIES = [
  { label: 'Frameworks', to: '/app/frameworks' },
  { label: 'Things to read', to: '/app/knowledge/read' },
  { label: 'Things to watch', to: '/app/knowledge/watch' },
  { label: 'Things to learn', to: '/app/knowledge/learn' },
];

/** A renewal date as a founder reads it. Empty for anything unparseable, so a
 *  bad value shows nothing rather than "Invalid Date". */
function fmtRenewalDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });
}

/** One calendar month from today, clamped to the month's length.
 *
 *  Used ONLY before payment, where no subscription row exists yet: it mirrors
 *  what payments/service.py stamps on capture, so the figure quoted at checkout
 *  is the one the founder will see on their subscription afterwards. Everywhere
 *  after payment reads the stored date instead of recomputing it.
 */
function oneMonthFromToday() {
  const now = new Date();
  const target = new Date(now);
  target.setDate(1);
  target.setMonth(target.getMonth() + 1);
  const lastDay = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
  target.setDate(Math.min(now.getDate(), lastDay));
  return target;
}

/* ─── Static data ─── */
/** Keys must match the plan tiers served by GET /plans, which lists only the
 * tiers actually on sale (basic / starter / pro — shown as Starter, Plus and
 * Pro). EVERY row needs a key for EVERY tier: the table body maps the live plan
 * list and reads row[tier], so a missing key renders an empty cell under a
 * heading that is still there — which is how a column silently shifted one
 * place left once before. */
const COMPARE_ROWS = [
  // Hardcoded, unlike the feature cards above, which read the live catalogue.
  // Keep these two numbers in step with PLANS[STARTER/PRO].weekly_token_limit
  // in backend/app/plans/catalog.py -- a comparison table that disagrees with
  // the card beside it is worse than no table.
  { label: 'Tokens per week', basic: '—', starter: '25,000', pro: '60,000' },
  // Founder DNA and Business DNA are not rows here: they are sections of the
  // Clarity Report, not things a plan includes or withholds.
  { label: 'Adaptive diagnosis', basic: true, starter: true, pro: true },
  { label: 'Clarity Report', basic: true, starter: true, pro: true },
  { label: 'Download your report', basic: true, starter: true, pro: true },
  { label: 'Speak your answers', basic: true, starter: true, pro: true },
  { label: 'Talk to Ally', basic: false, starter: true, pro: true },
  { label: 'Voice in chat', basic: false, starter: true, pro: true },
  { label: 'Next Critical Steps', basic: 'In report', starter: true, pro: true },
  { label: 'Set your Goals', basic: false, starter: true, pro: true },
  { label: 'Plan Your Day', basic: false, starter: true, pro: true },
  { label: 'Founder Compass', basic: false, starter: 'Basic view', pro: true },
  { label: 'Ally recommends your steps', basic: false, starter: false, pro: true },
  { label: 'Build your Vision Board', basic: false, starter: false, pro: true },
  { label: 'Work a framework with Ally', basic: false, starter: false, pro: true },
  { label: 'Email reminders from Ally', basic: false, starter: false, pro: true },
  /* Open on every plan, and on Free too -- there is no Free column here
     because GET /plans lists only the tiers on sale. The band above the table
     is what says so for Free; this row is so the comparison does not imply,
     by omitting them, that they belong to some tier and not another. */
  { label: 'Frameworks', basic: true, starter: true, pro: true },
  { label: 'Things to read · watch · learn', basic: true, starter: true, pro: true },
  { label: 'Book a discovery call', basic: true, starter: true, pro: true },
  { label: 'Call price', basic: '₹300 / 30 min', starter: '₹300 / 30 min', pro: '₹300 / 30 min' },
  { label: 'Priority call booking', basic: false, starter: false, pro: true },
];

/* ─── Helpers ─── */
function CmpCell({ val }) {
  if (val === true)
    return (
      <span className="cmp-yes">
        <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="3">
          <polyline points="2 6 5 9 10 3" />
        </svg>
      </span>
    );
  if (val === false) return <span className="cmp-no">—</span>;
  return <span style={{ fontSize: 12, color: '#556458', fontWeight: 600 }}>{val}</span>;
}

function CheckIcon({ size = 18, color = '#10B981' }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.5">
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}


/* ═══════════════════════════════════════════
   VIEW 1 — Plans (existing, enhanced)
═══════════════════════════════════════════ */
/**
 * Load the live plan catalog, falling back to MOCK_PLANS until it arrives.
 *
 * The backend is the source of truth: if this page kept its own copy of the tiers
 * it would eventually disagree with the gate that enforces them — and the version
 * the customer read is the one they'd expect to be honoured.
 */
function useCatalog() {
  const [plans, setPlans] = useState(MOCK_PLANS);
  const [live, setLive] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getCatalog()
      .then((catalog) => {
        if (cancelled || !catalog?.plans?.length) return;
        const callMins = catalog.call_duration_minutes ?? 15;
        const callPrice = catalog.call_price_inr ?? 300;
        setPlans(catalog.plans.map((p) => {
          // Whether a tier is bought once or subscribed to is the backend's
          // call (`one_time` in the catalog response). The old inference is
          // kept as the fallback because the frontend and backend deploy
          // separately: a frontend that lands before the backend that grew
          // the field must not relabel a one-time purchase as monthly.
          // Both agree on today's catalog -- a paid tier with nothing that
          // renews, no monthly credits and no token budget, is Starter.
          const oneTime = p.one_time
            ?? (!!p.price_inr && !p.monthly_credits
                && !(p.weekly_token_limit ?? p.daily_token_limit));
          return {
            id: p.tier,
            name: p.name,
            price: p.price_inr,
            // Null unless the backend judged it a real saving — the decision is
            // made once, server-side, so no surface can render a crossed-out
            // number that saves the founder nothing.
            mrp: p.mrp_inr ?? null,
            oneTime,
            period: p.price_inr ? (oneTime ? ' once' : '/mo') : '',
            tag: p.tagline,
            popular: p.tier === 'pro',
            cta: p.price_inr ? `Start ${p.name}` : 'Current',
            features: [
              // Tokens, not credits: credits are an internal accounting unit.
              // Rs 199 has no metered surface at all, so it gets what it is.
              ...(p.features.includes('ally_chat')
                ? [`${(p.weekly_token_limit ?? p.daily_token_limit ?? 0)
                       .toLocaleString('en-IN')} tokens per week`,
                   'Talk to Ally']
                : ['One adaptive diagnosis', 'Your Clarity Report']),
              p.features.includes('voice_chat') ? 'Voice in chat' : 'Speak your answers',
              ...(p.features.includes('next_steps') ? ['Your Next Critical Steps'] : []),
              ...(p.features.includes('goals') ? ['Goals'] : []),
              ...(p.features.includes('plan_your_day') ? ['Plan Your Day'] : []),
              ...(p.features.includes('recommendations') ? ['Ally recommends your steps'] : []),
              ...(p.features.includes('vision') ? ['Vision'] : []),
              ...(p.features.includes('knowledge_chat') ? ['Work a framework with Ally'] : []),
              ...(p.features.includes('email_notifications') ? ['Email reminders from Ally'] : []),
              // The Knowledge libraries are deliberately absent -- see
              // KNOWLEDGE_LIBRARIES. They are open on every plan, so a bullet
              // under a price is the wrong place to say so.
              `Book a call · ₹${callPrice} / ${callMins} min`,
              ...(p.features.includes('priority_call') ? ['Priority call booking'] : []),
            ],
          };
        }));
        setLive(true);
      })
      .catch(() => { /* keep the fallback — a pricing page must always render */ });
    return () => { cancelled = true; };
  }, []);

  return { plans, live };
}

function PlansView({ plans: PLANS, onSelectPlan, currentPlan }) {
  return (
    <>
      {/* Hero */}
      <div className="pr-hero stagger d1">
        <div className="pr-eye">
          <span className="lv" />
          Transparent Pricing
        </div>
        {/* Demoted from h1: PlatformLayout's topbar already renders the page h1. */}
        <h2>Simple plans, <em>powerful</em> clarity</h2>
        <p>Pick the plan that matches how much you want Ally involved. Every plan
          includes a full diagnosis and your Clarity Report.</p>
      </div>

      {/* Plan cards */}
      <div className="plans stagger d2">
        {PLANS.map(plan => {
          const price = plan.price;
          const isCurrent = currentPlan === plan.id;
          return (
            <div key={plan.id} className={`plan-card${plan.popular ? ' popular' : ''}`}>
              {plan.popular && <div className="pc-ribbon">⭐ Most Popular</div>}
              <div className="pc-name">{plan.name}</div>
              <div className="pc-tag">{plan.tag}</div>
              <div className="pc-price">
                {plan.price === 0 ? (
                  <span className="amt" style={{ fontSize: 36 }}>Free</span>
                ) : (
                  <>
                    {plan.mrp && (
                      <span className="pc-mrp" aria-label={`Was ₹${plan.mrp.toLocaleString()}`}>
                        ₹{plan.mrp.toLocaleString()}
                      </span>
                    )}
                    <span className="cur">₹</span>
                    <span className="amt">{price.toLocaleString()}</span>
                    <span className="per">{plan.period}</span>
                  </>
                )}
              </div>
              {plan.price > 0 && <div className="pc-sub">{plan.oneTime ? 'one-time payment' : 'billed monthly'}</div>}
              <button
                id={`plan-cta-${plan.id}`}
                className={`pc-cta${isCurrent ? '' : ' primary'}`}
                onClick={() => {
                  if (!isCurrent && plan.id !== 'max') {
                    onSelectPlan({ ...plan, displayPrice: price });
                  }
                }}
                disabled={isCurrent}
              >
                {isCurrent ? '✓ Current Plan' : plan.cta}
              </button>
              <ul className="pc-feats">
                {plan.features.map((f, i) => (
                  <li key={i}>
                    <span className="fk">
                      <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="3">
                        <polyline points="2 6 5 9 10 3" />
                      </svg>
                    </span>
                    {f}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>

      {/* Open to everyone -- stated once, rather than repeated under each
          price as though it were something a plan buys. */}
      <div className="pr-open stagger d3">
        <div className="pr-open-t">
          <span className="pr-open-tag">Free for everyone</span>
          The Knowledge library is open on every plan — including Free.
        </div>
        <ul className="pr-open-list">
          {KNOWLEDGE_LIBRARIES.map(({ label, to }) => (
            <li key={to}>
              <Link to={to}>
                <CheckIcon size={14} />
                {label}
              </Link>
            </li>
          ))}
        </ul>
      </div>

      {/* Trust strip */}
      <div className="pr-trust stagger d3">
        <span>
          <svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></svg>
          Payments secured by Razorpay
        </span>
        <span>
          <svg viewBox="0 0 24 24"><rect x="3" y="11" width="18" height="10" rx="2" /><path d="M7 11V7a5 5 0 0110 0v4" /></svg>
          End-to-end encryption
        </span>
        <span>
          <svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="M9 12l2 2 4-4" /></svg>
          Your privacy, our priority
        </span>
      </div>

      {/* Comparison table */}
      <div className="cmp-head stagger d4">
        <h2>Full feature comparison</h2>
      </div>
      <div className="cmp-scroll stagger d4">
        <table className="cmp">
          <thead>
            <tr>
              <th scope="col" style={{ textAlign: 'left', padding: '16px' }}>Feature</th>
              {PLANS.map(p => (
                <th scope="col" key={p.id} className={p.popular ? 'cmp-col-pop' : ''}>
                  <div className="cmp-pn">{p.name}</div>
                  <div className="cmp-pp">{p.price === 0 ? 'Free' : `₹${p.price.toLocaleString()}${p.period}`}</div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {COMPARE_ROWS.map((row, i) => (
              <tr key={i} style={{ background: i % 2 === 0 ? 'transparent' : 'rgba(6,20,13,.02)' }}>
                <td style={{ fontWeight: 600, color: '#16241c', fontSize: 13 }}>{row.label}</td>
                {/* The header maps every plan but the body emitted only `free`
                    and `pro`, so Starter had a column heading and no cells and
                    every value under it was shifted one column left. */}
                {PLANS.map(p => (
                  <td key={p.id} className={p.popular ? 'cmp-col-pop' : ''}>
                    <CmpCell val={row[p.id]} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

/* ═══════════════════════════════════════════
   VIEW 2 — Checkout (Razorpay)
═══════════════════════════════════════════ */

/** Paise → a rupee string, without inventing precision the order lacks. */
function rupeesFromPaise(paise) {
  const rupees = (paise ?? 0) / 100;
  return rupees.toLocaleString('en-IN', {
    minimumFractionDigits: Number.isInteger(rupees) ? 0 : 2,
    maximumFractionDigits: 2,
  });
}

/**
 * Payment happens in Razorpay's own hosted widget, so this screen collects no
 * card, UPI or netbanking details at all. What used to be here was a mock form
 * behind a 2.2-second timer that charged nothing and then declared success —
 * and a real form in its place would have put card data in our DOM for no
 * reason, since Razorpay's widget is what must handle it.
 *
 * The order is created when the screen opens rather than on the Pay click, so
 * every amount rendered below is read straight off the order Razorpay will
 * charge against. The frontend adds nothing to it — no GST line, no rounding —
 * because the backend order carries no such line either (payments/service.py:
 * `amount_paise = plan.price_inr * 100`). A total here that disagreed with the
 * widget would be a broken promise about a price.
 */
function CheckoutView({ plan, onBack, onPaid }) {
  const [order, setOrder] = useState(null);
  const [orderError, setOrderError] = useState(null);
  const [payState, setPayState] = useState('idle'); // 'idle' | 'opening' | 'paid'
  const [payError, setPayError] = useState(null);
  const [prefill, setPrefill] = useState({ name: '', email: '' });

  /* The code the founder typed, and the quote the backend priced for it.
     `applied` is what the order was actually created with -- kept separate from
     the input so editing the box after applying does not silently change what
     they are about to pay for. */
  const [couponInput, setCouponInput] = useState('');
  const [applied, setApplied] = useState(null);
  const [couponError, setCouponError] = useState(null);
  const [couponBusy, setCouponBusy] = useState(false);

  /* Nothing started here may touch state after unmount: both the order request
     and the Razorpay popup outlive a "Back to Plans" click. */
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);

  const createOrder = useCallback((couponCode = null, trial = false) => {
    setOrder(null);
    setOrderError(null);
    setPayError(null);
    /* A trial code starts an autopay SUBSCRIPTION rather than a one-time
       order. Shaped like an order (amount_paise = what is paid today) so the
       rest of this view reads it the same way; `trial` switches the copy. */
    const request = trial
      ? startTrial(couponCode, plan.id).then(t => ({
        ...t, trial: true, amount_paise: t.upfront_paise, currency: 'INR',
      }))
      : startCheckout(plan.id, couponCode);
    return request
      .then((o) => { if (alive.current) setOrder(o); })
      .catch((err) => {
        if (!alive.current) return;
        /* A code that priced cleanly a moment ago can be gone by now -- the
           last slot of a capped code goes to whoever's order is created first.
           Drop it and rebuild at full price rather than stranding the founder
           on a checkout that cannot proceed. */
        if (couponCode) {
          setApplied(null);
          setCouponError(err?.detail || err?.message || 'That code is no longer available.');
          startCheckout(plan.id)
            .then((o) => { if (alive.current) setOrder(o); })
            .catch((e) => { if (alive.current) setOrderError(e); });
          return;
        }
        setOrderError(err);
      });
  }, [plan.id]);

  const applyCoupon = async () => {
    const code = couponInput.trim();
    if (!code || couponBusy) return;
    setCouponBusy(true);
    setCouponError(null);
    try {
      const quote = await validateCoupon(plan.id, code);
      if (!alive.current) return;
      setApplied(quote);
      /* Rebuild the order at the discounted price. The quote is a preview; the
         order is what Razorpay charges, and it must agree with the summary. */
      await createOrder(quote.code, Boolean(quote.trial_days));
    } catch (err) {
      if (!alive.current) return;
      setApplied(null);
      setCouponError(err?.detail || err?.message || 'That code could not be applied.');
    } finally {
      if (alive.current) setCouponBusy(false);
    }
  };

  const removeCoupon = () => {
    setApplied(null);
    setCouponInput('');
    setCouponError(null);
    createOrder();
  };

  useEffect(() => { createOrder(); }, [createOrder]);  // full price until a code is applied

  /* Prefill only. Razorpay asks for anything we cannot supply, so a failed
     profile fetch costs the founder a field, not the payment. */
  useEffect(() => {
    let cancelled = false;
    getProfile()
      .then((p) => {
        if (cancelled || !p) return;
        setPrefill({ name: p.full_name || '', email: p.email || '' });
      })
      .catch(() => { /* leave it to the widget */ });
    return () => { cancelled = true; };
  }, []);

  const handlePay = async () => {
    if (!order || payState !== 'idle') return;
    setPayError(null);
    setPayState('opening');
    track('begin_checkout', {
      currency: order.currency || 'INR',
      value: rupees(order.amount_paise),
      items: [{ item_id: plan?.id, item_name: plan?.name }],
    });
    let outcome;
    try {
      outcome = await openCheckout({ order, planName: plan.name, prefill });
    } catch (err) {
      // Checkout.js itself never loaded — nothing was charged.
      if (alive.current) {
        setPayState('idle');
        setPayError(err?.message || 'Could not open the payment window. Please try again.');
      }
      return;
    }
    if (!alive.current) return;

    if (outcome.status === 'paid') {
      /* Deliberately NOT "your plan is active". This callback is the founder's
         own browser telling us what it saw; the plan is granted by the signed
         payment.captured webhook, and the next screen is what waits for it. */
      setPayState('paid');
      /* The whole callback, not just the payment id: the activating screen
         hands it back to the backend, which checks its signature and asks
         Razorpay directly rather than waiting for the webhook. */
      onPaid({ plan, order, callback: outcome.response ?? null });
      return;
    }

    setPayState('idle');
    if (outcome.status === 'failed') {
      setPayError(outcome.error?.description
        || 'The payment did not go through. No money has been taken — you can try again.');
    } else {
      setPayError('Payment cancelled. You have not been charged.');
    }
  };

  /* All three read off the ORDER, never the quote: the order is what Razorpay
     will charge, so the summary cannot drift from the receipt. */
  const amountLabel = order ? `₹${rupeesFromPaise(order.amount_paise)}` : null;
  const listLabel = order?.list_amount_paise
    ? `₹${rupeesFromPaise(order.list_amount_paise)}` : null;
  const discountLabel = order?.discount_paise
    ? `₹${rupeesFromPaise(order.discount_paise)}` : null;
  const busy = payState !== 'idle';
  const trial = order?.trial ? order : null;
  const firstChargeDate = trial ? fmtRenewalDate(trial.trial_ends_at) : null;
  const recurringLabel = trial ? `₹${rupeesFromPaise(trial.recurring_paise)}` : null;

  return (
    <div className="bl-checkout-wrap stagger d1">
      {/* Back */}
      <button id="checkout-back-btn" className="bl-back-btn" onClick={onBack} disabled={busy}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
          <polyline points="15 18 9 12 15 6" />
        </svg>
        Back to Plans
      </button>

      <div className="bl-checkout-grid">
        {/* ── Left: Pay ── */}
        <div className="bl-checkout-form-col">
          <div className="bl-section-label">Secure Payment</div>

          <h3 className="bl-pay-heading">
            {trial ? `Start your ${trial.trial_days}-day ${plan.name} trial` : `Pay for ${plan.name}`}
          </h3>
          <p className="bl-pay-lede">
            You&apos;ll complete payment in Razorpay&apos;s secure window — card, UPI,
            net banking and wallets are all available there. Your payment details
            are entered on Razorpay and never touch GoXL Ally.
          </p>

          {orderError && (
            <div className="bl-pay-alert err" role="alert">
              <strong>We couldn&apos;t start this payment.</strong>
              <span>{orderError.detail || orderError.message || 'Please try again in a moment.'}</span>
              <button type="button" className="bl-link-btn" onClick={createOrder}>
                Try again
              </button>
              {/* The backend logs every failed checkout under this id, so a
                  founder who emails "it didn't work" can quote the one thing
                  that finds the exact log line -- without which the message
                  above is all anyone has to go on. */}
              {orderError.data?.request_id && (
                <small className="bl-pay-ref">Reference: {orderError.data.request_id}</small>
              )}
            </div>
          )}

          {payError && (
            <div className="bl-pay-alert warn" role="alert">
              <span>{payError}</span>
            </div>
          )}

          {/* The autopay terms, stated before the founder pays -- in plain
              numbers and dates, not fine print. Razorpay shows the recurring
              amount again when the mandate is approved; this is so nobody
              reaches that screen surprised. */}
          {trial && (
            <div className="bl-trial-terms" role="note">
              <strong>How your trial works</strong>
              <ul>
                <li><b>Today:</b> pay {amountLabel} for {trial.trial_days} days of {plan.name}.</li>
                <li><b>From {firstChargeDate}:</b> autopay charges {recurringLabel} for each month of {plan.name}, until you cancel.</li>
                <li><b>Cancel anytime</b> from Billing before {firstChargeDate} and you won&apos;t be charged {recurringLabel}.</li>
                <li>We&apos;ll email you 2 days before the first charge.</li>
              </ul>
              <small>In the next step you&apos;ll approve autopay (UPI AutoPay, card or bank) for {recurringLabel}/month.</small>
            </div>
          )}

          {/* Discount code. Sits above Pay because it changes what Pay costs,
              and a founder who spots it afterwards has already committed. */}
          <div className="bl-coupon">
            {applied ? (
              <div className="bl-coupon-applied">
                <span className="bl-coupon-code">{applied.code}</span>
                <span className="bl-coupon-saved">
                  {applied.trial_days
                    ? `${applied.trial_days}-day trial · ₹${applied.payable_inr.toLocaleString('en-IN')}`
                    : <>&minus;&#8377;{applied.discount_inr.toLocaleString('en-IN')}</>}
                </span>
                <button type="button" className="bl-link-btn" onClick={removeCoupon}
                        disabled={busy}>
                  Remove
                </button>
              </div>
            ) : (
              <div className="bl-coupon-entry">
                <input
                  id="checkout-coupon-input"
                  type="text"
                  className="bl-coupon-input"
                  placeholder="Discount code"
                  value={couponInput}
                  autoComplete="off"
                  autoCapitalize="characters"
                  spellCheck="false"
                  disabled={couponBusy || busy}
                  onChange={(e) => setCouponInput(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); applyCoupon(); } }}
                />
                <button type="button" className="bl-coupon-apply"
                        onClick={applyCoupon}
                        disabled={!couponInput.trim() || couponBusy || busy}>
                  {couponBusy ? 'Checking…' : 'Apply'}
                </button>
              </div>
            )}
            {couponError && (
              <p className="bl-coupon-err" role="alert">{couponError}</p>
            )}
            {applied?.description && !couponError && (
              <p className="bl-coupon-note">{applied.description}</p>
            )}
          </div>

          <button
            id="checkout-pay-btn"
            type="button"
            className={`bl-pay-btn${busy ? ' loading' : ''}`}
            onClick={handlePay}
            disabled={!order || busy}
          >
            {busy ? (
              <>
                <span className="bl-spinner" />
                {payState === 'paid' ? 'Payment received…' : 'Opening Razorpay…'}
              </>
            ) : (
              <>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                </svg>
                {order
                  ? (trial ? `Pay ${amountLabel} & start trial` : `Pay ${amountLabel}`)
                  : 'Preparing secure checkout…'}
              </>
            )}
          </button>

          <p className="bl-pay-note">
            🔒 Payments are processed by Razorpay. GoXL Ally never sees or stores
            your card details.
          </p>

          {order && (
            <p className="bl-pay-order-ref">
              {trial ? `Subscription reference: ${trial.subscription_id}`
                : `Order reference: ${order.order_id}`}
            </p>
          )}
        </div>

        {/* ── Right: Order Summary ── */}
        <div className="bl-order-summary">
          <div className="bl-section-label">Order Summary</div>

          <div className="bl-os-plan-badge">
            <div className="bl-os-plan-name">{plan.name} Plan</div>
            <div className="bl-os-plan-tag">{plan.tag}</div>
            <div className="bl-os-plan-cycle">
              {trial ? `${trial.trial_days}-day trial, then autopay monthly`
                : plan.oneTime ? 'One-time payment' : 'Billed Monthly'}
            </div>
          </div>

          <ul className="bl-os-feats">
            {plan.features.map((f, i) => (
              <li key={i}>
                <CheckIcon size={14} />
                {f}
              </li>
            ))}
          </ul>

          {/* Every figure here comes from the order the backend created, so what
              the founder reads is exactly what Razorpay will charge. */}
          {trial ? (
            <div className="bl-os-breakdown">
              <div className="bl-os-line">
                <span>{trial.trial_days}-day trial ({trial.coupon_code})</span>
                <span>{amountLabel}</span>
              </div>
              <div className="bl-os-line">
                <span>From {firstChargeDate}, monthly by autopay</span>
                <span>{recurringLabel}/mo</span>
              </div>
              <div className="bl-os-total">
                <span>Payable today</span>
                <span>{amountLabel}</span>
              </div>
            </div>
          ) : (
          <div className="bl-os-breakdown">
            <div className="bl-os-line">
              <span>{plan.name} ({plan.oneTime ? 'One-time' : 'Monthly'})</span>
              <span>{listLabel ?? amountLabel ?? '—'}</span>
            </div>
            {discountLabel && (
              <div className="bl-os-line bl-os-discount">
                <span>Discount ({order.coupon_code})</span>
                <span>&minus;{discountLabel}</span>
              </div>
            )}
            <div className="bl-os-total">
              <span>Total payable</span>
              <span>{amountLabel ?? '—'}</span>
            </div>
          </div>
          )}

          <div className="bl-os-trust">
            <span>Payments secured by Razorpay</span>
            <span>Your plan activates as soon as payment is confirmed</span>
            {trial && <span>Cancel autopay anytime from Billing</span>}
            <span>No card details are stored by GoXL Ally</span>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ═══════════════════════════════════════════
   VIEW 2b — Activating (settling the payment)
═══════════════════════════════════════════ */
/**
 * The gap between "Razorpay says paid" and "the founder is on the plan".
 *
 * Razorpay's success callback runs in the founder's own tab, so it grants
 * nothing here — the plan is granted server-side. Two things can do that, and
 * this screen uses both:
 *
 *  1. POST /payments/confirm, fired once, immediately. It hands the backend
 *     the callback and the backend asks Razorpay itself whether the payment
 *     is captured. This is what normally ends the wait, about a round trip
 *     after the founder pays.
 *  2. The signed payment.captured webhook, which arrives on Razorpay's own
 *     schedule — seconds, sometimes much longer.
 *
 * The poll below covers both: it is what confirms case 1 actually landed, and
 * what catches case 2 if confirm could not settle it (the capture had not
 * happened yet at Razorpay, or the confirm request itself failed). So a
 * failed confirm costs the founder nothing but the old wait, which is exactly
 * what makes it safe to fire and forget.
 */
function ActivatingView({ plan, order, callback, onActivated, onViewStatus }) {
  const [timedOut, setTimedOut] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // Bumped by "Check again", which restarts the wait rather than reloading the
  // page -- a founder who has already paid should never have to guess whether
  // refreshing costs them the payment.
  const [round, setRound] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setTimedOut(false);
    const ticker = setInterval(() => { if (!cancelled) setAttempt(a => a + 1); }, 1000);

    /* Fire the confirmation, then wait regardless of how it goes. Its answer
       is never read as authority here -- the poll below asks the backend what
       tier the founder is actually on, which is the same question it asked
       before this endpoint existed. A rejected or failed confirm therefore
       degrades to the webhook wait rather than to an error the founder can do
       nothing about. */
    /* REPORTED, not swallowed. These used to discard the rejection entirely,
       on the reasoning that the webhook is the backstop -- which is true right
       up until the webhook is also missing, and then a founder has paid for a
       plan they do not hold and nothing anywhere says so. That happened on the
       first real trial. The poll below still decides what the founder sees, so
       reporting changes nothing for them; it just means the failure leaves a
       trace someone can find. `reconcile_unsettled_trials` on the backend is
       what actually rescues the payment. */
    const reportConfirmFailure = (err, source) => reportError(err, { source });

    if (callback?.razorpay_payment_id && order?.subscription_id) {
      confirmTrial(callback)
        .catch(err => reportConfirmFailure(err, 'billing.confirmTrial'));
    } else if (callback?.razorpay_payment_id && order?.order_id) {
      confirmPayment({
        order_id: order.order_id,
        razorpay_payment_id: callback.razorpay_payment_id,
        razorpay_signature: callback.razorpay_signature,
      }).catch(err => reportConfirmFailure(err, 'billing.confirmPayment'));
    }

    /* While we wait, ASK. A card payment has already told us through the
       confirm call above; a UPI AutoPay founder never will, because they
       approve the mandate in their UPI app once Checkout has closed. Nudging
       the backend to re-read Razorpay is what makes those two founders wait
       the same handful of seconds instead of one of them waiting forever. */
    const nudge = order?.subscription_id
      ? () => settleTrial(order.subscription_id)
      : null;

    waitForPlanActivation(plan.id, { isCancelled: () => cancelled, nudge })
      .then((result) => {
        if (cancelled) return;
        if (result.activated) onActivated(result.entitlements);
        else if (result.timedOut) setTimedOut(true);
      });

    return () => { cancelled = true; clearInterval(ticker); };
    // `attempt` is display-only and must not restart the wait.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan.id, round]);

  return (
    <div className="bl-success-wrap stagger d1">
      <div className={`bl-activating-icon${timedOut ? ' slow' : ''}`}>
        {timedOut ? (
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
            <circle cx="12" cy="12" r="10" /><polyline points="12 6 12 12 16 14" />
          </svg>
        ) : (
          <span className="bl-spinner dark" />
        )}
      </div>

      {timedOut ? (
        <>
          <h2 className="bl-success-title">Payment received — activation is taking longer than usual</h2>
          <p className="bl-success-sub">
            Your payment went through and nothing is lost. {plan.name} is
            activated once our payment provider confirms the charge, and that
            confirmation is running late. It usually lands within a few minutes.
          </p>
        </>
      ) : (
        <>
          <h2 className="bl-success-title">Payment received. Activating your plan…</h2>
          <p className="bl-success-sub">
            We&apos;re confirming your payment with Razorpay and switching you to
            {' '}{plan.name}. This usually takes a few seconds — please keep this
            page open.
          </p>
        </>
      )}

      <div className="bl-success-details">
        <div className="bl-sd-row"><span>Plan</span><strong>{plan.name}</strong></div>
        {order && (
          <>
            <div className="bl-sd-row">
              <span>Amount paid</span>
              <strong>₹{rupeesFromPaise(order.amount_paise)}</strong>
            </div>
            <div className="bl-sd-row"><span>Order reference</span><strong>{order.order_id}</strong></div>
          </>
        )}
        <div className="bl-sd-row">
          <span>Status</span>
          <strong className={`bl-status-badge ${timedOut ? 'pending' : 'active'}`}>
            {timedOut ? 'Awaiting confirmation' : `Activating${'.'.repeat(attempt % 4)}`}
          </strong>
        </div>
      </div>

      {timedOut && (
        <>
          <button id="activation-recheck-btn" className="bl-pay-btn"
                  onClick={() => setRound(r => r + 1)}>
            Check again
          </button>
          <p className="bl-pay-note">
            Still not showing?{' '}
            <button type="button" className="bl-link-btn" onClick={onViewStatus}>
              Go to My Subscription
            </button>
            {' '}or email info@goxl.in with the order reference above.
          </p>
        </>
      )}
    </div>
  );
}

/* ═══════════════════════════════════════════
   VIEW 3 — Payment Success / Confirmation
═══════════════════════════════════════════ */
function SuccessView({ plan, order, onViewStatus, onReturn }) {
  const [founder, setFounder] = useState(null);
  useEffect(() => { getProfile().then(setFounder).catch(() => setFounder(null)); }, []);
  return (
    <div className="bl-success-wrap stagger d1">
      <div className="bl-success-icon">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
          <polyline points="20 6 9 17 4 12" />
        </svg>
      </div>
      <h2 className="bl-success-title">Payment Successful!</h2>
      <p className="bl-success-sub">
        Welcome to the <strong>{plan.name} Plan</strong>. Your {plan.oneTime ? 'plan' : 'subscription'} is now active.
        A payment receipt has been sent to <strong>{founder?.email ?? 'your email'}</strong>.
      </p>
      <div className="bl-success-details">
        <div className="bl-sd-row"><span>Plan</span><strong>{plan.name}</strong></div>
        {/* The order's own amount, not a recomputed one: this is the figure
            Razorpay charged, so it cannot drift from the receipt. */}
        <div className="bl-sd-row">
          <span>Amount charged</span>
          <strong>₹{rupeesFromPaise(order?.amount_paise)}{plan.oneTime ? '' : '/mo'}</strong>
        </div>
        <div className="bl-sd-row"><span>Billing cycle</span><strong>{plan.oneTime ? 'One-time' : 'Monthly'}</strong></div>
        {/* Was the literal "Aug 2026". Computed the same way the backend will
            stamp it on capture, so the date quoted here is the one that shows
            on the subscription afterwards. */}
        {!plan.oneTime && (
          <div className="bl-sd-row">
            <span>Next renewal</span>
            <strong>{fmtRenewalDate(oneMonthFromToday().toISOString())}</strong>
          </div>
        )}
        {order && (
          <div className="bl-sd-row"><span>Order reference</span><strong>{order.order_id}</strong></div>
        )}
        <div className="bl-sd-row"><span>Status</span><strong className="bl-status-badge active">Active</strong></div>
      </div>
      {/* Arrived from the report's unlock screen: the report is what they
          paid to read, so that is the first button, not their subscription. */}
      {onReturn && (
        <button id="view-report-btn" className="bl-pay-btn" onClick={onReturn}>
          View my Clarity Report
        </button>
      )}
      <button
        id="view-subscription-btn"
        className={onReturn ? 'bl-link-btn' : 'bl-pay-btn'}
        style={onReturn ? { marginTop: 14 } : undefined}
        onClick={onViewStatus}
      >
        View My Subscription
      </button>
    </div>
  );
}

/* ═══════════════════════════════════════════
   VIEW 4 — Subscription Status
═══════════════════════════════════════════ */
function StatusView({ onUpgrade, currentPlan, subscription, onSubscriptionChange }) {
  const [cancelModal, setCancelModal] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [cancelError, setCancelError] = useState(null);
  /* Cancel exists only where something actually renews: an autopay
     subscription. A one-time purchase has nothing to stop, and the old modal
     -- which promised a cancellation, showed a hard-coded date and did
     nothing -- is gone. */
  const autopayOn = Boolean(subscription?.autopay_active);
  const inTrial = subscription?.status === 'trial';
  const accessUntil = subscription?.access_until ? fmtRenewalDate(subscription.access_until) : null;

  const confirmCancel = async () => {
    setCancelBusy(true);
    setCancelError(null);
    try {
      await cancelAutopay();
      const me = await getMyPlan().catch(() => null);
      onSubscriptionChange?.(me?.subscription || {
        ...subscription, status: 'cancelled', autopay_active: false, next_charge_at: null,
      });
      setCancelModal(false);
    } catch (err) {
      setCancelError(err?.detail || err?.message || 'Could not cancel right now. Please try again.');
    } finally {
      setCancelBusy(false);
    }
  };
  /* MOCK_PLANS lists the three PAID tiers, so `free` matches nothing -- and the
     old fallback was `|| MOCK_PLANS[1]`, which is Plus at Rs 499. A founder who
     had never paid a rupee opened this page and was told, with an Active badge
     and a Cancel Plan button, that they were on Plus. Nothing here is a
     subscription unless a paid tier matched. */
  const plan = MOCK_PLANS.find(p => p.id === currentPlan) || null;

  if (!plan) {
    return (
      <div className="bl-status-wrap stagger d1">
        <div className="bl-status-header">
          <div>
            <div className="bl-section-label">Current Subscription</div>
            <h2 className="bl-status-plan-name">Ally Free</h2>
            <p className="bl-status-renew">
              No paid plan yet. You are on the free tier.
            </p>
          </div>
          <div className="bl-status-actions">
            <button id="upgrade-plan-btn" className="bl-action-btn primary" onClick={onUpgrade}>
              See plans
            </button>
          </div>
        </div>

        <div className="bl-invoice-section">
          <div className="bl-section-label" style={{ marginBottom: 14 }}>Billing History</div>
          <p className="dash-empty">
            No invoices yet. Once billing is live, your receipts will appear here.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="bl-status-wrap stagger d1">
      {/* Cancel modal */}
      {cancelModal && autopayOn && (
        <div className="bl-modal-overlay" onClick={() => !cancelBusy && setCancelModal(false)}>
          <div className="bl-modal" onClick={e => e.stopPropagation()}>
            <div className="bl-modal-icon warn">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z" />
                <line x1="12" y1="9" x2="12" y2="13" />
                <line x1="12" y1="17" x2="12.01" y2="17" />
              </svg>
            </div>
            <h3>Cancel autopay?</h3>
            <p>
              {inTrial
                ? <>You won&apos;t be charged {`₹${(subscription.next_charge_inr ?? plan.price).toLocaleString('en-IN')}`}. You keep {plan.name} until your trial ends on <strong>{accessUntil}</strong>, then move to the Free plan.</>
                : <>No further charges. You keep {plan.name} until <strong>{accessUntil}</strong> — the end of the month you&apos;ve paid for — then move to the Free plan.</>}
            </p>
            {cancelError && <p className="bl-coupon-err" role="alert">{cancelError}</p>}
            <div className="bl-modal-actions">
              <button id="cancel-confirm-btn" className="bl-modal-btn danger" onClick={confirmCancel}
                      disabled={cancelBusy}>
                {cancelBusy ? 'Cancelling…' : 'Yes, cancel autopay'}
              </button>
              <button id="cancel-dismiss-btn" className="bl-modal-btn ghost"
                      onClick={() => setCancelModal(false)} disabled={cancelBusy}>
                Keep my plan
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="bl-status-header">
        <div>
          <div className="bl-section-label">Current Subscription</div>
          <h2 className="bl-status-plan-name">
            {plan.name} Plan
            <span className="bl-status-badge active">{inTrial ? 'Trial' : 'Active'}</span>
          </h2>
          {/* Was the literal "August 1, 2026", shown to every founder on every
              plan -- so it was wrong for everyone the day it was written, and
              by September it was advertising a renewal date in the past. The
              real one is stamped on the subscription when the payment is
              captured; when there is no row behind the plan (an admin grant),
              the date is omitted rather than guessed. */}
          {subscription?.autopay
            ? (
              <p className="bl-status-renew">
                {autopayOn
                  ? <>{inTrial ? 'Trial ends' : 'Next charge'}: <strong>{fmtRenewalDate(subscription.next_charge_at)}</strong> · autopay ₹{(subscription.next_charge_inr ?? plan.price).toLocaleString('en-IN')}/mo</>
                  : <>Autopay cancelled · {plan.name} until <strong>{accessUntil}</strong>, then Free</>}
              </p>
            )
            : plan.oneTime
            ? <p className="bl-status-renew">One-time purchase · ₹{plan.price.toLocaleString()}</p>
            : (
              <p className="bl-status-renew">
                {subscription?.renews_at
                  ? <>Next renewal: <strong>{fmtRenewalDate(subscription.renews_at)}</strong> · </>
                  : null}
                ₹{plan.price.toLocaleString()}/mo
              </p>
            )}
        </div>
        <div className="bl-status-actions">
          <button id="upgrade-plan-btn" className="bl-action-btn primary" onClick={onUpgrade}>
            Upgrade Plan
          </button>
          {autopayOn && (
            <button id="cancel-plan-btn" className="bl-action-btn ghost" onClick={() => setCancelModal(true)}>
              Cancel autopay
            </button>
          )}
        </div>
      </div>

      {/* The usage meters that stood here were mock numbers (8 of 10 diagnoses,
          unlimited chat) that no plan matches: every plan is one diagnosis per
          account and chat is metered by tokens. Real meters need real usage
          data from the API; until then nothing is better than fiction. */}

      {/* Plan features included */}
      <div className="bl-incl-section">
        <div className="bl-section-label" style={{ marginBottom: 14 }}>What's included in {plan.name}</div>
        <div className="bl-incl-grid">
          {plan.features.map((f, i) => (
            <div key={i} className="bl-incl-item">
              <CheckIcon size={15} />
              {f}
            </div>
          ))}
        </div>
      </div>

      {/* Invoice history */}
      {/* This table listed four invoices -- INV-2026-007 at ₹999 "Paid", and
          three more -- for every founder who opened the page, with a PDF button
          that did nothing. They were invented: there is no invoice endpoint in
          the API at all. Fabricated payment records are not a placeholder, so
          the section says what is true until billing history actually exists. */}
      <div className="bl-invoice-section">
        <div className="bl-section-label" style={{ marginBottom: 14 }}>Billing History</div>
        <p className="dash-empty">
          No invoices yet. Once billing is live, your receipts will appear here.
        </p>
      </div>
    </div>
  );
}

/* ═══════════════════════════════════════════
   ROOT COMPONENT
═══════════════════════════════════════════ */
export default function Billing() {
  /* PlanRequiredGate redirects a founder with no features here and passes
     `needsPlan` in the navigation state. Nothing read it until now, so somebody
     finishing onboarding was bounced onto a pricing page with no explanation of
     why they had left the page they asked for. This is that explanation. */
  const { state: navState } = useLocation();
  const needsPlan = Boolean(navState?.needsPlan);
  /* The report's unlock screen sends the founder here with the plan they
     picked (`selectPlan`) and where to go once it is active (`returnTo`), so
     they land straight in checkout and come back to the report afterwards.
     Only same-app paths are honoured for `returnTo`. */
  const preselect = navState?.selectPlan || null;
  const returnTo = typeof navState?.returnTo === 'string' && navState.returnTo.startsWith('/app/')
    ? navState.returnTo : null;
  const navigate = useNavigate();
  const { plans, live } = useCatalog();
  const preselectDone = useRef(false);

  // 'plans' | 'checkout' | 'activating' | 'success' | 'status'
  const [view, setView] = useState('plans');
  const [selectedPlan, setSelectedPlan] = useState(null);
  // The order the founder actually paid against, kept so the activating and
  // success screens can quote the charged amount and order reference rather
  // than a price recomputed from the catalog.
  const [paidOrder, setPaidOrder] = useState(null);
  // Razorpay's own success callback, forwarded to POST /payments/confirm so the
  // backend can settle the payment with Razorpay immediately instead of the
  // founder waiting out the webhook. Proof of nothing on its own — the backend
  // verifies its signature and re-reads the payment before granting.
  const [paidCallback, setPaidCallback] = useState(null);
  // Was hardcoded to 'starter' -- every founder, on any plan, saw Starter marked
  // "Current Plan" here regardless of what they actually pay for.
  const [currentPlan, setCurrentPlan] = useState(null);
  // The founder's real subscription row, for the renewal date below. Kept
  // separately from `currentPlan` because a founder can be on a paid tier with
  // no subscription row (an admin grant), and the date must then be absent
  // rather than invented.
  const [subscription, setSubscription] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getMyPlan()
      .then((p) => {
        if (cancelled) return;
        setCurrentPlan(p?.tier || 'free');
        setSubscription(p?.subscription || null);
      })
      .catch(() => { if (!cancelled) setCurrentPlan('free'); });
    return () => { cancelled = true; };
  }, []);

  const handleSelectPlan = plan => {
    setSelectedPlan(plan);
    setPaidOrder(null);
    setPaidCallback(null);
    setView('checkout');
  };

  // Waits for the live catalog so the checkout quotes the real price, and
  // runs once: going "Back" from checkout must leave them on the plans list.
  useEffect(() => {
    if (!preselect || !live || preselectDone.current) return;
    preselectDone.current = true;
    const plan = plans.find(p => p.id === preselect);
    if (plan && plan.price > 0 && plan.id !== currentPlan) {
      handleSelectPlan({ ...plan, displayPrice: plan.price });
    }
  }, [preselect, live, plans, currentPlan]);

  /* Razorpay reported a captured payment. That is NOT authority to show the
     plan as active: the grant happens server-side, either from the founder's
     confirmation being checked against Razorpay or from the signed webhook, so
     this only moves to the screen that settles it. */
  const handlePaid = ({ plan, order, callback }) => {
    setSelectedPlan(plan);
    setPaidOrder(order);
    setPaidCallback(callback);
    setView('activating');
  };

  /* The backend itself now reports the new tier. */
  const handleActivated = (entitlements) => {
    // Only now, with the backend having confirmed the plan -- not on the
    // browser's "paid" callback. transaction_id is the Razorpay order (or the
    // autopay subscription), so GA4 de-duplicates a reload of this screen.
    track('purchase', {
      transaction_id: paidOrder?.order_id || paidOrder?.subscription_id,
      currency: paidOrder?.currency || 'INR',
      value: rupees(paidOrder?.amount_paise),
      items: [{ item_id: selectedPlan?.id, item_name: selectedPlan?.name }],
    });
    if (entitlements?.tier) setCurrentPlan(entitlements.tier);
    if (entitlements) setSubscription(entitlements.subscription || null);
    // The shell's plan badge reads a module-level cache filled once per
    // session. It is not remounted by activating a plan, so without this a
    // founder who has just paid keeps seeing the plan they left behind --
    // on every screen -- until they reload the page.
    refreshPlanName();
    setView('success');
  };

  return (
    <div className="pad bill-wrap">
      {/* Shown only on arrival from the gate, and only while they are still
          choosing -- once they are in checkout the reason they came is no
          longer the thing on their mind. */}
      {needsPlan && view === 'plans' && (
        <div className="bl-needs-plan" role="status">
          <strong>You're through onboarding.</strong> Choose a plan to open Ally
          — your diagnosis, your Clarity Report and everything after it.
        </div>
      )}

      {/* Top nav tabs (when not in plans view) */}
      {view !== 'plans' && view !== 'checkout' && view !== 'activating' && (
        <div className="bl-top-tabs">
          <button
            id="tab-plans"
            className={`bl-top-tab${view === 'plans' ? ' active' : ''}`}
            onClick={() => setView('plans')}
          >
            Plans & Pricing
          </button>
          <button
            id="tab-status"
            className={`bl-top-tab${view === 'status' || view === 'success' ? ' active' : ''}`}
            onClick={() => setView('status')}
          >
            My Subscription
          </button>
        </div>
      )}

      {view === 'plans' && (
        <PlansView
          plans={plans}
          onSelectPlan={handleSelectPlan}
          currentPlan={currentPlan}
        />
      )}

      {view === 'checkout' && selectedPlan && (
        <CheckoutView
          plan={selectedPlan}
          onBack={() => setView('plans')}
          onPaid={handlePaid}
        />
      )}

      {view === 'activating' && selectedPlan && (
        <ActivatingView
          plan={selectedPlan}
          order={paidOrder}
          callback={paidCallback}
          onActivated={handleActivated}
          onViewStatus={() => setView('status')}
        />
      )}

      {view === 'success' && selectedPlan && (
        <SuccessView
          plan={selectedPlan}
          order={paidOrder}
          onViewStatus={() => setView('status')}
          onReturn={returnTo ? () => navigate(returnTo) : null}
        />
      )}

      {view === 'status' && (
        <StatusView
          currentPlan={currentPlan}
          subscription={subscription}
          onSubscriptionChange={setSubscription}
          onUpgrade={() => setView('plans')}
        />
      )}

      {/* Persistent tab switcher at bottom when on plans */}
      {view === 'plans' && (
        <div className="bl-manage-link stagger d5">
          Already subscribed?{' '}
          <button id="manage-sub-btn" className="bl-link-btn" onClick={() => setView('status')}>
            Manage your subscription →
          </button>
        </div>
      )}
    </div>
  );
}
