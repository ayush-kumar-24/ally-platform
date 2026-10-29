/**
 * Usage — what founders consumed, and whether we charged them for it.
 *
 * NOT the AI spend page. That one answers "what does it cost us to run Ally",
 * per job and per provider. This one answers "what did founders use, and is the
 * billing right" — per founder, in tokens and credits. Keeping the two
 * questions apart is why there are two pages.
 *
 * IT READS THE PER-CALL LOG. It used to read `daily_token_usage`, which is
 * written from two lines in the chat endpoint and nowhere else, so the
 * diagnosis, the reports, the reasoning engines and the daily quote were all
 * missing from "tokens this month" with nothing on screen to say so.
 *
 * ONE PRICING IMPLEMENTATION. Cost here is summed from the per-call estimate
 * telemetry already stored. The page used to price tokens itself at a blended
 * rate, which disagreed with the AI spend page — and two admin screens
 * disagreeing about money is how people come to trust neither.
 */

import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getUsage, reconcileUsage } from '../../services/admin';
import { can } from '../../services/plans';
import { useOutletContext } from 'react-router-dom';
import { ConfirmDialog, EmptyState, ErrorState, Flash, Loading, useFlash } from './AdminUI';
import SpendChart from './SpendChart';

const n = (v) => (typeof v === 'number' ? v.toLocaleString('en-IN') : v ?? '—');
/** Seconds of audio, read as a person would say it. Voice is billed per minute,
 *  so minutes are the unit that matters — but a 9-second clip is not "0 min". */
const mins = (v) => {
  if (typeof v !== 'number' || v <= 0) return '—';
  if (v < 60) return `${Math.round(v)} sec`;
  return `${(v / 60).toFixed(1)} min`;
};
/** Two decimals for a headline, four below a cent — the same rule as the AI
 *  spend page, so a figure does not change shape between the two screens. */
const usd = (v) => {
  if (typeof v !== 'number') return '—';
  return Math.abs(v) < 0.01 && v !== 0 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
};

export default function AdminUsage() {
  const { me } = useOutletContext();
  const [data, setData] = useState(null);
  const [days, setDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [flash, setFlash] = useFlash();
  const [dialog, setDialog] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    getUsage(days)
      .then(setData)
      .catch(setError)
      .finally(() => setLoading(false));
  }, [days]);

  useEffect(load, [load]);

  const runReconcile = async () => {
    setBusy(true);
    try {
      const res = await reconcileUsage();
      setFlash({ message: `Reconciled ${res.result.resolved}; ${res.result.failed} still pending.` });
      setDialog(false);
      load();
    } catch (err) {
      setFlash({ error: true, message: err.detail || 'Reconciliation failed.' });
      setDialog(false);
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <Loading label="Loading usage…" />;
  if (error) return <ErrorState error={error} onRetry={load} />;

  const s = data?.summary ?? {};
  const daily = data?.daily ?? [];
  const top = data?.top_consumers ?? [];
  const mayReconcile = can({ features: me?.capabilities }, 'transfer_credits');

  const CARDS = [
    { label: 'Tokens today', value: n(s.tokens_today) },
    { label: `Tokens, last ${days} days`, value: n(s.tokens_period) },
    { label: 'Calls today', value: n(s.calls_today) },
    { label: `Calls, last ${days} days`, value: n(s.calls_period) },
    {
      label: 'Avg tokens / call',
      value: n(s.avg_tokens_per_call),
      note: 'Both figures from the same calls',
    },
    {
      label: `Cost to serve, last ${days} days`,
      value: usd(s.cost_usd),
      // Named "cost to serve" rather than "estimated cost": it is what these
      // founders' calls cost US, which is the Usage question. What each
      // provider costs in total is the AI spend page.
      note: s.calls_without_cost
        ? `${n(s.calls_without_cost)} call(s) have no published price on file, so this is incomplete`
        : 'Summed from the per-call record',
    },
  ];

  // Voice typing, in its own unit. A transcription has no tokens at all — it is
  // billed per minute of audio — so folding it into the figures above would
  // drag "avg tokens / call" toward zero in proportion to how much founders
  // talk rather than type. Shown only when there is any: an empty card would
  // imply the feature is unused when it may simply be unrecorded on old rows.
  if (s.voice_calls) {
    CARDS.push({
      label: `Voice typing, last ${days} days`,
      value: mins(s.voice_seconds),
      note: `${n(s.voice_calls)} clip(s) transcribed — billed per minute, not by tokens`,
    });
  }

  // System work with no founder attached -- the daily quote and anything else
  // Ally runs on its own. Shown on its own card because the alternatives are
  // dropping it (understating what Ally used) or spreading it across founders
  // (charging people for work they did not do).
  if (s.unattributed_calls) {
    CARDS.push({
      label: 'Not attributed to a founder',
      value: n(s.unattributed_tokens),
      note: `${n(s.unattributed_calls)} system call(s) — not in the per-founder table below`,
    });
  }

  return (
    <>
      <h1 className="adm-h1">Usage</h1>
      <p className="adm-sub">
        What founders consumed over the last {days} days, and whether it was
        charged.{' '}
        <strong>Counted from every AI call Ally makes</strong> — the diagnosis,
        the reports and the chat, not chat alone. For what each provider costs
        us in total, see <Link to="/admin/ai-spend">AI spend</Link>.
      </p>
      <Flash flash={flash} />

      <div className="adm-panel" style={{ paddingBottom: 12 }}>
        <label htmlFor="usage-days" className="adm-muted">Period</label>{' '}
        <select id="usage-days" value={days} className="adm-input"
                onChange={(e) => setDays(Number(e.target.value))}>
          <option value={1}>Today</option>
          <option value={2}>Last 2 days</option>
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
        </select>
      </div>

      <div className="adm-grid">
        {CARDS.map(c => (
          <div className="adm-panel" key={c.label}>
            <h2>{c.label}</h2>
            <div className="adm-stat">{c.value}</div>
            {c.note && <p className="adm-muted" style={{ margin: '6px 0 0' }}>{c.note}</p>}
          </div>
        ))}
      </div>

      {/* Unbilled backlog — the thing that used to vanish silently */}
      <div className="adm-panel">
        <h2>Unbilled usage</h2>
        {s.unbilled_tokens ? (
          <>
            <p className="adm-muted" style={{ marginTop: 0 }}>
              <strong style={{ color: 'var(--adm-danger)' }}>
                {n(s.unbilled_tokens)} tokens ({n(s.unbilled_credits)} credits)
              </strong>{' '}
              were delivered but not charged, because metering failed after the reply
              had already been produced. Replaying charges them against the ledger.
            </p>
            {mayReconcile && (
              <button className="adm-btn adm-btn--primary" type="button"
                      disabled={busy} onClick={() => setDialog(true)}>
                Reconcile now
              </button>
            )}
          </>
        ) : (
          <p className="adm-muted" style={{ margin: 0 }}>
            Nothing unbilled. Every delivered response has been charged.
          </p>
        )}
      </div>

      {/* The same chart component as the AI spend page, so a reader does not
          have to learn two charts. Tokens rather than dollars: this page's
          question is consumption. */}
      <div className="adm-panel">
        <h2>Tokens per day</h2>
        {daily.length === 0 ? (
          <EmptyState title="No usage recorded yet"
                      hint="Appears here once founders start using Ally." />
        ) : (
          <SpendChart points={daily} label="Tokens" valueKey="tokens" format="count" />
        )}
      </div>

      {/* Top consumers */}
      <div className="adm-panel">
        <h2>Heaviest founders, last {days} days</h2>
        {top.length === 0 ? (
          <EmptyState title="No consumption yet" />
        ) : (
          <div className="adm-table-wrap">
            <table className="adm-table">
              <thead>
                <tr>
                  <th scope="col" className="adm-nosort">Founder</th>
                  <th scope="col" className="adm-nosort">Email</th>
                  <th scope="col" className="adm-nosort">Plan</th>
                  <th className="adm-nosort adm-num">Calls</th>
                  <th className="adm-nosort adm-num">Tokens</th>
                  <th className="adm-nosort adm-num">Voice</th>
                  <th className="adm-nosort adm-num">Cost to serve</th>
                </tr>
              </thead>
              <tbody>
                {top.map(u => (
                  <tr key={u.founder_id}>
                    <td><Link to={`/admin/users/${u.founder_id}`}>{u.full_name || `#${u.founder_id}`}</Link></td>
                    <td>{u.email}</td>
                    <td>{u.plan_type || '—'}</td>
                    <td className="adm-num">{n(u.calls)}</td>
                    <td className="adm-num">{n(u.tokens)}</td>
                    <td className="adm-num"
                        title={u.voice_calls ? `${n(u.voice_calls)} clip(s)` : undefined}>
                      {mins(u.voice_seconds)}
                    </td>
                    {/* "—" when any of this founder's calls used a model with
                        no published price: the figure would be part of their
                        cost presented as all of it. */}
                    <td className="adm-num"
                        title={u.cost_complete === false
                          ? 'Some of this founder\u2019s calls have no published price on file'
                          : undefined}>
                      {u.cost_complete === false ? '—' : usd(u.cost_usd)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {/* Said once, here, rather than repeated as a dash down the column:
            the reason is one global fact about a missing rate, not something
            about any of these founders. */}
        {top.some(u => u.voice_calls > 0) && (
          <p className="adm-muted" style={{ margin: '10px 0 0' }}>
            Voice is billed per minute of audio, and no published per-minute
            rate is on file yet — those minutes are counted but not priced, so
            a founder who used voice shows no cost figure.
          </p>
        )}
      </div>

      <ConfirmDialog
        open={dialog}
        title="Reconcile unbilled usage?"
        body={<>This charges {n(s.unbilled_credits)} credits across the affected
          founders. Each charge is a real ledger entry and cannot be undone.</>}
        confirmLabel="Reconcile"
        busy={busy}
        onConfirm={runReconcile}
        onCancel={() => setDialog(false)}
      />
    </>
  );
}
