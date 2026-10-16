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
\echo 'llm_call_log has Row Level Security on, with a policy showing each'
\echo 'founder only their own rows. If this role is filtered by it, every'
\echo 'section below returns zero -- not because caching failed, but'
\echo 'because you cannot see anything. Read the verdict before believing'
\echo 'a single number in this report.'
\echo ''
\echo 'THREE ways to be exempt, not one. BYPASSRLS is only the third:'
\echo '  * you OWN the table, and FORCE ROW LEVEL SECURITY is off'
\echo '    (this is the usual case -- owners are exempt by default, and'
\echo '     rolbypassrls=false is irrelevant to an owner)'
\echo '  * you are a superuser'
\echo '  * you have BYPASSRLS'
\echo 'Checking rolbypassrls alone will tell an owner they are blocked'
\echo 'when they are not.'

SELECT
  current_user                                           AS connected_as,
  pg_get_userbyid(c.relowner)                            AS table_owner,
  pg_has_role(current_user, c.relowner, 'USAGE')         AS you_are_the_owner,
  c.relforcerowsecurity                                  AS force_rls,
  r.rolsuper                                             AS is_superuser,
  r.rolbypassrls                                         AS bypasses_rls,
  (SELECT count(*) FROM llm_call_log)                    AS rows_you_can_see,
  CASE
    WHEN r.rolsuper
      THEN 'OK -- superuser, sees every row. Numbers below are real.'
    WHEN r.rolbypassrls
      THEN 'OK -- has BYPASSRLS. Numbers below are real.'
    WHEN pg_has_role(current_user, c.relowner, 'USAGE') AND NOT c.relforcerowsecurity
      THEN 'OK -- you own this table and FORCE RLS is off, so RLS does '
           'not apply to you. Numbers below are real. (BYPASSRLS being '
           'false does not matter here.)'
    WHEN pg_has_role(current_user, c.relowner, 'USAGE') AND c.relforcerowsecurity
      THEN 'STOP -- you own the table but FORCE ROW LEVEL SECURITY is ON, '
           'so the policy applies to you too. Zeros below mean invisible, '
           'not absent.'
    ELSE 'STOP -- this role is filtered by RLS and does not own the table. '
         'Zeros below mean "invisible", NOT "not happening". Re-run as the '
         'table owner (see table_owner above) before concluding anything.'
  END                                                    AS verdict
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
JOIN pg_roles r ON r.rolname = current_user
WHERE c.relname = 'llm_call_log';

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
