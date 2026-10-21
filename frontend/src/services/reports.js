/**
 * services/reports.js — diagnosis reports and the DNA sections derived from them.
 *
 * Founder DNA and Business DNA are *outputs of a diagnosis*, not profile fields.
 * A founder who has not run one has no DNA — and the UI must say so rather than
 * showing a plausible-looking archetype, which is what it did before this was
 * wired. A fabricated profile that reads as real is worse than an empty state:
 * the founder acts on it.
 */

import { del, get, post } from './api';

/**
 * The report as a rendered HTML document — the same one the PDF is built from.
 *
 * The page mounts this rather than re-implementing the layout in JSX, because a
 * second implementation is exactly how the PDF drifted from the screen before.
 * One builder on the server, one flag between the two outputs.
 */
export function getReportDocument(reportId) {
  return get(`/reports/${reportId}/document`, { responseType: 'text' });
}

/**
 * Download the PDF of this report.
 *
 * Rejects rather than resolving on failure: the export endpoint answers 503 when
 * the renderer is momentarily down, and that is a real "try again shortly", not
 * a file. Handing the founder a broken download would be worse than saying so.
 */
export async function downloadReportPdf(reportId) {
  let blob;
  try {
    blob = await post(`/reports/${reportId}/export`, null, { responseType: 'blob' });
  } catch (err) {
    // responseType 'blob' applies to error responses too, so the API's own
    // founder-facing sentence arrives as an unread Blob and normalizeError
    // falls back to axios's "Request failed with status code 503". Read it back
    // out: the endpoint writes a better message than any generic one we'd
    // substitute here, and it is the one the founder should see.
    if (err?.data instanceof Blob) {
      try {
        const parsed = JSON.parse(await err.data.text());
        if (typeof parsed?.message === 'string') err.message = parsed.message;
      } catch { /* not JSON — keep the normalized message */ }
    }
    throw err;
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `clarity-report-${reportId}.pdf`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  // Next tick — revoking synchronously can cancel the download before the
  // browser has finished reading the blob.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/** All reports for the signed-in founder, newest first. */
export function listReports() {
  return get('/intelligence/reports');
}

/** The active report, or null when no diagnosis has been completed. */
export async function getLatestReport() {
  try {
    return await get('/intelligence/reports/latest');
  } catch (err) {
    // 404 here is a legitimate answer ("no report yet"), not a failure.
    if (err.status === 404) return null;
    throw err;
  }
}

/**
 * Whether the founder's report exists and whether their plan opens it.
 *
 * The one report call a founder without the Reports feature may make: Free
 * runs the diagnosis but pays to read what it wrote, so the "building your
 * report" screen and the paywall need an answer that is not a 403. Carries
 * readiness and counts only -- never the report's content.
 *
 * @returns {Promise<{ready:boolean, unlocked:boolean, report_id:number|null,
 *   generated_at:string|null, root_cause_count:number, action_count:number}>}
 */
export function getReportStatus() {
  return get('/reports/status');
}

export function getReport(reportId) {
  return get(`/reports/${reportId}`);
}

/** A named section of a report. Returns null when the section isn't present. */
async function section(reportId, name) {
  try {
    const slice = await get(`/reports/${reportId}/${name}`);
    return slice?.section ?? null;
  } catch (err) {
    if (err.status === 404) return null;
    throw err;
  }
}

export const getFounderDna = (reportId) => section(reportId, 'founder-dna');
export const getBusinessDna = (reportId) => section(reportId, 'business-dna');

export function getInsights(reportId) {
  return get(`/reports/${reportId}/insights`);
}

export function getRecommendations(reportId) {
  return get(`/reports/${reportId}/recommendations`);
}

/**
 * How to reach each of the founder's next steps.
 *
 * The companion to getRecommendations, not a replacement: that endpoint returns
 * WHAT to do (the report's 3+3 action lines, which the Next-steps page shows),
 * this one returns HOW — for each of those same lines, the curated method
 * behind it. Before this existed the Next-steps and Recommendations pages both
 * rendered the first list, so the two sidebar entries showed one list twice.
 *
 * Shape: `{ report_id, steps: [{ step, type, priority, focus, frameworks:[{name, brief}] }] }`.
 */
export function getActionPlan(reportId) {
  return get(`/reports/${reportId}/action-plan`);
}

/**
 * The order both pages list the founder's actions in.
 *
 * Exported and shared rather than written twice, because the two pages are now
 * two views of ONE list: Next steps numbers the moves, Recommendations explains
 * move 1, move 2, move 3. If they sorted separately, "3" on one page would
 * eventually stop being "3" on the other, which is worse than the duplication
 * this split was made to fix.
 *
 * Priority ascending — the ranking the engine already produced — with solve
 * ahead of confirm on a tie: a solve is something to change and a confirm is
 * something to verify, and the sequencing copy ("the first move unlocks the
 * second") only reads true if the doing leads. Array.prototype.sort is stable
 * in every supported browser, so items within one group keep the engine's order.
 */
export function compareActions(a, b) {
  const byPriority = (a?.priority ?? 99) - (b?.priority ?? 99);
  if (byPriority !== 0) return byPriority;
  const rank = (x) => (x?.type === 'solve' ? 0 : 1);
  return rank(a) - rank(b);
}

/**
 * Load one DNA section, resolving the latest report first.
 *
 * Returns `{ status, report, section }` where status is:
 *   'ready'        — a report exists and the section is present
 *   'no-report'    — no diagnosis completed yet (offer to start one)
 *   'no-section'   — report exists but this section was not generated
 *   'error'        — something actually failed
 *
 * Four distinct states because each needs different copy. Collapsing them would
 * mean telling a founder "run a diagnosis" when they already have.
 */
export async function loadDna(which) {
  try {
    const report = await getLatestReport();
    if (!report) return { status: 'no-report', report: null, section: null };

    const id = report.report_id;
    const data = which === 'founder' ? await getFounderDna(id) : await getBusinessDna(id);
    if (!data) return { status: 'no-section', report, section: null };
    return { status: 'ready', report, section: data };
  } catch (error) {
    return { status: 'error', report: null, section: null, error };
  }
}

/** Keys inside a fact object that describe the report's machinery, not the founder.
 *
 * `red_flag_note` is a pillar's SCORING RULE, written for whoever tunes the
 * engine, and it rendered straight onto the Business DNA page: "A score below
 * 35% in this pillar triggers Section H (Psychological State Note)...". The
 * generator no longer puts it in founder-facing facts, but reports are stored
 * once and read many times, so every report generated before that fix still
 * carries it -- this filter is what keeps those readable. */
const INTERNAL_FACT_KEYS = new Set([
  'code', 'is_confident', 'tentative', 'narrator', 'red_flag_note',
]);

/** Top-level fact keys that drive rendering rather than telling the founder
 *  anything: `cta` is a flag the discovery-call section sets for itself, and
 *  surfaced as a fact it read "Cta: true". */
const INTERNAL_TOP_LEVEL_KEYS = new Set(['cta']);

function readable(value) {
  if (Array.isArray(value)) return value.map(readable).filter(Boolean).join(', ');
  if (value && typeof value === 'object') {
    // Nested objects (e.g. `archetype`) would otherwise render as "[object Object]".
    // Flatten to "Name · Motivation" style, dropping the internal bookkeeping.
    //
    // Booleans are dropped here rather than printed: this flattener throws the
    // KEY away and joins only the values, so a bare "false" carries no meaning
    // at all. Every business-DNA pillar carries `red_flag_triggered: false`,
    // which rendered as "Founder Readiness · <band description> · false" and
    // "Market Clarity · false" straight onto the report. Dropping them
    // structurally also means the next flag someone adds to a nested fact can't
    // leak the same way -- INTERNAL_FACT_KEYS only catches names known today.
    return Object.entries(value)
      .filter(([k, v]) => !INTERNAL_FACT_KEYS.has(k) && typeof v !== 'boolean'
                          && v !== null && v !== undefined && v !== '')
      .map(([, v]) => readable(v))
      .join(' · ');
  }
  // A top-level boolean keeps its label, so it stays -- but as words. `String(true)`
  // put a literal "true" under the heading "Provisional" on the founder's report.
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return String(value);
}

/**
 * `facts` is an open object on SectionOut, so its shape varies by report.
 * Normalise it into label/value pairs the UI can render without knowing the keys.
 *
 * Underscore-prefixed keys are skipped: the generator uses them for its own
 * bookkeeping (`_narrator` records which narrator produced the section), and a
 * founder reading their DNA should not be shown "narrator: template".
 */
export function factList(facts) {
  if (!facts || typeof facts !== 'object') return [];
  return Object.entries(facts)
    .filter(([key, v]) => !key.startsWith('_') && !INTERNAL_TOP_LEVEL_KEYS.has(key) &&
                          v !== null && v !== undefined && v !== '' &&
                          !(Array.isArray(v) && v.length === 0))
    .map(([key, value]) => ({
      /* The raw key, so a caller can look this fact up in a sibling map that is
         keyed by dimension code -- `_summaries` is keyed "core_values", and the
         label is "Core values", which is not the same string. */
      key,
      label: key.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase()),
      value: readable(value),
      /* THE SAME FACT, WITH ITS SEPARATE ANSWERS STILL SEPARATE.
         Most Founder DNA dimensions arrive as a LIST -- up to three of the
         founder's own answers to that dimension (see
         reasoning/engines/founder_dna_extras.py, which caps each at three).
         `value` flattens them with ", ", which is right for a one-line
         summary and wrong for a card: two unrelated narrative answers joined
         by a comma read as one run-on sentence ("Gather everything first, The
         most recent one was deciding which language..."), and the boundary
         the founder actually wrote is gone.
         `items` keeps that boundary so a caller can render one bullet per
         answer. A single-string fact is a one-item list, so callers do not
         need to branch. */
      items: (Array.isArray(value) ? value : [value]).map(readable).filter(Boolean),
      /* THE QUESTION EACH ANSWER ANSWERS, index-aligned with `items`.
         These questions ask for a specific moment -- "when did you last lose a
         day to something that did not matter?" -- so the answers are specific
         moments, and a card showing the answer alone reads as a non-sequitur
         under its heading. A live report's Focus Attention card said "Monday.";
         What drives you said "The bridge".
         Written by the backend under `_questions`, keyed by dimension code, so
         it is skipped by the filter above like every other underscore key. */
      /* THE READ: one line on what this dimension's answers show about the
         founder, which is what the card's heading promises. Written by the
         backend under `_reads` (see reasoning/engines/founder_dna_reads.py).
         Absent for a dimension whose answers name a moment without describing
         it -- "Our Halol plant head, Ramesh, 2022" -- and the card is dropped
         rather than shown, see FounderDNA.jsx. */
      read: (() => {
        const line = facts._reads && facts._reads[key];
        return typeof line === 'string' ? line.trim() : '';
      })(),
      questions: (() => {
        const asked = facts._questions && facts._questions[key];
        if (!Array.isArray(asked)) return [];
        return asked.map((q) => (typeof q === 'string' ? q.trim() : ''));
      })(),
    }))
    .filter(f => f.value !== '');
}

/**
 * Business DNA pillars as structured rows, not the flattened strings factList()
 * produces.
 *
 * The generic flattener joins a pillar's fields into one line -- "Retention ·
 * Critical Gap · <description>" -- which is all a text card ever needed. A card
 * that colours itself by band, or fills a bar from it, has to read the band as
 * its own value, so it gets its own reader rather than parsing that string back
 * apart.
 *
 * Returns [] when the section carries no pillars, which is the honest answer
 * for a report that predates them or for a variant that omits Business DNA --
 * the caller falls back to the generic fact grid rather than showing an empty
 * scaffold.
 */
export function pillarList(facts) {
  const raw = facts?.pillars;
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((p) => p && typeof p === 'object' && p.pillar_name)
    .map((p) => ({
      name: String(p.pillar_name),
      band: p.band ? String(p.band) : null,
      description: p.band_description ? String(p.band_description) : '',
      redFlag: Boolean(p.red_flag_triggered),
      // Why there is no band, so the card can say it. Older reports stored
      // before this existed carry nothing, and the card falls back to a plain
      // "Not assessed" rather than guessing a reason.
      notAssessedReason: p.not_assessed_reason ? String(p.not_assessed_reason) : null,
    }));
}

/**
 * A public link to this report. The shared view is a strict subset — headings
 * and prose only, no scores, facts or reasoning — so sharing one cannot leak
 * the engine's internals to whoever the founder sends it to.
 */
export function createShareLink(reportId) {
  return post(`/reports/${reportId}/share`, {});
}

/**
 * Every live share link for this report, so a founder can see what is out there.
 *
 * Carries access_count and last_accessed_at, which is the part that matters:
 * deciding whether to revoke a link is a different decision when it has been
 * opened eleven times than when it has never been opened at all.
 */
export function listShareLinks(reportId) {
  return get(`/reports/${reportId}/shares`);
}

/**
 * Revoke one share link, immediately and permanently.
 *
 * This existed on the API from the start and nothing in the app ever called it,
 * so a founder could publish a link to their own diagnosis -- readable by anyone
 * holding it, no sign-in -- and then had no way to take it back for thirty days
 * except emailing support.
 */
export function revokeShareLink(reportId, token) {
  return del(`/reports/${reportId}/share/${encodeURIComponent(token)}`);
}
