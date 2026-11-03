/**
 * AI spend — what the model costs us, and where it goes.
 *
 * Distinct from the Usage page next to it. That one answers "how much have
 * founders consumed", from the daily token meter and one blended rate. This
 * answers "what is the model costing us, per job", from the per-call log:
 * real per-model token counts, the prompt-cache columns, and the retry
 * counters.
 *
 * EVERY DOLLAR HERE IS OUR OWN ESTIMATE. It is arithmetic over a price list we
 * keep by hand; the provider never tells us what a call cost. The real bill is
 * the Cost page in the Anthropic Console, and this page says so at the top
 * rather than in a footnote — a number that looks like a bill gets reconciled
 * against one.
 *
 * What it is genuinely for is the thing an invoice cannot tell you: an invoice
 * does not know what a "next question" call is, so it cannot tell you that
 * picking the next question costs more than writing the whole report.
 */

import { useCallback, useEffect, useState } from 'react';
import { getLlmSpend, getProviderSpend } from '../../services/admin';
import { EmptyState, ErrorState, Loading } from './AdminUI';
import SpendChart from './SpendChart';

const n = (v) => (typeof v === 'number' ? v.toLocaleString('en-IN') : v ?? '—');
const pct = (v) => (typeof v === 'number' ? `${v.toFixed(1)}%` : '—');

/** Four decimals, for the per-job table: one day of one cheap model really does
 *  cost $0.0062, and rounding that to cents prints it as free. */
const usd = (v) => (typeof v === 'number' ? `$${v.toFixed(4)}` : '—');

/** Two decimals, for the big cards at the top. `$1.0009` reads like a reading
 *  off an instrument; nobody deciding anything needs the last two digits of a
 *  monthly total, and the precision made the headline harder to take in than
 *  the detail it summarises. Sub-cent totals keep four, because `$0.00` as a
 *  headline would say "nothing is happening" when something is. */
const usdBig = (v) => {
  if (typeof v !== 'number') return '—';
  return Math.abs(v) < 0.01 && v !== 0 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
};

/** Milliseconds are how the database stores it, not how a person reads it:
 *  `2,789 ms` takes a beat to turn into "under three seconds". */
const ms = (v) => {
  if (typeof v !== 'number') return '—';
  return v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${n(v)} ms`;
};

/** A job's name, in words a reader has a chance with. Falls back to the raw
 *  key rather than hiding a task nobody has named yet. */
const JOB_NAMES = {
  next_question_selection: 'Picking the next question',
  answer_interpretation: 'Reading an answer',
  diagnosis_reasoning: 'Working out the diagnosis',
  report_narrative: 'Writing the report',
  archetype_assignment: 'Assigning an archetype',
  founder_dna_dimension_resolution: 'Founder DNA cards',
  answer_consistency: 'Checking answers agree',
  distress_detection: 'Spotting distress',
  first_impression: 'First impression',
  support_routing: 'Help bot — finding answers',
  support_answer: 'Help bot — writing a reply',
  daily_quote_selection: 'Daily line on the dashboard',
  action_plan_method: 'How to do a next step',
  ally_chat: 'Talking to Ally',
  // Four jobs used to arrive here as one line called "Working out the
  // diagnosis", because they share a routing row (see LLMJob, backend). They
  // are logged under their own names now, so each can be read on its own.
  recommendation_fallback: 'Advice for an uncovered root cause',
  action_plan_balance: 'Balancing the report\u2019s action plan',
  session_calibration: 'Reviewing a finished session',
  stage_inference: 'Working out the founder\u2019s stage',
  // Billed per minute of audio, not by tokens -- so it shows calls and no
  // token counts, which is the truth about it rather than a gap.
  voice_transcription: 'Voice typing (speech to text)',
};
const jobName = (key) => JOB_NAMES[key] || key.replace(/_/g, ' ');

/** "2 Nov", or a single day when a fault started and ended the same day. */
const dayLabel = (iso) => {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
};

const whenRange = (first, last) =>
  (first && last && first !== last
    ? `${dayLabel(first)} – ${dayLabel(last)}`
    : dayLabel(first || last));

/**
 * The provider's error text, read as a cause someone can act on.
 *
 * The raw message is still shown underneath. This is the one-line reading of
 * it, because "anthropic: HTTP 401 {...}" tells a reader nothing about whose
 * problem it is or whether it is still happening, and those are the only two
 * things worth knowing at a glance. Each shape below is produced at a known
 * place in services/llm/providers/_base.py.
 */
const FAILURE_CAUSES = [
  [/HTTP 401|HTTP 403|invalid.*api.?key|unauthor/i,
   'Our API key was rejected', 'ours'],
  [/HTTP 404|model.*not.*found|unknown model|does not exist/i,
   'The model name we asked for does not exist', 'ours'],
  [/HTTP 429|rate.?limit|quota/i,
   'We were rate-limited or out of quota', 'theirs'],
  [/after \d+ attempts/i,
   'The provider kept failing and we gave up', 'theirs'],
  [/non-JSON|could not parse|malformed/i,
   'They answered with something unreadable', 'theirs'],
  [/timeout|timed out/i, 'The provider did not answer in time', 'theirs'],
  [/HTTP 5\d\d/i, 'The provider had a server error', 'theirs'],
];

/** `{ label, blame }`. blame drives nothing but the wording -- a key we revoked
 *  and a vendor outage need different people, and a reader should not have to
 *  work that out from an HTTP code. */
const readFailure = (error) => {
  const text = error || '';
  if (!text.trim()) return { label: 'Failed with no message recorded', blame: 'unknown' };
  for (const [pattern, label, blame] of FAILURE_CAUSES) {
    if (pattern.test(text)) return { label, blame };
  }
  return { label: 'Something else', blame: 'unknown' };
};

const BLAME_NOTE = {
  ours: 'Ours to fix',
  theirs: 'The provider',
  unknown: 'Needs a look',
};

const WASTE_KINDS = {
  retry: 'Sent again after an unreadable reply',
  not_json: 'Reply was not usable',
  missing_fields: 'Reply was missing what we needed',
  empty: 'Reply came back empty',
  off_list: 'Answered with something we did not offer',
};

/** Provider names as a person says them. An unknown key falls through to itself
 *  rather than being hidden: a provider we have not named is still real spend. */
const PROVIDER_NAMES = {
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  gemini: 'Gemini',
  aws: 'AWS',
};
const providerName = (key) => PROVIDER_NAMES[key] || key;

/** AWS is a different KIND of number and the page must not let it look like the
 *  others. Anthropic and OpenAI figures are our own count of our own calls,
 *  priced by us. AWS comes from Cost Explorer — the actual bill. AWS also makes
 *  no AI calls, so it has no per-job breakdown and never appears in
 *  `llm_call_log`; its tab is driven entirely by the provider-spend endpoint. */
const AWS = 'aws';

/** The tabs, ALWAYS all of them, in this order.
 *
 *  Built from data at first: a tab appeared only once its provider had rows, on
 *  the reasoning that a permanently empty tab teaches a reader that empty might
 *  mean broken. That was wrong here, for two reasons. It made the navigation
 *  unpredictable — the row of buttons changed shape depending on the period, so
 *  there was no fixed place to click for AWS. And it answered the wrong worry:
 *  the fix for "is this empty or broken?" is to SAY which, inside the tab, not
 *  to remove the tab and leave the reader unable to ask at all.
 *
 *  So these three are always shown, and an empty one explains itself. */
const PROVIDER_TABS = ['anthropic', 'openai', AWS];

export default function AdminAISpend() {
  const [data, setData] = useState(null);
  const [days, setDays] = useState(30);
  // null = the "All" tab. Kept as null rather than a sentinel string so it maps
  // straight onto the endpoint's "omit for all providers".
  const [provider, setProvider] = useState(null);
  // The tab strip is held separately from `data`, because `data` is replaced on
  // every tab change and the strip must not flicker or vanish mid-switch.
  const [tabs, setTabs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Figures the providers issued themselves. Held apart from `data` rather than
  // merged into it, because the page's claim to trust rests on a reader being
  // able to tell a measured invoice from our own arithmetic. One state object
  // holding both would make that distinction a matter of remembering.
  const [billed, setBilled] = useState(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    // Both endpoints, every load. The AWS tab needs the billed figures and the
    // "All" total needs them too; fetching only on the AWS tab would make the
    // All total silently exclude AWS, which is the largest bill we have.
    Promise.all([
      getLlmSpend(days, provider === AWS ? null : provider),
      getProviderSpend(days, provider === AWS ? AWS : null).catch(() => null),
    ])
      .then(([spend, invoice]) => {
        setData(spend);
        setBilled(invoice);
        // One entry per fixed tab, whether or not it has data, plus any provider
        // that turned up in the log and isn't on the list — an unexpected vendor
        // is worth seeing, not hiding.
        const fromCalls = spend?.providers ?? [];
        const fromInvoice = invoice?.by_provider ?? [];
        const extras = fromCalls
          .map((p) => p.provider)
          .filter((p) => !PROVIDER_TABS.includes(p));

        setTabs([...PROVIDER_TABS, ...extras].map((name) => {
          const calls = fromCalls.find((p) => p.provider === name);
          const billed = fromInvoice.find((p) => p.provider === name);
          return {
            provider: name,
            calls: calls?.calls ?? null,
            // AWS has no entry in `fromCalls` and never will, so its figure
            // comes from the invoice side only.
            estimated_usd: calls?.estimated_usd ?? billed?.amount_usd ?? null,
            fully_priced: calls ? calls.fully_priced !== false : true,
            hasData: Boolean(calls || billed),
          };
        }));
      })
      .catch(setError)
      .finally(() => setLoading(false));
  }, [days, provider]);

  useEffect(load, [load]);

  if (loading) return <Loading label="Loading AI spend…" />;
  if (error) return <ErrorState error={error} onRetry={load} />;

  const tasks = data?.by_task ?? [];
  const waste = data?.waste ?? [];
  const failures = data?.failures ?? [];
  const wasteTotal = waste.reduce((sum, w) => sum + (w.estimated_usd || 0), 0);
  const biggest = tasks[0];
  // AWS's own figures, pulled out once. `by_provider` is a list even on a
  // single-provider tab, so the row is looked up rather than assumed first.
  const awsTotal = (billed?.by_provider ?? []).find((p) => p.provider === AWS);
  // OpenAI reports its invoice too. Fetched all along and shown only on the AWS
  // tab, which meant the page stored a real figure and displayed an estimate
  // instead — the exact thing it tells the reader it does not do.
  const openaiBilled = (billed?.by_provider ?? []).find((p) => p.provider === 'openai');
  // How much of the requested period we actually hold. The sync's default
  // window is 14 days, so asking for 90 returns the same 14 and a card headed
  // "last 90 days" overstates what it is a total OF. The figure was never
  // wrong; the label was.
  const awsCovered = awsTotal?.days_covered ?? 0;
  const awsShort = Boolean(awsTotal) && awsCovered > 0 && awsCovered < days;
  const awsServices = (billed?.by_service ?? []).filter((s) => s.provider === AWS);

  const CARDS = [
    { label: 'Spend today', value: usdBig(data?.spend_today_usd) },
    { label: `Spend, last ${days} days`, value: usdBig(data?.spend_month_usd) },
    { label: 'Calls today', value: n(data?.calls_today) },
    {
      label: `Calls, last ${days} days`,
      value: n(data?.calls_month),
      note: 'Calls the model answered. Failed ones are counted separately.',
    },
    {
      label: 'Saved by caching',
      value: usdBig(data?.cache_saved_usd),
      note: data?.cached_share_pct != null
        ? `${pct(data.cached_share_pct)} of prompt text came from the cache`
        : null,
    },
    {
      label: 'Paid for nothing',
      value: usdBig(wasteTotal),
      note: 'Retries and replies we could not use',
    },
    // Its own card rather than a line inside the totals: a failed call costs
    // whatever the provider generated before it broke, and folding that into
    // "spend" leaves a total the table underneath cannot be reconciled with.
    {
      label: `Failed calls, last ${days} days`,
      value: n(data?.failed_calls),
      note: data?.failed_calls
        ? `Cost ${usdBig(data?.failed_usd)} and produced nothing usable`
        : 'Every call the model was asked came back',
    },
  ];

  // The provider's OWN figure, shown next to ours rather than instead of it.
  // Both on screen is the point: the gap between them is the only signal we get
  // that our costing has drifted — a model we are not pricing, calls nobody
  // logged. Showing one would lose that; replacing ours with theirs would lose
  // the per-job breakdown an invoice cannot give.
  if (provider === 'openai' && openaiBilled) {
    CARDS.push({
      label: `Billed by OpenAI, last ${days} days`,
      value: usdBig(openaiBilled.amount_usd),
      note: 'Their invoice figure, not ours',
    });
  }

  // On "All", AWS is added as its own card and then as a combined total. It is
  // not folded into "Spend" above, because that figure is our estimate of AI
  // calls and AWS is a measured bill for servers — one number covering both
  // would be neither.
  if (!provider && awsTotal) {
    const combined = (data?.spend_month_usd ?? 0) + (awsTotal.amount_usd ?? 0)
      + (openaiBilled?.amount_usd ?? 0);
    CARDS.push({
      label: awsShort
        ? `AWS bill, ${awsCovered} day${awsCovered === 1 ? '' : 's'} stored`
        : `AWS bill, last ${days} days`,
      value: usdBig(awsTotal.amount_usd),
      note: awsShort
        ? `Only ${awsCovered} of the ${days} days asked for are stored`
        : 'Real charges, per AWS Cost Explorer',
    });
    CARDS.push({
      label: `Everything, last ${days} days`,
      value: usdBig(combined),
      // Named out loud when the windows differ. Adding 90 days of AI spend to
      // 14 days of AWS spend and printing one figure is the kind of total
      // someone takes to a meeting.
      note: awsShort
        ? `Mixes ${days} days of AI spend with only ${awsCovered} days of AWS — not a like-for-like total`
        : 'Our AI estimate plus the real AWS and OpenAI bills — a mix of both kinds',
    });
  }

  return (
    <>
      <h1 className="adm-h1">AI spend</h1>
      {/* Branched per tab. The AWS tab previously carried the AI-call wording —
          "not the provider's invoice" — directly above a panel stating "these
          are the real bill". Two contradictory claims about the same number, on
          one screen, is worse than either alone. */}
      {provider === AWS ? (
        <p className="adm-sub">
          What AWS charges us, by service, over the last {days} days.{' '}
          <strong>These are the real bill, read from AWS Cost Explorer.</strong>{' '}
          The only figures on this page that are not our own arithmetic.
        </p>
      ) : (
        <p className="adm-sub">
          What {provider ? providerName(provider) : 'the model'} costs us, per job,
          over the last {days} days.{' '}
          <strong>These are our own figures, counted from every call Ally makes —
          not the provider&apos;s invoice.</strong>{' '}
          They cover Ally only, so they will not match a console total that also
          includes the playground and anything else on the same account.
        </p>
      )}

      {/* Tabs, not a dropdown: the whole point is seeing one provider at a time
          AND seeing at a glance that the others exist. A provider appears here
          only if it actually served calls in this window — an always-present tab
          that is always empty teaches a reader that empty might mean broken. */}
      <div className="adm-panel" style={{ paddingBottom: 12 }}>
        <div role="tablist" aria-label="Provider"
             style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
          {[{ provider: null, hasData: true }, ...tabs].map((t) => {
            const selected = (t.provider ?? null) === provider;
            return (
              <button
                key={t.provider ?? 'all'}
                role="tab"
                type="button"
                aria-selected={selected}
                className={selected ? 'adm-btn adm-btn--primary' : 'adm-btn'}
                onClick={() => setProvider(t.provider ?? null)}
                title={t.hasData === false
                  ? 'Nothing recorded for this provider in this period'
                  : undefined}
              >
                {t.provider ? providerName(t.provider) : 'All'}
                {t.provider && (
                  <span className="adm-muted" style={{ marginLeft: 6 }}>
                    {/* Three different states, three different marks, because
                        collapsing them is what made this page hard to read:
                        "—" = a model with no published price, "·" = nothing
                        recorded at all, a figure = real. */}
                    {t.fully_priced === false ? '—'
                      : t.hasData === false ? '·'
                        : usdBig(t.estimated_usd)}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <label htmlFor="spend-days" className="adm-muted">Period</label>{' '}
        <select id="spend-days" value={days} className="adm-input"
                onChange={(e) => setDays(Number(e.target.value))}>
          <option value={1}>Today</option>
          <option value={2}>Last 2 days</option>
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
        </select>
      </div>

      {/* The AWS tab is a different page underneath. AWS makes no AI calls, so
          there is no per-job breakdown to show and nothing in llm_call_log to
          show it from — and unlike the other tabs these are the PROVIDER'S OWN
          figures, the only real invoice numbers on this screen. Rendering it
          through the same cards would quietly imply both that AWS has jobs and
          that its dollars are as approximate as ours. */}
      {provider === AWS && (
        <>
          <div className="adm-panel">
            <h2>Where these numbers come from</h2>
            <p className="adm-muted" style={{ margin: '8px 0 0' }}>
              <strong>These are the real bill.</strong> Read from AWS Cost
              Explorer and stored once a day, not calculated by us — the only
              figures on this page that are not our own arithmetic.
              {awsTotal?.last_date && (
                <> Covering {awsTotal.days_covered} day(s) up to{' '}
                  {awsTotal.last_date}.</>
              )}
              {awsTotal?.newest_fetched_at && (
                <> Last fetched {new Date(awsTotal.newest_fetched_at)
                  .toLocaleString('en-IN')}.</>
              )}
            </p>
            {awsTotal?.is_stale && (
              <p className="adm-muted" style={{ margin: '8px 0 0' }}>
                <strong>These figures are more than two days old.</strong> The
                daily job has not run, which means spending did not stop —
                fetching did.
              </p>
            )}
          </div>

          <div className="adm-grid">
            <div className="adm-panel">
              <h2>
                {awsShort
                  ? `AWS bill, ${awsCovered} day${awsCovered === 1 ? '' : 's'} stored`
                  : `AWS bill, last ${days} days`}
              </h2>
              <div className="adm-stat">
                {billed?.unavailable ? '—' : usdBig(billed?.total_usd)}
              </div>
              <p className="adm-muted" style={{ margin: '6px 0 0' }}>
                {awsShort
                  ? `You asked for ${days} days; only ${awsCovered} are stored, so this is their total and not a ${days}-day figure. To backfill: python -m app.jobs.aws_cost_sync --days ${days}`
                  : 'Actual charges, per AWS'}
              </p>
            </div>
            <div className="adm-panel">
              <h2>Services charged</h2>
              <div className="adm-stat">{n(awsServices.length)}</div>
            </div>
          </div>

          {(billed?.daily ?? []).length > 1 && (
            <div className="adm-panel">
              <h2>AWS per day</h2>
              <SpendChart points={billed.daily} label="Billed" valueKey="amount_usd" />
            </div>
          )}

          <div className="adm-panel">
            <h2>Where the money goes</h2>
            {billed?.unavailable ? (
              <EmptyState title="Could not read the stored AWS figures"
                           hint="The table exists but could not be queried." />
            ) : awsServices.length === 0 ? (
              <EmptyState
                title="No AWS figures stored yet"
                hint="Run: python -m app.jobs.aws_cost_sync — nothing has written to provider_spend_daily, which is not the same as AWS costing nothing." />
            ) : (
              <div className="adm-table-wrap">
                <table className="adm-table">
                  <thead>
                    <tr>
                      <th scope="col" className="adm-nosort">Service</th>
                      <th className="adm-nosort adm-num">Cost</th>
                      <th className="adm-nosort adm-num">Share</th>
                    </tr>
                  </thead>
                  <tbody>
                    {awsServices.map((s) => (
                      <tr key={s.service}>
                        <td>{s.service}</td>
                        <td className="adm-num">{usd(s.amount_usd)}</td>
                        <td className="adm-num">
                          {billed?.total_usd
                            ? pct((s.amount_usd / billed.total_usd) * 100)
                            : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      {provider !== AWS && (
      <>
      {/* The shape of the spend over time, which no table shows. Placed above
          the per-job breakdown because "is this going up" is the first question
          and "which job" is the second. */}
      {(data?.daily ?? []).length > 1 && (
        <div className="adm-panel">
          <h2>{provider ? `${providerName(provider)} per day` : 'Spend per day'}</h2>
          <SpendChart points={data.daily} label="Estimated spend" />
        </div>
      )}

      {/* Where the numbers come from, on the page itself.
          Asked for directly: "how will a person seeing them rely on it?" A
          figure with no stated source is just a number on a screen, and the
          honest answer has two halves that must not be blurred — the token
          counts are MEASURED, the dollars are those counts times a list we
          maintain by hand. Naming the table, the code that writes it and the
          date the prices were last checked lets a reader audit the claim
          instead of taking it on faith. */}
      <div className="adm-panel">
        <h2>Where these numbers come from</h2>
        <ul className="adm-muted" style={{ margin: '8px 0 0', paddingLeft: 18 }}>
          <li>
            <strong>Measured:</strong> every call Ally makes is recorded in our
            production database (<code>llm_call_log</code>) the moment it
            returns — model, tokens, cache, timing. Calls, tokens and times on
            this page are counted from those rows. Nothing is typed in by hand
            or copied from a provider&apos;s website.
          </li>
          <li>
            <strong>Calculated:</strong> dollars are those token counts
            multiplied by each model&apos;s published price. Prices last checked
            against the providers&apos; own pricing pages on{' '}
            <strong>{data?.prices_checked_on ?? '—'}</strong>. If a provider
            changes a rate after that date, these figures drift and nothing here
            would show it.
          </li>
          <li>
            <strong>Ally only.</strong> A provider console also counts its
            playground and anything else on the same account, so its total will
            be higher. That is not a disagreement.
          </li>
          {/* Was hardcoded to Anthropic on every tab, asserting the invoice is
              unavailable — which is false for OpenAI and AWS, both of which
              answer their cost APIs. A page that misstates what it knows about
              itself cannot be trusted on anything else. */}
          {provider === 'openai' ? (
            <li>
              <strong>OpenAI&apos;s own billed figure</strong> is shown above,
              read from their cost API. Credits remaining is not available from
              any provider.
            </li>
          ) : provider === 'anthropic' ? (
            <li>
              <strong>Not here:</strong> Anthropic&apos;s invoice and credits
              remaining. Anthropic withholds its cost API from an individual
              organization, so this tab is our arithmetic and nothing else.
            </li>
          ) : (
            <li>
              <strong>Invoices:</strong> OpenAI and AWS both report theirs, and
              those figures are shown beside ours. Anthropic does not, so its tab
              is our arithmetic only. No provider reports credits remaining.
            </li>
          )}
        </ul>
      </div>

      {/* An empty tab SAYS which kind of empty it is. Hiding the tab was the
          first attempt and it only moved the problem: the reader lost the
          button and still could not tell whether the provider cost nothing or
          nobody had fetched it. */}
      {provider && provider !== AWS
        && tabs.find((t) => t.provider === provider)?.hasData === false && (
        <div className="adm-panel">
          <h2>Nothing recorded for {providerName(provider)}</h2>
          <p className="adm-muted" style={{ margin: '8px 0 0' }}>
            No calls to {providerName(provider)} in the last {days} days. That is
            what our call log says, not a failure to read it — if this provider
            should be serving traffic, the routing table is where to look.
          </p>
        </div>
      )}

      {tabs.some((t) => t.fully_priced === false) && (
        <div className="adm-panel">
          <p className="adm-muted" style={{ margin: 0 }}>
            A tab showing “—” instead of a total has at least one model with no
            published price on file. Its calls and tokens are real; only the
            money is unknown.
          </p>
        </div>
      )}

      <div className="adm-grid">
        {CARDS.map(c => (
          <div className="adm-panel" key={c.label}>
            <h2>{c.label}</h2>
            <div className="adm-stat">{c.value}</div>
            {c.note && <p className="adm-muted" style={{ margin: '6px 0 0' }}>{c.note}</p>}
          </div>
        ))}
      </div>

      {/* Anything the backend could not price, said out loud rather than
          quietly counted as free. */}
      {(data?.notes ?? []).map((note) => (
        <div className="adm-panel" key={note}>
          <p className="adm-muted" style={{ margin: 0 }}>{note}</p>
        </div>
      ))}

      {/* NULL IS NOT ZERO. Calls made before the counting shipped have no
          attempt count, and a page that silently treats them as clean reports
          a healthy system it never actually measured. */}
      {data?.unmeasured_calls > 0 && (
        <div className="adm-panel">
          <p className="adm-muted" style={{ margin: 0 }}>
            {n(data.unmeasured_calls)} of these calls were made before we started
            counting retries, so they carry no attempt count. That is &ldquo;not
            measured&rdquo;, not &ldquo;nothing went wrong&rdquo;.
          </p>
        </div>
      )}

      <div className="adm-panel">
        <h2>Where the money goes</h2>
        {biggest && (
          <p className="adm-muted" style={{ marginTop: 0 }}>
            Biggest single job: <strong>{jobName(biggest.task)}</strong> at{' '}
            {usd(biggest.estimated_usd)} across {n(biggest.calls)} calls.
          </p>
        )}
        {tasks.length === 0 ? (
          <EmptyState title="No calls recorded in this period" />
        ) : (
          <div className="adm-table-wrap">
            <table className="adm-table">
              <thead>
                <tr>
                  {/* Only on "All": inside a provider tab every row is that
                      provider, and a column repeating it down the page is noise
                      that pushes the numbers off the right edge. */}
                  {!provider && <th scope="col" className="adm-nosort">Provider</th>}
                  <th scope="col" className="adm-nosort">Job</th>
                  <th scope="col" className="adm-nosort">Model</th>
                  <th className="adm-nosort adm-num">Calls</th>
                  {/* "Written out" used to sit here meaning the model's reply,
                      next to "From cache" meaning cache reads — two columns
                      whose names both sounded like cache writes while neither
                      was one. Named for what they are instead. */}
                  <th className="adm-nosort adm-num">Prompt</th>
                  <th className="adm-nosort adm-num">Read from cache</th>
                  <th className="adm-nosort adm-num">Put into cache</th>
                  <th className="adm-nosort adm-num">Reply</th>
                  <th className="adm-nosort adm-num">Est. cost</th>
                  <th className="adm-nosort adm-num">Cache saved</th>
                  <th className="adm-nosort adm-num">Avg time</th>
                </tr>
              </thead>
              <tbody>
                {tasks.map(t => (
                  // Keyed on provider too: the same job and model can be served
                  // by two providers, and without it React reuses one row for
                  // both and silently drops the second.
                  <tr key={`${t.provider}:${t.task}:${t.model_id}`}>
                    {!provider && <td>{providerName(t.provider)}</td>}
                    <td>{jobName(t.task)}</td>
                    <td>{t.model_id}</td>
                    <td className="adm-num">{n(t.calls)}</td>
                    <td className="adm-num">{n(t.input_tokens)}</td>
                    <td className="adm-num">{n(t.cache_read_tokens)}</td>
                    <td className="adm-num">{n(t.cache_write_tokens)}</td>
                    <td className="adm-num">{n(t.output_tokens)}</td>
                    {/* "—", never "$0.00", when the model has no published rate
                        on file. The calls and tokens beside it are real; the
                        money is genuinely unknown, and a zero here would read
                        as a job that costs nothing. */}
                    <td className="adm-num" title={t.priced === false
                      ? 'No published price on file for this model'
                      : undefined}>
                      {t.priced === false ? '—' : usd(t.estimated_usd)}
                    </td>
                    <td className="adm-num">
                      {t.priced === false ? '—' : usd(t.cache_saved_usd)}
                    </td>
                    <td className="adm-num">{ms(t.avg_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="adm-panel">
        <h2>Why calls failed</h2>
        {failures.length === 0 ? (
          <p className="adm-muted" style={{ margin: 0 }}>
            No call failed in this period.
          </p>
        ) : (
          <>
            <p className="adm-muted" style={{ marginTop: 0 }}>
              Every failed call already recorded what the provider said; this is
              that, grouped. One row is one fault, however many times it
              happened. <strong>Attempts</strong> is higher than{' '}
              <strong>calls</strong> where we retried — a busy provider is tried
              four times before we give up, while a rejected key or a wrong
              model name is not retried at all. <strong>When</strong> is the
              one to read first: a single day is an incident that is probably
              over, and a range covering the whole period is a job that is
              still broken now.
            </p>
            <div className="adm-table-wrap">
              <table className="adm-table">
                <thead>
                  <tr>
                    <th scope="col" className="adm-nosort">Job</th>
                    <th scope="col" className="adm-nosort">Model</th>
                    <th scope="col" className="adm-nosort">What went wrong</th>
                    <th scope="col" className="adm-nosort">When</th>
                    <th className="adm-nosort adm-num">Calls</th>
                    <th className="adm-nosort adm-num">Attempts</th>
                    <th className="adm-nosort adm-num">Est. cost</th>
                  </tr>
                </thead>
                <tbody>
                  {failures.map((f) => {
                    const cause = readFailure(f.error);
                    return (
                      <tr key={`${f.task}:${f.model_id}:${f.error}`}>
                        <td>{jobName(f.task)}</td>
                        <td>{f.model_id}</td>
                        <td>
                          <div>{cause.label}</div>
                          <div className="adm-muted" style={{ fontSize: '0.85em' }}>
                            {BLAME_NOTE[cause.blame]}
                          </div>
                          {/* The raw message, kept available but not shouted.
                              The reading above it is a pattern match and can
                              be wrong; this is what the provider actually
                              said, and it is what anyone debugging needs. */}
                          {f.error ? (
                            <details style={{ marginTop: 4 }}>
                              <summary className="adm-muted" style={{ fontSize: '0.85em', cursor: 'pointer' }}>
                                Exact message
                              </summary>
                              <code style={{ fontSize: '0.8em', wordBreak: 'break-word' }}>
                                {f.error}
                              </code>
                            </details>
                          ) : null}
                        </td>
                        <td>{whenRange(f.first_seen, f.last_seen)}</td>
                        <td className="adm-num">{n(f.calls)}</td>
                        <td className="adm-num">{n(f.paid_attempts)}</td>
                        <td className="adm-num">{usd(f.estimated_usd)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      <div className="adm-panel">
        <h2>Money that bought nothing</h2>
        {waste.length === 0 ? (
          <p className="adm-muted" style={{ margin: 0 }}>
            Nothing recorded. Either no call has been retried or come back
            unusable in this period, or none has run since we started counting.
          </p>
        ) : (
          <>
            <p className="adm-muted" style={{ marginTop: 0 }}>
              These calls were billed and gave us nothing we could use — the code
              fell back to its safe path and the founder got the answer we would
              have given for free.
            </p>
            <div className="adm-table-wrap">
              <table className="adm-table">
                <thead>
                  <tr>
                    <th scope="col" className="adm-nosort">Job</th>
                    <th scope="col" className="adm-nosort">What happened</th>
                    <th className="adm-nosort adm-num">Count</th>
                    <th className="adm-nosort adm-num">Est. cost</th>
                  </tr>
                </thead>
                <tbody>
                  {waste.map(w => (
                    <tr key={`${w.task}:${w.kind}`}>
                      <td>{jobName(w.task)}</td>
                      <td>{WASTE_KINDS[w.kind] || w.kind}</td>
                      <td className="adm-num">{n(w.calls)}</td>
                      <td className="adm-num">{usd(w.estimated_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
      </>
      )}
    </>
  );
}
