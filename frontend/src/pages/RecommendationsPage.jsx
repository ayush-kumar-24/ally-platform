import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { compareActions, getActionPlan, getLatestReport } from '../services/reports';
import { explainLimit } from '../services/plans';
import { DnaError, DnaLoading } from '../components/DnaState';
import { IconChat, IconLock } from '../utils/icons';

/**
 * Recommendations — HOW to reach each of the founder's next steps.
 *
 * This page and Next steps used to be the same page twice. Both called
 * /reports/:id/recommendations, both flattened `priority_actions` into a list
 * of action lines, and both rendered that list — so a founder clicked between
 * two sidebar entries and met identical text under two different headings,
 * one of them promising a synthesis it had not performed.
 *
 * The split now:
 *   Next steps      — WHAT to do. The report's 3+3 action lines, numbered.
 *   Recommendations — HOW to get there. The same lines, each carrying the
 *                     method behind it: the frameworks curated onto the
 *                     intervention the recommendation engine matched, with the
 *                     area of the business it belongs to.
 *
 * Those frameworks have been seeded on every intervention since the knowledge
 * base was built — a name and a founder-readable brief apiece — and reached no
 * founder through any endpoint until /reports/:id/action-plan. The engine
 * picked the intervention and then dropped everything on it but the step list.
 *
 * The library does not cover every business, so a step can still arrive with
 * no method: the backend then asks a model and caches the answer, and those
 * come back marked `source: "ally"`. THEY ARE LABELLED, not blended in. A
 * reviewed method and a generated suggestion are worth different amounts to a
 * founder deciding how to spend their week, and the page that would hide the
 * difference is the page that makes the suggestion untrustworthy.
 *
 * A generated method arrives on the SECOND view, not the first: the backend
 * fills that cache after the response rather than holding the page behind an
 * LLM call. Nothing here polls for it — a page that reloaded itself to catch a
 * cache fill would be a worse trade than one line of advice arriving late.
 *
 * Still nothing invented. The reference mockup's per-item tags ("Diagnosis ·
 * 92%", "Retention · 64") remain absent because no endpoint produces per-action
 * scores, and a step with neither a curated nor a generated method says so
 * rather than being padded — see the no-method line below.
 */
export default function RecommendationsPage() {
  const navigate = useNavigate();
  const [state, setState] = useState({ status: 'loading' });

  const load = useCallback(() => {
    setState({ status: 'loading' });
    getLatestReport()
      .then(async (latest) => {
        if (!latest) return setState({ status: 'no-report' });
        try {
          const plan = await getActionPlan(latest.report_id);
          // Same order as Next steps, from the same comparator, so step 2 here
          // is step 2 there. Explaining a move the other page numbers
          // differently is the bug this split exists to end.
          const steps = [...(plan?.steps ?? [])].sort(compareActions);
          setState({ status: 'ready', steps });
        } catch (err) {
          // A plan gate is a real answer, not a failure: the old page caught
          // every error into an empty list, so a founder whose plan does not
          // include recommendations was told their report produced none.
          const limit = explainLimit(err);
          if (limit) return setState({ status: 'locked', limit });
          throw err;
        }
      })
      .catch((error) => setState({ status: 'error', error }));
  }, []);

  useEffect(load, [load]);

  const discuss = (step) => {
    navigate('/app/ally-chat', {
      state: { prefill: `Let's talk through how to do this: "${step}"` },
    });
  };

  return (
    <div className="rcm-page">
      <section className="rcm-hero">
        <div className="rcm-kicker">Ally Recommendations</div>
        <h1>How to get there.</h1>
        <p>
          Your next steps are on the Next steps page. This is what Ally recommends you
          actually do to reach each one — the method behind the move, not another list
          of moves.
        </p>
      </section>

      {state.status === 'loading' && <DnaLoading label="Pulling your recommendations…" />}
      {state.status === 'error' && <DnaError onRetry={load} />}

      {state.status === 'locked' && (
        <section className="rcm-locked">
          <div className="rcm-locked-ic"><IconLock /></div>
          <h2>{state.limit.title}</h2>
          <p>{state.limit.message}</p>
          <button type="button" className="btn btn-em" onClick={() => navigate('/app/billing')}>
            See plans
          </button>
        </section>
      )}

      {state.status === 'no-report' && (
        <section className="rcm-locked">
          <div className="rcm-locked-ic"><IconLock /></div>
          <h2>Complete your diagnosis to open this section</h2>
          <p>
            Recommendations are built on your diagnosis — there are no steps to work
            towards until you have run one.
          </p>
          <button type="button" className="btn btn-em" onClick={() => navigate('/app/founder-dna-journey')}>
            Start Founder Diagnosis
          </button>
        </section>
      )}

      {state.status === 'ready' && (
        state.steps.length === 0 ? (
          <div className="rcm-empty">
            <p>Your latest report didn't produce any next steps to work towards yet.</p>
          </div>
        ) : (
          <ol className="rcm-list">
            {state.steps.map((s, i) => (
              <li key={`${s.step}-${i}`} className="rcm-item">
                <span className="rcm-num">{String(i + 1).padStart(2, '0')}</span>
                <div className="rcm-body">
                  <p className="rcm-step">{s.step}</p>
                  <div className="rcm-tags">
                    {/* Confirm vs solve is the one distinction the engine
                        actually draws, and it changes what the step is for:
                        a confirm is something to verify before acting, a solve
                        is the change itself. */}
                    <span className={`rcm-kind ${s.type === 'solve' ? 'is-solve' : 'is-confirm'}`}>
                      {s.type === 'solve' ? 'Change this' : 'Confirm this first'}
                    </span>
                    {s.focus && <span className="rcm-focus">{s.focus}</span>}
                  </div>

                  {s.frameworks?.length > 0 ? (
                    <div className="rcm-methods">
                      <h3 className="rcm-methods-head">
                        Ally recommends
                        {/* One label for the group, not a badge per row: every
                            method on a step comes from the same source, since
                            the generated ones are only ever asked for where
                            the library had nothing. */}
                        {s.frameworks[0]?.source === 'ally' && (
                          <span className="rcm-src">Suggested by Ally · not from the method library</span>
                        )}
                      </h3>
                      <ul>
                        {s.frameworks.map((f) => (
                          <li key={f.name} className={`rcm-method${f.source === 'ally' ? ' is-ally' : ''}`}>
                            <span className="rcm-method-name">{f.name}</span>
                            {f.brief && <span className="rcm-method-brief">{f.brief}</span>}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : (
                    <p className="rcm-none">
                      Ally has no curated method attached to this one — work it through
                      in a conversation instead.
                    </p>
                  )}

                  <button type="button" className="btn btn-em rcm-discuss" onClick={() => discuss(s.step)}>
                    <IconChat /> Discuss how to do this
                  </button>
                </div>
              </li>
            ))}
          </ol>
        )
      )}
    </div>
  );
}
