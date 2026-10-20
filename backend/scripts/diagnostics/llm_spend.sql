-- =====================================================================
-- llm_spend.sql  --  read-only. What we actually spend on the LLM.
--
--   psql "$PROD_URL" -f scripts/diagnostics/llm_spend.sql
--
-- Answers, with real numbers instead of opinions:
--   * what we spend per month
--   * which job costs the most
--   * how much of it is INPUT (input is what caching makes cheap)
--   * what a single diagnosis costs us
-- =====================================================================

\pset pager off
\echo ''
\echo '=== 1. Spend per month ======================================'

SELECT to_char(created_at, 'YYYY-MM')                   AS month,
       count(*)                                         AS calls,
       sum(input_tokens)                                AS input_tokens,
       sum(output_tokens)                               AS output_tokens,
       round(sum(estimated_cost_usd)::numeric, 2)       AS usd
FROM llm_call_log
GROUP BY 1 ORDER BY 1 DESC;

\echo ''
\echo '=== 2. Spend per job, biggest first ========================='
\echo '(input_share tells you where caching pays. The closer to 100%,'
\echo ' the more a stable prompt prefix saves you.)'

SELECT task,
       model_id,
       count(*)                                          AS calls,
       round(avg(input_tokens))                          AS avg_input,
       round(avg(output_tokens))                         AS avg_output,
       round(100.0 * sum(input_tokens)
             / NULLIF(sum(input_tokens + output_tokens), 0), 1) AS input_share_pct,
       round(sum(estimated_cost_usd)::numeric, 2)        AS usd,
       round(avg(estimated_cost_usd)::numeric, 5)        AS usd_per_call,
       round(avg(latency_ms))                            AS avg_ms
FROM llm_call_log
WHERE status IN ('ok', 'success')
GROUP BY 1, 2
ORDER BY usd DESC NULLS LAST;

\echo ''
\echo '=== 3. Cost of one finished diagnosis ======================='
\echo '(This is the number to compare any alternative against.'
\echo ' 0 sessions means session_id is not being filled in -- then'
\echo ' use the per-call figures in section 2 instead.)'

WITH per_session AS (
    SELECT session_id,
           sum(estimated_cost_usd) AS session_cost,
           count(*)                AS calls
    FROM llm_call_log
    WHERE session_id IS NOT NULL
    GROUP BY session_id
)
SELECT count(*)                                        AS sessions,
       round(avg(calls), 1)                            AS avg_llm_calls,
       round(avg(session_cost)::numeric, 4)            AS avg_usd,
       round(min(session_cost)::numeric, 4)            AS cheapest_usd,
       round(max(session_cost)::numeric, 4)            AS dearest_usd
FROM per_session;

\echo ''
\echo '=== 4. Failures we are paying for =========================='
\echo '(A failed call has no cost recorded against it -- we are not'
\echo ' told the tokens -- so read the COUNT here, not the dollars.)'

SELECT status, count(*) AS calls,
       round(sum(estimated_cost_usd)::numeric, 2) AS usd
FROM llm_call_log GROUP BY 1 ORDER BY calls DESC;

\echo ''
\echo '=== 4b. Retries: how often we sent the same prompt twice ===='
\echo '(attempts counts every send. wasted counts the ones the'
\echo ' vendor answered with something unreadable -- generated,'
\echo ' billed, thrown away. A retry after a timeout, a 429 or a'
\echo ' 500 processed nothing and is NOT counted as wasted.'
\echo ''
\echo ' NULL attempts = logged before we started counting, not zero.'
\echo ' If every row is NULL, nothing has run since the deploy.)'

SELECT task,
       count(*)                                        AS calls,
       count(*) FILTER (WHERE attempts IS NULL)        AS not_measured,
       count(*) FILTER (WHERE attempts > 1)            AS calls_that_retried,
       sum(greatest(coalesce(attempts, 1) - 1, 0))     AS extra_sends,
       sum(coalesce(wasted_attempts, 0))               AS sends_we_paid_for_nothing
FROM llm_call_log
GROUP BY 1
HAVING count(*) FILTER (WHERE attempts > 1) > 0
    OR sum(coalesce(wasted_attempts, 0)) > 0
ORDER BY sends_we_paid_for_nothing DESC, extra_sends DESC;

\echo ''
\echo '(Empty above = no call has retried since counting began.'
\echo ' That is the good answer: there is no retry waste to chase.)'

\echo ''
\echo '=== 4c. Money that bought nothing =========================='
\echo '(These calls SUCCEEDED and we were billed. The reply then'
\echo ' failed to parse, the code fell back to the safe path, and'
\echo ' the founder got the answer we would have given for free.'
\echo ''
\echo ' This is the leak that produced "Emotional Intelligence:'
\echo ' Farhan." on a live report -- paid for a real summary, lost'
\echo ' it to a cut-off reply, and nobody knew.)'

SELECT task,
       unusable_reason,
       count(*)                                   AS calls,
       round(sum(estimated_cost_usd)::numeric, 4) AS usd_for_nothing
FROM llm_call_log
WHERE unusable_reason IS NOT NULL
GROUP BY 1, 2
ORDER BY usd_for_nothing DESC NULLS LAST;

\echo ''
\echo '(Empty = no reply has been reported unusable. Note only two'
\echo ' places report so far: the next-question advisor and the'
\echo ' Founder DNA reads. The report narrator cannot yet -- it is'
\echo ' wired through a text-only callable on purpose.)'

\echo ''
\echo '=== 5. How much labelled data we have ======================'
\echo '(Fine-tuning needs examples a HUMAN marked as good. Model'
\echo ' output on its own only teaches a copy of what we already run.)'

SELECT 'llm calls logged'       AS what, count(*)::text AS how_many FROM llm_call_log
UNION ALL SELECT 'diagnosis answers',   count(*)::text FROM answers
UNION ALL SELECT 'chat messages',       count(*)::text FROM messages
UNION ALL SELECT 'reports produced',    count(*)::text FROM founder_reports
UNION ALL SELECT 'founder feedback (human signal)', count(*)::text FROM founder_feedback
UNION ALL SELECT 'suggestion feedback (human signal)', count(*)::text FROM suggestion_feedback;

\echo ''
\echo '=== done ==================================================='
