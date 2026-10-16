-- =====================================================================
-- cache_working.sql  --  read-only. Is prompt caching actually working?
--
--   psql "$PROD_URL" -f scripts/diagnostics/cache_working.sql
--
-- Run this AFTER one real diagnosis on the deployed build. Prompt caching
-- cannot be proved from code; it either shows up in the vendor's own
-- counters or it does not.
--
-- What good looks like:
--   * the FIRST call of a session stores the prefix  (cache_write > 0)
--   * every call after it reads the prefix back      (cache_read  > 0)
--   * input_tokens on those later calls drops sharply
--
-- If cache_read stays 0 while cache_write keeps climbing, something is
-- changing the prompt between calls -- a timestamp, an id, a reordered
-- list -- and each call is storing a brand new prefix instead of reusing
-- one. Section 3 is there to catch exactly that.
-- =====================================================================

\pset pager off
\echo ''
\echo '*** 0. READ THIS FIRST -- CAN YOU SEE THE ROWS AT ALL? *****'
\echo ''
\echo 'llm_call_log has Row Level Security switched on, with a policy'
\echo 'that shows each founder only their OWN rows. Run this script as'
\echo 'a role WITHOUT bypassrls and every section below returns zero --'
\echo 'not because caching failed, but because you cannot see anything.'
\echo 'That is the same trap that made `founders` read 0 and look like'
\echo 'lost data. Check the verdict on the next line before you believe'
\echo 'a single number in this report.'

SELECT current_user                                   AS connected_as,
       rolbypassrls                                   AS bypasses_rls,
       rolsuper                                       AS is_superuser,
       (SELECT count(*) FROM llm_call_log)            AS rows_you_can_see,
       CASE
         WHEN rolbypassrls OR rolsuper
           THEN 'OK -- you can see every row. Numbers below are real.'
         ELSE 'STOP -- this role is filtered by RLS. Zeros below mean '
              '"invisible", NOT "not happening". Re-run as a role with '
              'BYPASSRLS before drawing any conclusion.'
       END                                            AS verdict
FROM pg_roles
WHERE rolname = current_user;

\echo ''
\echo '=== 1. Is anything being cached at all? ===================='
\echo '(NULL = not recorded, so the build predates this change or the'
\echo ' provider does not cache. 0 = caching ran and cached nothing.)'

SELECT
  count(*)                                               AS calls,
  count(cache_read_tokens)                               AS calls_with_cache_recorded,
  count(*) FILTER (WHERE cache_read_tokens > 0)          AS calls_that_read_cache,
  count(*) FILTER (WHERE cache_write_tokens > 0)         AS calls_that_stored_cache
FROM llm_call_log
WHERE created_at >= now() - interval '24 hours';

\echo ''
\echo '=== 2. Per job: how much of the prompt came from cache? ====='
\echo '(cached_share_pct is the headline. The jobs sending a big fixed'
\echo ' rubric should sit high; short prompts stay at 0 by design.)'

SELECT task,
       count(*)                                          AS calls,
       round(avg(input_tokens))                          AS avg_uncached_in,
       round(avg(cache_read_tokens))                     AS avg_from_cache,
       round(100.0 * sum(cache_read_tokens)
             / NULLIF(sum(coalesce(input_tokens,0)
                          + coalesce(cache_read_tokens,0)
                          + coalesce(cache_write_tokens,0)), 0), 1) AS cached_share_pct,
       round(sum(estimated_cost_usd)::numeric, 4)        AS usd
FROM llm_call_log
WHERE status IN ('ok','success')
  AND created_at >= now() - interval '24 hours'
GROUP BY task
ORDER BY usd DESC NULLS LAST;

\echo ''
\echo '=== 3. Are we storing the prefix over and over? ============='
\echo 'THIS IS THE FAILURE TO WATCH FOR. Storing costs MORE than just'
\echo 'sending the text. If a job writes the cache on most of its calls'
\echo 'and rarely reads it, caching is costing us money, not saving it.'
\echo 'stores_per_read above ~1 means the prompt is not staying'
\echo 'identical and the leading text needs auditing.'

SELECT task,
       count(*) FILTER (WHERE cache_write_tokens > 0) AS stores,
       count(*) FILTER (WHERE cache_read_tokens  > 0) AS reads,
       round(
         (count(*) FILTER (WHERE cache_write_tokens > 0))::numeric
         / NULLIF(count(*) FILTER (WHERE cache_read_tokens > 0), 0), 2
       ) AS stores_per_read
FROM llm_call_log
WHERE status IN ('ok','success')
  AND cache_read_tokens IS NOT NULL
  AND created_at >= now() - interval '24 hours'
GROUP BY task
ORDER BY stores DESC;

\echo ''
\echo '=== 4. Before and after, on the same job ===================='
\echo '(Compares calls that read cache against calls that did not.'
\echo ' Only meaningful once both appear -- i.e. after a deploy.)'

SELECT task,
       CASE WHEN coalesce(cache_read_tokens,0) > 0 THEN 'read from cache'
            ELSE 'no cache' END                          AS kind,
       count(*)                                          AS calls,
       round(avg(estimated_cost_usd)::numeric, 6)        AS avg_usd_per_call
FROM llm_call_log
WHERE status IN ('ok','success')
  AND created_at >= now() - interval '7 days'
GROUP BY task, kind
HAVING count(*) > 0
ORDER BY task, kind;

\echo ''
\echo '=== done ==================================================='
