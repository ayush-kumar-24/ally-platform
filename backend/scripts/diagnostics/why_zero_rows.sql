-- =====================================================================
-- why_zero_rows.sql  --  read-only production diagnostic
--
-- Run this when a row-count report shows 0 for a table that should
-- obviously have data (founders, notifications, conversations, payments).
--
-- It changes nothing. Every statement is a SELECT.
--
--   psql "$PROD_URL" -f scripts/diagnostics/why_zero_rows.sql
--
-- Send back the whole output. Sections 1-5 together say whether the
-- data is missing or the count was.
--
-- ANSWERED, 2026-10-16. Run on production, the verdict was: `founders`
-- reading 0 is a Row Level Security visibility problem, NOT lost data.
-- The rows are there; the connected role could not see them, and
-- Postgres returns an empty result for that rather than an error.
--
-- So this is not a one-off scare, it is a standing trap: ANY row-count
-- or reporting query run against production as a role without
-- BYPASSRLS will silently under-report every RLS-protected table, and
-- it will look exactly like missing data. Section 2 below is the check
-- that catches it -- read `bypasses_rls` before trusting any count.
--
-- Two ways to get honest numbers:
--   * run as a role with BYPASSRLS (what section 2 reports), or
--   * set the founder context first, if you want one founder's view.
--
-- Keep this script as the first thing to run the next time a
-- production count looks impossible.
-- =====================================================================

\pset pager off
\echo ''
\echo '=== 1. WHICH database, WHICH schema, WHICH user ============='
\echo '(If this is not the database the live app writes to, stop here.)'

SELECT current_database()                       AS database,
       current_user                             AS connected_as,
       current_schema()                         AS default_schema,
       current_setting('search_path')           AS search_path,
       inet_server_addr()                       AS server_ip,
       version()                                AS pg_version;

\echo ''
\echo '=== 2. Can this user even SEE all rows? ====================='
\echo '(bypasses_rls = f means Row Level Security can hide rows from'
\echo ' you without any error. Counts would silently read low or 0.)'

SELECT rolname                AS role,
       rolsuper               AS is_superuser,
       rolbypassrls           AS bypasses_rls
FROM pg_roles
WHERE rolname = current_user;

\echo ''
\echo '=== 3. Is `founders` duplicated in another schema? =========='
\echo '(Two tables with the same name = a count can hit the empty one.)'

SELECT n.nspname AS schema, c.relname AS table_name, c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
  AND c.relname IN ('founders', 'notifications', 'conversations',
                    'messages', 'payments', 'sessions', 'answers')
ORDER BY c.relname, n.nspname;

\echo ''
\echo '=== 4. REAL count vs PLANNER ESTIMATE ======================'
\echo '(real_count is the truth. estimate is what pg_class.reltuples'
\echo ' says -- it reads 0 or -1 on a table that was never analyzed,'
\echo ' which is how a report can claim 0 on a table full of rows.)'

SELECT t.table_name,
       (xpath('/row/c/text()',
              query_to_xml(format('SELECT count(*) AS c FROM public.%I', t.table_name),
                           false, true, '')))[1]::text::bigint AS real_count,
       c.reltuples::bigint                                     AS estimate,
       c.relrowsecurity                                        AS rls_enabled,
       GREATEST(c.relpages, 0)                                 AS disk_pages
FROM information_schema.tables t
JOIN pg_class c   ON c.relname = t.table_name
JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
WHERE t.table_schema = 'public'
  AND t.table_type = 'BASE TABLE'
ORDER BY real_count DESC, t.table_name;

\echo ''
\echo '=== 5. THE IMPOSSIBILITY CHECK ============================='
\echo 'Every table below has a NOT NULL foreign key to founders.'
\echo 'Postgres physically refuses to store such a row unless a'
\echo 'matching founders row exists. So if ANY of these has rows'
\echo 'while founders reads 0, the 0 is wrong -- not the data.'
\echo 'If this section comes back EMPTY, the foreign keys are'
\echo 'missing in this database -- a separate, real drift problem.'

WITH founder_fks AS (
    SELECT src.relname AS child_table,
           att.attname AS fk_column,
           att.attnotnull AS fk_not_null
    FROM pg_constraint k
    JOIN pg_class src     ON src.oid = k.conrelid
    JOIN pg_class tgt     ON tgt.oid = k.confrelid
    JOIN unnest(k.conkey) AS u(attnum) ON TRUE
    JOIN pg_attribute att ON att.attrelid = k.conrelid AND att.attnum = u.attnum
    WHERE k.contype = 'f' AND tgt.relname = 'founders'
)
SELECT f.child_table,
       f.fk_column,
       f.fk_not_null,
       (xpath('/row/c/text()',
              query_to_xml(format('SELECT count(*) AS c FROM public.%I', f.child_table),
                           false, true, '')))[1]::text::bigint AS child_rows
FROM founder_fks f
WHERE f.fk_not_null
ORDER BY child_rows DESC;

\echo ''
\echo '=== 6. Orphan check ========================================'
\echo '(Rows whose founder genuinely no longer exists. Should be 0.'
\echo ' Anything above 0 means constraints are not being enforced.)'

SELECT 'founder_daily_quotes' AS child_table, count(*) AS orphan_rows
FROM founder_daily_quotes q
LEFT JOIN founders f ON f.founder_id = q.founder_id
WHERE f.founder_id IS NULL
UNION ALL
SELECT 'current_problem_answers', count(*)
FROM current_problem_answers a
LEFT JOIN founders f ON f.founder_id = a.founder_id
WHERE f.founder_id IS NULL;

\echo ''
\echo '=== done ==================================================='
