import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { getBusinessPillars } from '../services/reference';
import { getLatestReport, getReportStatus } from '../services/reports';
import { track } from '../utils/track';

/* "(6/10)" was a fixed string shown to every founder regardless of how much had
   actually been scanned, as was the "Root cause hypothesis formed" step. The
   backend does not report per-step progress during this wait, so the labels no
   longer quote counts they cannot know. */
const TIMELINE = [
  { label: 'Founder DNA mapped', done: true },
  { label: 'Business dimensions scanned', done: true },
  { label: 'Forming a root-cause hypothesis', now: true },
  { label: 'Cross-referencing evidence', done: false },
  { label: 'Generating clarity report', done: false },
];


export default function Thinking() {
  // Pillar names come from reference data so this screen names the same
  // dimensions the diagnosis actually scans.
  const [dimensions, setDimensions] = useState([]);
  const [waited, setWaited] = useState(0);

  /* THE DIMENSION SCAN WAS EMPTY FOR EVERY FOUNDER, ALWAYS.
     GET /reference/business-pillars has `response_model=list[BusinessPillarOption]`,
     so it answers with a bare JSON ARRAY. This read `res.pillars ?? res.items`,
     neither of which exists on an array, so it fell through to [] on every
     single load -- a titled box with nothing in it, under a subtitle promising
     the dimensions it was supposed to list.
     And the field is `pillar_name`: even once the array was read, `p.name` was
     undefined and every row rendered a blank label. Both are handled here, and
     an array is now the FIRST case rather than an afterthought. */
  useEffect(() => {
    let cancelled = false;
    getBusinessPillars()
      .then(res => {
        if (cancelled) return;
        const rows = Array.isArray(res) ? res : (res?.pillars ?? res?.items ?? []);
        setDimensions(rows.map(p => (
          typeof p === 'string'
            ? { name: p, status: null }
            : { name: p.pillar_name ?? p.name ?? p.label ?? '', status: p.status ?? null }
        )).filter(d => d.name));
      })
      .catch(() => { if (!cancelled) setDimensions([]); });
    return () => { cancelled = true; };
  }, []);

  const navigate = useNavigate();
  // This screen is the wait between the last answer and the report existing, so
  // it polls for the real thing rather than running a fixed-length animation and
  // hoping the report arrived. Gives up after ~2 minutes rather than spinning
  // forever with nothing to show.
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      if (stop) return;
      try {
        /* Status, not the report itself: a founder who has not paid yet can
           still finish the diagnosis, and /intelligence/reports/latest answers
           them 403 -- which this loop used to swallow and keep "waiting" on
           forever. The report page decides whether to show the report or the
           unlock screen. The fallback covers a backend that predates
           /reports/status (the two deploy separately). */
        const ready = await getReportStatus()
          .then(s => Boolean(s?.ready))
          .catch(() => getLatestReport().then(Boolean));
        if (ready && !stop) { track('report_ready'); navigate('/app/report'); return; }
      } catch { /* keep waiting */ }
      if (!stop) {
        setWaited(w => w + 1);
        setTimeout(tick, 4000);
      }
    };
    const t = setTimeout(tick, 3000);
    return () => { stop = true; clearTimeout(t); };
  }, [navigate]);

  const stalled = waited > 30;

  return (
    <div className="think">
      <div className="pad" style={{ maxWidth: 1000 }}>
        <div className="think-head stagger d1">
          <div className="eye">
            <span className="live" />
            Ally is reasoning live
          </div>
          <h2>Building your clarity picture</h2>
          {/* The count comes from the list actually being weighed, not from a
              number typed into the copy. It said 10; the engine reads 6
              readiness pillars, and the box below them was blank -- so the one
              hard figure on the page was the one nothing backed up. */}
          <p>
            {dimensions.length
              ? `I'm cross-referencing your founder DNA against ${dimensions.length} business dimensions to find the single root constraint.`
              : "I'm cross-referencing your founder DNA against your business dimensions to find the single root constraint."}
          </p>
        </div>

        <div className="think-grid stagger d2">
          {/* Left: hypothesis stream */}
          <div>
            <div className="panel">
              {/* "Hypothesis Stream" over one static sentence. The backend
                  reports no per-step progress during this wait, so there is
                  nothing to stream -- the sentence is honest and the heading
                  was not. Renamed rather than padded with invented steps. */}
              <h3>
                <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="#34d399" strokeWidth="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
                Status
              </h3>
              <div className="hypo">
                <p className="kp-sub" style={{ margin: 0 }}>
                  {stalled
                    ? "This is taking longer than usual. Your answers are saved — you can close this and check your report later."
                    : "Ally is working through your answers. This usually takes under a minute."}
                </p>
              </div>
            </div>

            <div className="panel" style={{ marginTop: 12 }}>
              <h3>Reasoning Timeline</h3>
              <div className="tl">
                {TIMELINE.map((t, i) => (
                  <div key={i} className={`tl-i${t.done ? ' done' : t.now ? ' now' : ''}`}>
                    <div className="tl-rail">
                      <div className="tl-dot" />
                      {i < TIMELINE.length - 1 && <div className="tl-line" />}
                    </div>
                    <div className="tl-t">{t.label}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Right: the dimensions being weighed */}
          <div>
            <div className="panel">
              <h3>Dimension Scan</h3>
              {/* A HEADING OVER NOTHING READS AS BROKEN, not as loading. The
                  list can legitimately be empty -- the reference call can fail
                  while the diagnosis itself is fine -- so the panel says which
                  it is instead of leaving the box blank. */}
              {!dimensions.length && (
                <p className="kp-sub" style={{ margin: 0 }}>
                  Loading the dimensions being weighed. Your diagnosis is not
                  waiting on this.
                </p>
              )}
              <div className="scan">
                {dimensions.map((s, i) => (
                  <div key={i} className={`scan-c${s.status === 'busy' ? ' busy' : ' ok'}`}>
                    <div className="s-top">
                      <span className="s-n">{s.name}</span>
                      {/* Only claim a state the server actually reported. This
                          used to print "done" next to every dimension whether or
                          not anything had been scanned. */}
                      {s.status && (
                        <span className={`s-st ${s.status}`}>{s.status === 'busy' ? 'scanning' : 'done'}</span>
                      )}
                    </div>
                    {/* A shimmer, not a fill. Every one of these animated to
                        100% on a 400ms timer regardless of what the server was
                        doing, which made six fake progress bars out of a list
                        the page could simply show. */}
                    <div className="s-bar"><i className="s-wave" /></div>
                  </div>
                ))}
              </div>
            </div>

            {/* NO LIVE REPORT BUTTON WHILE THERE IS NO REPORT.
                "View Report" was clickable from the moment this page opened.
                Pressed early it landed on Report's `no-report` state, which
                reads "Your report isn't ready yet" above a button labelled
                "Start Founder Diagnosis" pointing at /app/founder-dna-journey
                -- telling a founder who had just answered twenty diagnosis
                questions to start the diagnosis, with a button that sends them
                back to the beginning of it.
                There is nothing for a button to do here: the poll above
                navigates to the report the moment one exists. So while we wait
                there is no button, and if the wait goes long enough to look
                broken there is one honest way out -- the dashboard, where
                nothing is lost -- rather than a loop back into finished work. */}
            {stalled && (
              <div className="think-cta">
                <button className="btn btn-dark-ghost" onClick={() => navigate('/app')}>
                  Back to dashboard
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
