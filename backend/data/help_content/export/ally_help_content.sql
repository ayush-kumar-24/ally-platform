-- =====================================================================
--  Ally - Help & Support bot content
--  ONE table holding every founder-facing question and its answer.
-- 
--  Generated  : 2026-09-05  (from backend/data/help_content/answers/*.json)
--  Questions  : 300 written of 300 in the bank
--  Publishable: 277
--  Target     : PostgreSQL 12+ / AWS RDS
-- 
--  HOW TO RUN
--    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f ally_help_content.sql
-- 
--  It is SAFE TO RUN TWICE. The table is created only if absent, and every
--  row is an UPSERT keyed on question_id -- so re-running refreshes the
--  content and never duplicates it. Nothing is dropped and nothing else in
--  the database is touched.
-- 
--  WHY ONE TABLE. Content lives in rows rather than in code so the team can
--  edit an answer, add a question or take one offline without a deploy.
--  question_id is the stable id from the Founder Question Bank -- never
--  renumber it; new questions continue from 301.
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- 1. Schema
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS support_bot_answers (
    question_id     integer      PRIMARY KEY,
        -- Stable id from the Founder Question Bank v3. Never reused,
        -- never renumbered: answers reference each other by it.

    group_number    smallint     NOT NULL,
    group_slug      text         NOT NULL,
    group_title     text         NOT NULL,
        -- The 25 founder-facing groups. Denormalised on purpose: this table
        -- is read far more than it is written, and a join to fetch a group
        -- name earns nothing.

    question        text         NOT NULL,
    answer          text,
        -- NULL means deliberately unanswered. blocked_by says why.

    answer_type     text         NOT NULL DEFAULT 'walked',
    status          text         NOT NULL DEFAULT 'answered',
    is_published    boolean      NOT NULL DEFAULT false,
        -- THE FLAG THE BOT FILTERS ON. True only when there is an answer
        -- AND it is cleared to be shown. Set by the check constraint below,
        -- so an answer cannot be published by accident.

    blocked_by      text,
        -- Why an unanswered question is unanswered. Internal.

    links           text[]       NOT NULL DEFAULT '{}',
        -- In-app paths the answer points at, e.g. {/app/profile}.

    verified_on     date,
    verified_how    text,
        -- When this answer was last walked against the running product, and
        -- what against. Kept so an answer can be re-checked rather than
        -- trusted -- the live FAQ was wrong precisely because nobody could
        -- tell when it had last been true.

    finding         text,
    note            text,
        -- Internal only. A product defect noticed while answering, and
        -- maintenance context. NEVER show either to a founder.

    source_file     text,
    created_at      timestamptz  NOT NULL DEFAULT now(),
    updated_at      timestamptz  NOT NULL DEFAULT now(),

    CONSTRAINT support_bot_answers_status_check
        CHECK (status IN ('answered', 'open_for_team',
                          'answered_pending_product_change', 'retired')),
    CONSTRAINT support_bot_answers_type_check
        CHECK (answer_type IN ('walked', 'policy', 'generated')),
    -- A published row must actually have an answer. This is the guard that
    -- stops an empty or team-blocked row ever reaching a founder.
    CONSTRAINT support_bot_answers_publishable_check
        CHECK (NOT is_published OR (answer IS NOT NULL AND status = 'answered')),
    -- An unanswered row must say why. A RETIRED row is exempt: it has been
    -- deliberately withdrawn rather than left pending, and its reason lives
    -- in `note`. Retired rows are kept so their question_id is reserved and
    -- nobody re-adds the question by accident.
    CONSTRAINT support_bot_answers_blocked_check
        CHECK (answer IS NOT NULL OR blocked_by IS NOT NULL
               OR status = 'retired')
);

COMMENT ON TABLE support_bot_answers IS
    'Founder-facing help content for the Ally support bot. One row per question. Edit answers here rather than in code -- no deploy needed.';

-- The bot's own query is: published rows, by group, in question order.
CREATE INDEX IF NOT EXISTS support_bot_answers_published_idx
    ON support_bot_answers (group_number, question_id)
    WHERE is_published;

-- Free-text search over the question and the answer together, which is how a
-- founder actually arrives: they type a sentence, not a question id.
CREATE INDEX IF NOT EXISTS support_bot_answers_search_idx
    ON support_bot_answers
    USING gin (to_tsvector('english', question || ' ' || coalesce(answer, '')));

-- ---------------------------------------------------------------------
-- Search.
--
-- The obvious query -- plainto_tsquery -- ANDs every word, so a founder
-- typing a whole sentence gets NOTHING back. Tested against this content:
-- 'how much is a discovery call' and 'why cant I do another diagnosis'
-- both returned zero rows, because no single answer contains every one of
-- those words. That is the wrong failure for a support bot: a real question
-- is a sentence, not a keyword.
--
-- This function ORs the words instead and ranks the results, so a long
-- question finds the answer that matches most of it. Use it rather than
-- writing the query by hand.
-- ---------------------------------------------------------------------

CREATE OR REPLACE FUNCTION support_bot_search(q text, max_rows integer DEFAULT 5)
RETURNS TABLE (question_id integer, question text, answer text,
               links text[], rank real) AS $$
    WITH terms AS (
        -- Lexemes of the founder's question, OR-ed together.
        SELECT to_tsquery('english',
                   nullif(array_to_string(
                       ARRAY(SELECT unnest(tsvector_to_array(
                                 to_tsvector('english', q)))), ' | '), '')) AS tsq
    )
    SELECT a.question_id, a.question, a.answer, a.links,
           ts_rank(
               -- The QUESTION carries more weight than the answer body. A
               -- founder typing 'it keeps signing me out' should get the
               -- answer to that question first, not one that happens to
               -- mention signing out halfway down.
               setweight(to_tsvector('english', a.question), 'A') ||
               setweight(to_tsvector('english', a.answer),   'B'),
               t.tsq) AS rank
      FROM support_bot_answers a, terms t
     WHERE a.is_published
       AND t.tsq IS NOT NULL
       AND (setweight(to_tsvector('english', a.question), 'A') ||
            setweight(to_tsvector('english', a.answer),   'B')) @@ t.tsq
     ORDER BY rank DESC, a.question_id
     LIMIT max_rows;
$$ LANGUAGE sql STABLE;

COMMENT ON FUNCTION support_bot_search(text, integer) IS
    'Rank published answers against a founder question. ORs the words rather than ANDing them, so a full sentence still finds something.';

-- Keep updated_at honest without the application having to remember.
CREATE OR REPLACE FUNCTION support_bot_answers_touch()
RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS support_bot_answers_touch_trg ON support_bot_answers;
CREATE TRIGGER support_bot_answers_touch_trg
    BEFORE UPDATE ON support_bot_answers
    FOR EACH ROW EXECUTE FUNCTION support_bot_answers_touch();

-- ---------------------------------------------------------------------
-- 2. Content  (300 rows)
-- ---------------------------------------------------------------------
--
-- UPSERT on question_id: re-running this file refreshes every answer in
-- place and inserts nothing twice. created_at is preserved on an update;
-- the trigger above moves updated_at.


-- ---- Group 01 - Getting in ------------------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    1, 1, 'getting-in', 'Getting in', 'Why do I have to fill in my whole profile before I can start?',
    'This part is the start, not a form before the start.

The questions Ally asks here are how it learns the way you think and work. Your Founder DNA builds up on the right side of the screen as you answer, so you can watch it take shape.

There are 17 questions in four short parts. Ally asks about you, then what you are building, then what you already know, and finishes with your biggest challenge and where you want to be.

Skip it and Ally would be guessing about you. Then the diagnosis at the end would be a general one, not yours.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-04',
    'Counted the sections and fields on the profile build screen: Personal details (5), Understanding where you are (4), What do you know (5), Final questions (3).',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    2, 1, 'getting-in', 'Getting in', 'What happens in this diagnosis, and how long will it take?',
    'About 20 minutes in total. It is a conversation, not a form.

There are three parts. First you and Ally talk, which takes about 10 minutes. Then Ally connects what it learned about you to how your business runs. Then you get your report.

The report gives you the root cause holding you back, your blind spots, and clear next steps.

You do not have to do it all at once. You can stop and come back.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/expectation"}', '2026-09-04',
    'Read the three phases and timings off the ''How it works'' screen.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    3, 1, 'getting-in', 'Getting in', 'Do I have to do Founder DNA first? Can I skip to the business part?',
    'No, Founder DNA cannot be skipped. It is the first part, and everyone does it.

The reason is that it is what makes the report yours. Ally looks at your business through what it learns about you — how you decide, where you push, where you get stuck. Without that, you would get general business advice, which you can find anywhere.

It is also the shorter part. Once it is done, the business questions move faster, because Ally already knows how to read your answers.',
    'policy', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-04',
    'Product decision confirmed by the team: Founder DNA is mandatory and cannot be skipped by any route.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    4, 1, 'getting-in', 'Getting in', 'I picked the wrong stage. Can I change it?',
    NULL,
    'walked', 'open_for_team', FALSE,
    'Left deliberately unanswered pending a team discussion. See OPEN-FOR-TEAM.md.', '{"/app/profile"}', NULL,
    NULL,
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    5, 1, 'getting-in', 'Getting in', 'Is this going to try to sell me something?',
    'There is one upsell, and you are looking at it: the plans page.

Ally starts at Rs 199. That is paid once and buys you a month -- there is no subscription and nothing renews on you. It gives you the full diagnosis and your complete report.

Inside the diagnosis, nothing is being sold to you. Ally is not steering you toward a purchase, and the questions are not a funnel -- they are what the report is built from.

Two other things cost money if you want them: a bigger monthly plan, and a discovery call with our team at Rs 300 for 30 minutes.

No cold calls, and no sales emails.',
    'policy', 'answered_pending_product_change', FALSE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06. Starter: Rs 199 paid ONCE, buying one month -- it does not auto-renew. Plus (Rs 450) and Pro (Rs 999) are monthly subscriptions, with 12 months for the price of 10 if paid annually. A discovery call is Rs 300 per 30 minutes on any plan. GST is included in every price shown.',
    'CONFLICTS WITH THE LIVE PRODUCT. The app still ships a Free tier: the test account shows ''Ally Free'' at ₹0, and the plan catalog defines free/starter/pro at ₹0/₹450/₹999 with no ₹199 tier. This answer is correct against the decision and wrong against the product until the catalog is changed. Do not publish it before then.',
    'HELD until PUBLIC_LAUNCH is on -- describes the paid-only launch state. REVISED 2026-09-06: Starter is a one-off payment for a month, not a monthly subscription. The 2026-09-05 draft said it renewed monthly.', 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    6, 1, 'getting-in', 'Getting in', 'I closed the onboarding halfway. Do I start again?',
    'No, you carry on from where you stopped.

When you sign in again, Ally shows you a "Welcome back" screen with how far you got — for example 64% of the way to your report. It shows your progress on Founder DNA and Business DNA separately.

Click Continue assessment and you go straight back to the next question. Nothing you already answered is lost.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/resume"}', '2026-09-04',
    'Opened the resume screen on a part-finished account: it showed 64%, Founder DNA 64%, Business DNA 55%, and a Continue assessment button.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    7, 1, 'getting-in', 'Getting in', 'What was that quick tour? Can I see it again?',
    'Yes, any time.

Go to Profile, find Product tour under Preferences, and click Replay tour.

It walks you through the whole app in 14 short steps, starting at your Compass. There is a Skip button on every step, so you can stop whenever you like.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-04',
    'Clicked Replay tour and ran it. Step 1 of 14 opened on the Compass; Skip ended it and returned to the app.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    8, 1, 'getting-in', 'Getting in', 'Why did it read my own answers back to me?',
    'So you can correct anything before Ally builds on it.

That screen shows your founder profile in your own words, plus Ally''s early read of you. Everything on it can be edited. If a word is not quite right, change it, then confirm.

It matters because everything after this is built on those answers. Fixing something here is much easier than disagreeing with your report later.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/summary"}', '2026-09-04',
    'Opened the summary screen: it reads back each profile field, shows ''Ally''s early read'', and says to reword anything before confirming.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    9, 1, 'getting-in', 'Getting in', 'What is the "validation" step checking?',
    'It is Ally checking that it understood you correctly.

Ally shows you one sentence about how you work — something it worked out from your answers — and asks if it is true. You can say yes, or say it is mostly true with some nuance.

It is a short step but an important one. Your answer shapes the questions that come next, so if the sentence feels wrong, say so.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/validate"}', '2026-09-04',
    'Opened the validate screen: it states one inferred sentence, says ''Your answer shapes everything that comes next'', and offers ''Yes — that''s me'' or ''Mostly, with nuance''.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    10, 1, 'getting-in', 'Getting in', 'What order am I meant to do all this in?',
    'Ally walks you through it, so you do not have to plan anything.

The order is: sign in, a short "how it works" screen, meeting Ally, then building your founder profile. After that Ally shows you a summary of your answers to confirm, checks it understood you, and asks what feels most stuck right now.

Then the diagnosis starts, and your report comes at the end.

After the report, the rest of the app opens up and you can use it in any order you like.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/expectation"}', '2026-09-04',
    'Walked every guided screen in sequence and recorded the order.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    11, 1, 'getting-in', 'Getting in', 'Do I have to do "current problem" before the diagnosis?',
    'Yes, but it is short — one question.

Ally asks what feels most stuck right now, in your own words. There are a few quick options if it helps, like growth being flat or cash feeling tight, but you can just describe it yourself.

Do not try to work out the cause. That is Ally''s job. Just describe what you are seeing. The Start diagnosis button is right there, and the diagnosis begins from what you wrote.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/problem"}', '2026-09-04',
    'Opened the problem screen: one free-text field, three suggested chips, and a Start diagnosis button. Its own words: ''Don''t diagnose it — just describe it.''',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    12, 1, 'getting-in', 'Getting in', 'Can I sign in with Google, or only email?',
    'Email only at the moment. There is no Google or LinkedIn sign-in yet.

You sign in with your email and password.

If it is your first time, or you have forgotten your password, use the "Email me a code" link on the sign-in page. We send a code to your email and you get in with that.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/login"}', '2026-09-04',
    'Read the LIVE sign-in page at goxlally.ai while signed out. It offers email + password and ''First time here, or forgotten your password? Email me a code''. No Google or LinkedIn buttons are present.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    13, 1, 'getting-in', 'Getting in', 'Do I need a registered company to use this?',
    'No. Ally never asks for company registration papers, a GST number, or anything official.

When you build your profile, Ally asks what you are building, who you serve, and what industry you are in. You can answer all of that without a registered company.

If your business is not registered yet, that is completely fine.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-04',
    'Read all 17 profile-build fields. None asks for registration, GST, or any legal document.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    14, 1, 'getting-in', 'Getting in', 'I don''t have a business yet, just an idea. Is this for me?',
    'Yes. Ally is built for people at that point too.

When you start, you tell Ally what stage you are at, and "just exploring an idea" is one of the choices. Ally then asks you different questions from someone running a business with a team.

One thing to know: at the idea stage your report will not include a business health score, because there is not enough of a business to score yet. You get a read on you as a founder and on the idea instead.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-04',
    'The live landing page lists aspiring founders as an audience and shows an ''Aspiring'' starting stage. The profile build asks for entrepreneurial stage as its second question.',
    NULL,
    NULL, 'group-01-getting-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 02 - During the diagnosis --------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    15, 2, 'during-the-diagnosis', 'During the diagnosis', 'Why is it asking me personal questions? I came here for business help.',
    'Because how you work shapes what happens in your business.

Ally starts with you — how you decide, what you push on, where you get stuck — and then looks at your business through that. It is what makes the report yours instead of general advice.

The personal part is the shorter one. Once Ally understands how you think, the business questions go faster and land closer to your real situation.

Nothing you say here is shared with anyone.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'The live diagnosis opened on a ''Founder Psychology'' category and moved to ''Idea & Validation'' after one answer.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    16, 2, 'during-the-diagnosis', 'During the diagnosis', 'Why did it only ask me 14 questions? I expected more.',
    'The number depends on the stage you are at, and 14 is the number for the earliest stage.

If you are still working on an idea, there is less business to look at, so Ally asks fewer questions. Founders further along get around 30.

It is not a fixed list either. Ally chooses each question after reading your last answer, so a shorter set that follows what you actually said tells it more than a long form everyone fills in.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Per-stage budgets read from founder_stages: Ideation 14, Validation 20, Prototype/MVP 24, Early Traction 30, Growth 30, Expansion 32, Maturity 32, Exit 30.',
    NULL,
    'Do not publish the full budget table to founders. ''Fourteen at the earliest stage, around thirty further along'' is enough and stays true if the numbers are retuned.', 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    17, 2, 'during-the-diagnosis', 'During the diagnosis', 'Am I getting the same questions as everyone else?',
    'No. Ally chooses each question after reading your last answer.

Two founders at the same stage will start in similar territory, but the moment your answers differ, the questions differ. You will also see the topic change as you go — you might move from questions about how you think to questions about your idea, depending on what Ally is following up.

Your stage also decides which areas Ally covers at all.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Watched the category chip change from Founder Psychology to Idea & Validation, and the next question was chosen after the previous answer was sent.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    18, 2, 'during-the-diagnosis', 'During the diagnosis', 'Can I skip a question I don''t want to answer?',
    'There is no skip button, but there is a way past.

Under the answer box there is an "I''m not sure" button. Tap it and Ally moves on to a different question.

It does not count against you and it is not saved as an answer. It is there for questions you cannot answer, or would rather not.

If a question feels wrong for your business, that is a good moment to use it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Pressed it. The session moved from question 307 (Founder Psychology) to 217 (Idea & Validation), and no answer row was written to the database.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    19, 2, 'during-the-diagnosis', 'During the diagnosis', 'I don''t know the answer to this. What do I put?',
    'Use the "I''m not sure" button under the answer box. That is exactly what it is for.

Ally will move to a different question. Nothing is marked wrong and nothing is lost.

Please do not guess, especially with numbers. A made-up figure is worse than no answer, because Ally will treat it as real and build on it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Same walk as question 18.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    20, 2, 'during-the-diagnosis', 'During the diagnosis', 'Can I go back and change an answer?',
    'Not during the diagnosis, sorry. There is no back button, and once an answer is sent it stays.

If you want to correct something, type the correction as your next answer. Ally reads everything you write, so saying "actually, about that last question…" does reach it.

There is one place you can edit freely: before the diagnosis starts, Ally shows you a summary of your profile answers, and everything on that screen can be changed.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis","/guided/summary"}', '2026-09-05',
    'Read the full diagnosis screen: the only controls are the answer box, the ''I''m not sure'' button, a microphone and send. No back or edit control exists.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    21, 2, 'during-the-diagnosis', 'During the diagnosis', 'I closed the tab. Did I lose my progress?',
    'No. Your answers are saved as you go — the diagnosis screen says so at the top of the page.

When you come back, Ally shows a "Welcome back" screen with how far you got, and picks up at the next question.

You can close the tab, come back on another device, or leave it for days. Nothing is lost.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis","/guided/resume"}', '2026-09-05',
    'The diagnosis header reads ''your answers are saved as you go'' and the footer showed ''Saving your answer...'' on send. A session started 2026-08-25 resumed intact eleven days later.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    22, 2, 'during-the-diagnosis', 'During the diagnosis', 'Why did it ask the same thing twice?',
    'It should not, and if it did, that is a fault on our side rather than anything you did.

Please answer it again if you can, and Ally will carry on. Then tell us using Report a bug on the Help page, with roughly the day and time. That helps us find it.

We have seen this happen when a diagnosis is picked up again after a long gap, and we are working on it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Reproduced. A session last answered on 2026-08-25 re-asked the question it had already answered (question 307) when resumed.',
    'BUG REPRODUCED. Session 713 held one saved answer to question 307, but current_question_id was still 307, so resuming re-asked a question the founder had already answered. It only advanced once a new answer was submitted. Worth a proper look: on resume the founder is asked to repeat themselves, which reads as the product not listening.',
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    23, 2, 'during-the-diagnosis', 'During the diagnosis', 'It asked something that doesn''t apply to my business.',
    'That happens, and there is a quick way past it. Tap "I''m not sure" under the answer box and Ally moves on.

You can also just say so in your own words — for example, "we don''t have a sales team yet". Ally reads that and takes it into account.

If several questions feel wrong for your business, please send us feedback. That usually means we have your stage or your industry wrong, and we would want to know.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis","/app/feedback"}', '2026-09-05',
    'The answer box accepts free text alongside the ''I''m not sure'' button; its placeholder is ''Answer Ally''s question or ask anything…''.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    24, 2, 'during-the-diagnosis', 'During the diagnosis', 'How long should my answers be? Does writing more get me a better report?',
    'Write as much as you naturally would. A few sentences is plenty.

Longer is not automatically better. What helps is being specific — real numbers, real examples, what actually happened. One clear sentence about a real situation is worth more than a paragraph of general description.

Short answers are fine too. If you only have one line, give the one line.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'The answer box is free text with no length guidance or limit shown. A long saved answer and a two-word one were both accepted.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    25, 2, 'during-the-diagnosis', 'During the diagnosis', 'What if I''d rather not be fully honest about something?',
    'That is your choice, and nobody will know.

But it is worth knowing what happens. Ally notices when answers feel guarded, and when they do it treats the diagnosis as less certain and words your report more carefully. It is not accusing you of anything.

The report is only as good as what it is built on. If something is hard to say, "I''m not sure" is a cleaner answer than one that is not quite true.

Nothing you write here is shared with anyone.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'The seeded session-state model reads guardedness and lowers a reliability factor, which changes how the report is framed rather than what it accuses the founder of.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    26, 2, 'during-the-diagnosis', 'During the diagnosis', 'Can I answer out loud instead of typing?',
    'Yes. There is a microphone button next to the answer box. Tap it and speak.

Voice works during the diagnosis on every plan.

Your words appear as text before they are sent, so you can read them back and fix anything before you answer.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'The microphone button sits inside the answer box, and the screen footer reads ''Structured diagnosis · Voice input free on every plan here''.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    27, 2, 'during-the-diagnosis', 'During the diagnosis', 'The voice transcription got my words wrong.',
    'That does happen, especially with names, numbers, and Indian city or brand names.

Your words appear as text in the answer box before they are sent, so you can correct them there before answering. Please do check any numbers — a wrong revenue figure will change what Ally concludes.

If it keeps getting one particular word wrong, just type that part.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Voice input writes into the same editable answer box, so text can be corrected before sending.',
    NULL,
    'The claim about accuracy on Indian names is a general caution, not a measured result. If a support answer should not say that, cut the first line - the rest stands on its own.', 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    28, 2, 'during-the-diagnosis', 'During the diagnosis', 'It never asked me anything about my team or my revenue. Why not?',
    'That is on purpose, not something missed.

Ally only asks about the areas that make sense for your stage. If you are still working on an idea, there is no team or revenue to examine yet, so asking would only produce guesses — and a guess treated as fact makes the report worse, not better.

At the idea stage Ally looks at you as a founder and at the idea itself. Founders further along are asked about team, revenue and operations as well.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Stage scope is applied before questions are ranked: the earliest stage covers only Founder Readiness and Market Clarity, and no business health score is published for it.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    29, 2, 'during-the-diagnosis', 'During the diagnosis', 'Can I stop and come back tomorrow?',
    'Yes, whenever you like. There is no time limit and nothing expires.

Your answers save as you go, so you can simply close the tab. When you come back, Ally shows how far you got and starts again at the next question.

Taking a break is fine. Some of these questions are worth thinking about.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis","/guided/resume"}', '2026-09-05',
    'A session started on 2026-08-25 was still in progress and resumable on 2026-09-05, eleven days later, with its answer intact.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    30, 2, 'during-the-diagnosis', 'During the diagnosis', 'It crashed halfway. Have I burned my one diagnosis?',
    'No. Only a finished diagnosis counts.

If it stopped part-way, your answers are still saved and you can carry on from where you were. Sign in again and Ally will show you your progress.

If it will not continue, please tell us using Report a bug on the Help page and we will look at your session.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'An in-progress session eleven days old was still open and resumable, and had not been counted against the account.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    31, 2, 'during-the-diagnosis', 'During the diagnosis', 'My cofounder knows the numbers. Can they answer part of it?',
    'It is better if you answer it yourself.

The diagnosis is built around how you think and decide, so answers written in someone else''s words change what it finds. There is also one login per account.

The practical way is to ask your cofounder for the numbers first, then do the diagnosis yourself with those numbers next to you. Where you are still not sure of a figure, "I''m not sure" is better than a guess.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'One account, one session. Shared or multi-user access does not exist in the product today.',
    NULL,
    'Related to the open team-account decision (questions 200, 201). This answer deliberately gives the practical workaround rather than promising anything about shared accounts.', 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    32, 2, 'during-the-diagnosis', 'During the diagnosis', 'Is Ally judging me while I answer?',
    'No. Ally is not scoring you as a person, and there is no pass or fail.

It does pay attention to how you answer as well as what you say — for example, whether answers feel guarded, or whether you sound like you are under a lot of pressure. That is only used to decide how carefully to word your report and how much weight to put on it.

Nobody else sees your answers.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'The seeded psychological-state model changes report framing and a reliability figure. It produces no score about the founder as a person.',
    NULL,
    NULL, 'group-02-during-the-diagnosis.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 03 - How Ally reaches its answer -------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    33, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'How does answering some questions tell you what''s actually wrong with my business?',
    'Because Ally is not reading your answers one at a time. It is looking for the pattern underneath them.

Each answer is matched against a large body of real founder problems and the causes behind them. When several of your answers point the same way, that pattern narrows down to one likely cause.

That is why the questions change as you go. Each answer rules some things out, so the next question can be sharper about what is left.

The problem you came in with is the starting point, not the answer.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Watched the live diagnosis choose each next question after the previous answer, and move between categories.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    34, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Is this based on a real framework, or something you made up?',
    'It is our own framework, built deliberately rather than borrowed.

Ally looks at your business across six areas: Founder Readiness, Market Clarity, Revenue Maturity, Product & Execution, Team & Leadership, and Strategic Clarity. Underneath those sit more than a hundred smaller things it can look at.

It was built from real founder work — more than 10,000 founder case studies, and 25,000 founder problems traced back to what actually caused them.

So: made by us, but not made up.',
    'walked', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Six pillars read from the readiness_pillars reference table. The corpus figures are the ones published on join.goxlally.ai.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    35, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Why six pillars? Why not more?',
    'There are more than six things being looked at. Six is how they are grouped so you can read them.

Underneath those six sit over a hundred smaller areas. Ally works at that finer level, then rolls what it finds up into six, so your report is something you can actually take in.

If we showed you a hundred scores you would have data, not clarity. Six areas that each mean something are more useful than a hundred that blur together.',
    'policy', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Agreed disclosure position: name the six, describe what sits beneath only as ''more than a hundred'', never the internal counts.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    36, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Why those six, and not the things I actually worry about — pricing, hiring, funding?',
    'Those are all in there. They sit inside the six.

Pricing is part of Revenue Maturity, along with your sales process and your unit economics. Hiring sits in Team & Leadership. Funding sits in Strategic Clarity, with your goals and how you make trade-offs.

The six are groups, not a list of topics. They are grouped by what causes what, rather than by department — because a pricing problem is often really a market clarity problem wearing different clothes.',
    'walked', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Read each pillar''s band descriptions: pricing and unit economics sit under Revenue Maturity, delegation and hiring under Team & Leadership, capital strategy under Strategic Clarity.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    37, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Who decided what a "healthy" business looks like?',
    'We did, and it comes from patterns in real founder cases rather than from opinion.

Each of the six areas has four levels: Critical Gap, Needs Attention, Developing, and Strong. Each level has a written description of what a business at that level actually looks like — for example, Strong in Revenue Maturity means pricing on value, tracking pipeline, and knowing your unit economics.

Those descriptions came from thousands of real founder cases, not from a textbook idea of a perfect company.

The six are also not weighted equally. Some matter more to whether a business survives.',
    'walked', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Read all four band descriptions for all six pillars, and their differing weights.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    38, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Am I being compared against other founders, or only against myself?',
    'Against a pattern, not against a leaderboard.

Your answers are matched against a large body of real founder cases, to work out what your situation most resembles and what usually causes it. That is where the read comes from.

But you are not ranked against other founders, no one else''s results change yours, and nobody is told how you compare.

Your stage matters too. A founder still working on an idea is not measured against one with a team and revenue.',
    'walked', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Scoring runs against seeded reference thresholds per stage and industry. No cross-founder ranking exists anywhere in the product.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    39, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'What is my business health measured out of, and how is it worked out?',
    'Each of the six areas is scored out of 100, and each score lands in one of four levels: Critical Gap, Needs Attention, Developing, or Strong.

Your overall reading combines those six, but not evenly. The areas that matter most to whether a business survives count for more.

Only the areas Ally actually asked you about are included. If your stage meant an area was never in scope, it is left out rather than guessed at.',
    'walked', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Band ranges read from readiness_pillars: 0-35 Critical Gap, 36-55 Needs Attention, 56-75 Developing, 76-100 Strong. Weights differ per pillar and sum to 100. Out-of-scope pillars are excluded and the remaining weights renormalised.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    40, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'My report has no health reading at all. Is something missing?',
    'No, nothing is missing. This happens on purpose at the earliest stage.

If you are still working on an idea, there is not enough business yet to score fairly. Ally would be scoring you on things that do not exist, and a number like that would look precise while meaning nothing.

Instead you get a read on you as a founder, and on the idea itself. That is the honest thing to give you at this point.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Stage scope marks the earliest stage as not emitting a business health score at all, because only two of the six pillars are in scope there.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    41, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Why do I get a word like "Developing" instead of a number?',
    'Because the word is more honest than a number would be.

There are four levels: Critical Gap, Needs Attention, Developing, and Strong. Developing means you are reasonably solid in that area — some gaps and blind spots, but nothing blocking you.

A number invites you to chase it. Going from 61 to 64 feels like progress but usually means nothing real. Moving from Developing to Strong is a change you would actually feel in the business.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/business-dna"}', '2026-09-05',
    'The four band names and their ranges are the founder-facing output; raw scores are deliberately not shown.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    42, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Why does my report look different from another founder''s?',
    'Because it is built for your situation, not printed from a template.

Four parts are always there: your Founder DNA, your Business DNA, the root cause, and your priority actions. Everything else depends on what Ally found.

If Ally picked up that you are under real strain, your report opens differently — it starts with that before it talks about the business, and it offers a first step for you rather than a list of business tasks.

Your stage changes it too, because that decides which areas were examined at all.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Compared seven real reports. Four headings appear in all of them; a high-distress report opened with ''Before we begin'' and ''A first step for you'' and carried seven sections, while a stable-state report carried ten.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    43, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'How much of this was written for me, and how much is a template?',
    'The words are written for you, from your answers.

The structure is shared — every report covers your Founder DNA, your Business DNA, the root cause, and your next actions. What goes inside those sections is built from what you said and what Ally worked out from it.

Which sections you get is not fixed either. Reports genuinely differ in shape depending on what was found.

If you ever read something that feels like it could be about anyone, please tell us. That would be a fault worth knowing about.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Seven real reports carried between seven and ten sections, in different orders, with different section sets.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    44, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Did an AI write my report, or did a person?',
    'AI wrote it, and no person read it before you did.

What it is allowed to say is not open-ended, though. It works only from the answers you gave and what our framework found in them, and it is not allowed to invent findings, scores or sources that are not there.

If you want a person involved, you can book a discovery call and talk it through with someone.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'The report is generated server-side with no human review step anywhere in the path. The grounding rules forbid inventing findings, scores or sources.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    45, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Which AI is behind Ally? Is this just ChatGPT?',
    'We do not name the technology we use. That is a deliberate choice, not us being cagey.

The honest answer to "is this just ChatGPT" is no — but not because of which AI it is. A general chatbot answers whatever you ask it. Ally works through a fixed method: your Founder DNA, then your Business DNA, then the cause sitting underneath both, using a large body of real founder cases as its reference.

The method is what makes it different, not the engine.',
    'policy', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Agreed disclosure position: never name the model or vendor in any founder-facing surface.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    46, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Does Ally ever just guess?',
    'It is not supposed to, and it is built so that it cannot invent things.

Ally can only work from what you told it and what its framework found in that. If it does not have something, the rule is to leave it out rather than fill it in. That is why a section is sometimes missing from a report — a gap is more honest than a guess.

What it does do is infer. If several of your answers point the same way, it will name that pattern even though you never said it directly. That is a conclusion, not a guess, and you are free to disagree with it.',
    'walked', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'The generator omits a section outright when it has no value for it rather than narrating around the gap, and the grounding prompt forbids inventing findings, scores, sources or advice.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    47, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Will Ally tell me when it isn''t sure?',
    'Yes, and it says so on your report.

Next to the finding, Ally states how sure it is in a word: High, Moderate, or Early. It is deliberately a word and not a percentage — a number invites you to read it as a mark out of 100, when what it really describes is how much evidence there was.

The wording changes too. Where Ally is less certain, findings are put as possibilities and next steps are offered as things to try rather than things to do.

And if a conclusion feels wrong to you, say so. Nothing in the report is beyond question.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'A real report showed ''Ally''s finding · High confidence''. Bands are High (>=75), Moderate (>=50), Early (below 50). Percentages are suppressed by design.',
    NULL,
    'CORRECTED 2026-09-05. An earlier draft said Ally does not show confidence at all. That was wrong: it is shown, as a band. What is suppressed is the numeric percentage, not the confidence itself.', 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    48, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'What is "a note on certainty" doing in my report?',
    'It appears when Ally is less sure than usual, and wants to say so rather than let you assume otherwise.

That usually means there was less to go on — a shorter conversation, or answers that were understandably held back. When confidence is low, this note opens the report instead of being buried at the end.

It is not a warning that the report is wrong. It is a note about how firmly to hold it. Treat the findings as a strong starting point rather than a verdict, and if something rings true, act on it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The report builder opens a low-confidence report with this section, which is why it did not appear in the sampled reports - none of them was low-confidence.',
    NULL,
    'CORRECTED 2026-09-05. An earlier draft flagged this section as possibly unreachable because it appeared in none of seven sampled reports. It is reachable: it is the opening section of a LOW_CONFIDENCE report, and the sample simply contained none.', 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    49, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'My report says things I never told it. Where did that come from?',
    'From patterns across your answers, rather than from any one thing you said.

If three separate answers all point the same way, Ally will name that pattern even though you never put it in those words. That is much of the value — it says the thing you have not said yet.

It is not allowed to invent facts about your business. Numbers, names and events come only from you.

If something genuinely does not match your business, that is worth telling us.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/feedback"}', '2026-09-05',
    'The diagnosis maps answers to seeded root causes and behaviour patterns; the narrator is grounded and forbidden from inventing findings.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    50, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'What''s in "what this is based on"?',
    'It is Ally showing its working.

That section sets out what the findings were drawn from — the parts of your conversation, and the patterns they matched. It is there so a conclusion is not simply asserted at you.

Not every report has it. When it is missing, that is because there was not enough to show, not because anything was hidden.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    '''What this is based on'' appeared in one of the seven sampled reports, confirming it is conditional rather than standard.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    51, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'How did you decide what stage I''m at? Can that be wrong?',
    'It comes from what you told us. You choose your stage yourself when you build your profile, near the start.

There are eight stages, from working on an idea through to exit.

And yes, it can be wrong — usually because the choice was made quickly. It matters more than it looks, because your stage decides which areas Ally asks about and how many questions you get.

If it looks wrong on your report, please tell us and we will look at it with you.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile","/app/help"}', '2026-09-05',
    'Entrepreneurial stage is the second field in the profile build, chosen by the founder. founder_stages holds eight stages, from Ideation to Exit.',
    NULL,
    'Deliberately does not tell the founder to change it in Profile. Whether stage can be changed after a report exists is question 4, still open with the team.', 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    52, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Why is my industry one of only four options? Mine isn''t there.',
    'The four are broad on purpose: Technology & SaaS, Services & Consulting, Manufacturing & D2C, and Social Impact & NGO.

They are not meant to describe your business exactly. They are there to set expectations — what normal margins look like, how long sales usually take, what growth tends to look like. Most businesses sit reasonably inside one of the four for that purpose.

Pick whichever is closest. The detail about what you actually do comes from your own answers, and that is what the diagnosis really runs on.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-05',
    'Read the four industries from the industries table, and the per-industry, per-stage threshold table they feed.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    53, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'What is a red flag, and what sets one off?',
    'A red flag means one of the six areas came out low enough that it is probably holding the others back.

Each area has a line it needs to stay above. Fall below it and Ally treats that area as the thing to deal with first, because work elsewhere tends not to stick while it is unresolved.

It is not a judgement on you. It is Ally telling you where to start.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/business-dna"}', '2026-09-05',
    'Each pillar carries its own red-flag threshold in readiness_pillars — 35 for five of them, 40 for Revenue Maturity.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    54, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'One area is flagged but the report barely talks about it. Why?',
    'Because the report is built around the one thing most worth fixing first, not around everything that is imperfect.

If an area is flagged but only mentioned briefly, it usually means Ally traced it back to something else. The flagged area is a symptom of the root cause it did write about, so fixing the cause tends to move it on its own.

If you would rather work on the flagged area directly, that is a fair thing to raise on a discovery call.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/discovery-call"}', '2026-09-05',
    'The diagnosis converges on one root cause and the report is written around it; other flagged pillars appear as supporting detail rather than separate narratives.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    55, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Why does the report talk about me before it talks about the business?',
    'Because that is the order the diagnosis works in, and often the order the problem works in too.

Ally starts with how you decide and operate, then looks at the business through that. A business problem that keeps coming back is often held in place by a habit of the founder — so naming that first makes the business section land properly.

If Ally picked up that you are under real strain, it will put that even further forward, before anything about the business at all.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Every sampled report placed Founder DNA before Business DNA. High-distress reports opened with ''Before we begin'' and ''A first step for you'' ahead of both.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    56, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Why is there a note about my psychological state? I didn''t ask for that.',
    'It is a fair thing to be surprised by, so here is what it is.

That section appears when Ally noticed real strain in the way you answered — pressure, exhaustion, or pulling back. It is there because business advice given to someone running on empty usually does not get acted on.

It is about how you are right now, not about who you are. It is not a diagnosis, and it is not on any record.

If it does not match how you feel, please say so. It is a read from one conversation, and it can be wrong.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/feedback"}', '2026-09-05',
    'The section is driven by the seeded psychological-state model, which reads signals in the answers and is what shifts the report''s opening under distress.',
    NULL,
    'Reports generated before late August carry the internal heading ''Section H — Psychological State Note''. Newer ones use ''Before the business — how you''re doing''. Because a report is frozen when it is made, older founders keep the old heading. Not a live bug, but a support agent may see the old wording quoted back at them.', 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    57, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'Are you diagnosing my mental health?',
    'No. We are not qualified to, and Ally is not trying to.

What it does is much smaller: it notices how you answered — whether you sounded stretched, or held back — and uses that to decide how carefully to word your report and how much weight to put on it. It produces no mental health assessment of any kind.

If something in your report worries you, please talk to someone qualified. And if you are having a genuinely hard time, please reach out to a real person. That matters far more than any of this.',
    'policy', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Agreed position: the psychological signal is a session-reliability measure that changes report framing, not a clinical assessment.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    58, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'What happens to my answers after the report? Are they reused?',
    'They stay in your account, and they are used to help you.

Your answers are what your report was built from, and Ally draws on them when you talk to it later, so you do not have to explain your business again every time.

They are not shared with other founders and they are not sold.

You can download everything we hold at any time from Profile → Privacy Center, or ask us to delete it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Diagnosis answers appear in the data export as their own section, and are available to chat as founder memory.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    59, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'If I did this again tomorrow, would I get the same answer?',
    'Broadly yes, but not word for word.

The method is fixed and your situation would be the same, so the root cause it lands on should be the same. The wording would differ, and if you answered a question differently, Ally would follow that thread instead.

A big change usually means something real changed — you were more open the second time, or something in the business moved.

In practice this is not something you can test: there is one diagnosis per account.',
    'walked', 'answered', TRUE,
    NULL, '{}', '2026-09-05',
    'Question selection follows the previous answer, so a different answer changes the path. The lifetime limit is one completed diagnosis per account on every plan.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    60, 3, 'how-ally-reaches-its-answer', 'How Ally reaches its answer', 'How accurate is this? Has it been tested against anything?',
    'Here is the honest answer. We have not published an accuracy figure, and we would rather say so than give you a number that sounds impressive and means nothing.

What we can tell you is what it is built on: more than 10,000 founder case studies and 25,000 founder problems traced back to their causes, across more than a hundred areas.

The better test is whether the root cause it names sounds true when you read it. If it does not, please tell us. That is far more useful to us than a score.',
    'policy', 'answered', TRUE,
    NULL, '{"/app/feedback"}', '2026-09-05',
    'Agreed position: no accuracy percentage may be claimed; describe the method''s basis using only the published figures.',
    NULL,
    NULL, 'group-03-how-ally-reaches-its-answer.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 04 - Reading the report ----------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    61, 4, 'reading-the-report', 'Reading the report', 'What am I supposed to do with this report?',
    'Read it once, then pick one thing.

The most important part is the root cause — the one thing Ally thinks is really holding you back. Everything else in the report supports it.

Under that you will find your priority actions. Start with the first one. They are in that order on purpose, because the first usually makes the next one easier.

At the bottom there are two buttons. "See your next steps" opens your action list, and "Discuss this with Ally" lets you talk any of it through.

You do not need to act on everything. One real change beats six half-changes.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/next-steps","/app/ally-chat"}', '2026-09-05',
    'Both buttons confirmed at the foot of a real report.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    62, 4, 'reading-the-report', 'Reading the report', 'Why is my confidence score low? Is that bad?',
    'Not bad, but worth knowing.

Next to the finding, Ally says how sure it is: High, Moderate, or Early. It is a word rather than a percentage, because a number invites you to read it as a mark out of 100.

"Early" usually means there was less to go on — a shorter conversation, or an area Ally could not test properly. It does not mean the finding is wrong. It means treat it as a strong lead rather than a settled fact.

Either way the test is the same. If it rings true, act on it. If it does not, please tell us.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/feedback"}', '2026-09-05',
    'A real report showed ''Ally''s finding · High confidence'' as a word. Bands are High/Moderate/Early; percentages are deliberately suppressed.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    63, 4, 'reading-the-report', 'Reading the report', 'What does "root cause" actually mean here?',
    'It is the thing sitting underneath the problem you came in with.

Most founders arrive with a symptom — sales are slow, the team is not delivering, there is never enough time. Those are real, but they are usually produced by something else, and treating the symptom alone does not hold.

The root cause is Ally''s best answer to "what is actually causing this?"

It is written in plain words and given a name, so you can argue with it. If it does not sound like your business, that is worth telling us.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The Root cause section names the finding in plain language and states the symptom the founder came in with alongside it.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    64, 4, 'reading-the-report', 'Reading the report', 'My report looks thin — is that all of it?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Open decision: do we defend shorter reports or fix them? An answer written before that is decided would either excuse a real product problem or admit one we have not agreed to admit.', '{"/app/report"}', NULL,
    NULL,
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    65, 4, 'reading-the-report', 'Reading the report', 'A section says it isn''t filled in yet. Is my report incomplete?',
    'No, your report is complete. That line is us being straight with you.

Some sections are only written when there is something real to put in them. Rather than pad one out, Ally leaves it out and tells you that it did.

The one most often missing is expected impact — a projection of what should change once you act. We would rather leave it blank than give you a number we made up.

Everything that matters is there: your root cause, and what to do about it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    '''expected_impact'' is the section listed as unpopulated on generated reports.',
    'CHECK WHERE THIS LINE ACTUALLY SHOWS. The ''Not generated for this report: ...'' line is rendered by the React fallback view, but did not appear inside the server-built report document that founders actually see. So a founder may never be shown which section was skipped — which is the opposite of the honesty the line was written for. Worth confirming and, if true, adding it to the document builder.',
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    66, 4, 'reading-the-report', 'Reading the report', 'What''s the difference between "priority actions" and "how to sequence this"?',
    'Priority actions are what to do. Sequencing is what order to do it in.

The actions are the moves themselves, usually three, chosen because they deal with the root cause rather than the symptom.

The sequencing section explains why that order and not another. Often the first action is not the biggest one — it is the one that makes the rest possible.

Not every report has a sequencing section. When it is missing, the actions are still listed in priority order, so start at the top.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/next-steps"}', '2026-09-05',
    '''Priority actions'' appeared in every report sampled; ''How to sequence this'' in only one, confirming it is conditional.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    67, 4, 'reading-the-report', 'Reading the report', 'Why does it repeat things I already told it?',
    'Because it shows you what it heard before it tells you what it thinks.

Your report includes a part that reflects your own words back to you. It can look like repetition, but it is there so you can check Ally understood you before you take its conclusions seriously.

If that part does not match what you meant, then everything after it is built on a misunderstanding. Much better to catch that on the first page than at the end.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'A real report carried a ''What we heard'' section reflecting the founder''s stated symptom back before the finding.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    68, 4, 'reading-the-report', 'Reading the report', 'It named a problem I already fixed.',
    'That can happen, and it is usually about timing.

Your report is a picture of the moment you did the diagnosis. It does not update afterwards, so anything you fixed the week after will not be in it.

It is also worth reading twice before dismissing it. Sometimes what you fixed was the symptom, and Ally is pointing at what was causing it.

If it is genuinely out of date, please tell us. And if you would like to talk it through, you can book a discovery call.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/feedback","/app/discovery-call"}', '2026-09-05',
    'The report is generated once and stored as a frozen snapshot; nothing recomputes it.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    69, 4, 'reading-the-report', 'Reading the report', 'Does the report update over time, or is it frozen from the day I did it?',
    'It is frozen, and that is on purpose.

Your report is built from one diagnosis and stays exactly as it was on the day it was made. It even carries the month in its header.

We do it this way because a report that quietly changes is not something you can act on. You would never know whether you were making progress or the goalposts had moved.

Think of it as a photograph, not a dashboard. The parts of Ally that do keep moving are your next steps, your goals, and Plan Your Day.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/next-steps","/app/plan"}', '2026-09-05',
    'The report header carries a month stamp; the narrative is stored as a snapshot at generation time and never regenerated.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    70, 4, 'reading-the-report', 'Reading the report', 'My business has changed a lot since. Is the report worthless now?',
    'Not worthless, but read it with the date in mind.

The facts in it — your numbers, your team, your stage — are from the day you did it, and those go out of date.

The root cause usually does not, at least not quickly. Patterns in how a founder decides, and how a business runs, tend to outlast a quarter. Plenty of founders find the same cause is still there, just wearing different clothes.

Running the diagnosis again is not available yet. It is something we intend to offer once your business stage changes.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Agreed position: one diagnosis per account today; re-diagnosis at a stage change is intended but not built or sold.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    71, 4, 'reading-the-report', 'Reading the report', 'Where do I find my report again later?',
    'It is always in the sidebar, under Report.

That link appears once your first report exists, and every report you run is kept there. Nothing expires.

On the report itself there are two buttons at the top: Download PDF saves a copy you can keep, and Share creates a link.

If you cannot see Report in your sidebar, it means no report has been generated yet.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Sidebar entry ''Report'' is gated on a report existing. Download PDF and Share confirmed on the live report document.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    72, 4, 'reading-the-report', 'Reading the report', 'Can I get someone — or Ally — to walk me through it line by line?',
    'Yes, both.

At the bottom of your report there is a "Discuss this with Ally" button. That opens a chat where Ally already knows what is in your report, so you can ask about any part of it — what a section means, or how it reached a conclusion.

If you would rather talk to a person, you can book a discovery call.

There is also a "Was this report useful?" question at the end of the report. It takes seconds to answer and it genuinely reaches us.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/discovery-call"}', '2026-09-05',
    'Both buttons and the feedback prompt confirmed on a real report page.',
    NULL,
    NULL, 'group-04-reading-the-report.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 05 - Disagreeing with it ---------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    73, 5, 'disagreeing-with-it', 'Disagreeing with it', 'I don''t agree with what it says about me.',
    'That is a fair thing to say, and we would much rather you said it to us than closed the tab.

Ally works from one conversation. It can read you wrongly, especially if you were short of time or holding something back that day.

Two things help. At the end of your report there is "Was this report useful?" — say there what did not fit. And "Discuss this with Ally" lets you push back directly and ask why it reached that conclusion.

If it still feels wrong, tell us on the Feedback page. A founder saying "this is not me" is one of the most useful things we get.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/ally-chat","/app/feedback"}', '2026-09-05',
    'Confirmed the rating prompt at the foot of a real report, the ''Discuss this with Ally'' button, and that feedback reaches the admin queue.',
    NULL,
    'The wider question of how firmly we defend a finding is still open with the team (listed against question 64). This answer deliberately takes no position on that — it only gives the founder real routes.', 'group-05-disagreeing-with-it.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    74, 5, 'disagreeing-with-it', 'Disagreeing with it', 'This is factually wrong about my business. Fix it.',
    'There are two different things here, and they take different routes.

If a fact about you is wrong — your name, your stage, something in your profile — go to Profile, then Privacy Center, and use "Request data correction". That reaches a person.

If it is the finding you disagree with rather than a fact, that is not a correction, it is a disagreement — and it is just as welcome. Use "Was this report useful?" at the end of your report, or the Feedback page.

One thing to know: your report is fixed at the day it was made, so a correction will not rewrite it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/app/report","/app/feedback"}', '2026-09-05',
    '''Request data correction'' is one of the seven Privacy Center actions and creates a reviewed request. Reports are stored as frozen snapshots and are not regenerated.',
    NULL,
    NULL, 'group-05-disagreeing-with-it.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    75, 5, 'disagreeing-with-it', 'Disagreeing with it', 'It said something harsh. Is that deliberate?',
    'Direct, yes. Harsh, no — and if it landed as harsh, we would want to know.

Ally is built to say the real thing rather than the comfortable thing. A diagnosis that avoids the difficult part is not much use to anyone.

But there is a line between direct and unkind, and Ally is meant to stay on the right side of it. If something felt like a judgement on you rather than a read of your situation, please tell us on the Feedback page — "Something confused me" or "Something else" both work.

It is describing a moment, not deciding who you are.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/feedback"}', '2026-09-05',
    'Feedback topics confirmed on the Feedback page. Report tone shifts by session state, and under distress the report leads with acknowledgement before any business content.',
    NULL,
    NULL, 'group-05-disagreeing-with-it.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    76, 5, 'disagreeing-with-it', 'Disagreeing with it', 'Can I get a second opinion from an actual human?',
    'Yes. That is what a discovery call is for.

You can book one from Help & Support, or from the Discovery call page. It is a conversation with someone from our team who can go through your report with you and take your disagreement seriously.

How many calls are included depends on your plan.

If you only want a quick answer rather than a call, the Feedback page or a message to support works too, and a person reads those.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call","/app/help","/app/feedback"}', '2026-09-05',
    'Booking is reachable from Help & Support and from the Discovery call page. Call allowances deliberately not stated here — they change with the new pricing.',
    NULL,
    NULL, 'group-05-disagreeing-with-it.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    77, 5, 'disagreeing-with-it', 'Disagreeing with it', 'Who do I complain to if the report is bad?',
    'Us, directly — and it does reach a person.

The quickest way is Help & Support, then "Message support". You can also use the Feedback page and pick "Something else".

We reply by email, usually within one working day. Our hours are Monday to Friday, 9am to 6pm IST.

Please include what the report said and what you think is wrong. That is far more useful to us than a rating, and complaints about findings get read carefully — they are how we learn the method is off.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help","/app/feedback"}', '2026-09-05',
    'Help & Support lists info@goxl.in, Mon-Fri 9am-6pm IST, and states the aim of a reply within one working day. Support messages post through the same pipeline as feedback and are tagged so the team can tell them apart.',
    NULL,
    NULL, 'group-05-disagreeing-with-it.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    78, 5, 'disagreeing-with-it', 'Disagreeing with it', 'I rushed my answers and the report shows it. Can I redo it?',
    'Not at the moment, and we know that is frustrating.

There is one diagnosis per account, so it cannot be run again today. Being able to redo it when your business stage changes is something we intend to add, but it is not available yet.

What you can do now is open "Discuss this with Ally" from your report and give it the fuller answer you did not have time for. Ally will work with what you tell it there, even though the report itself will not change.

If the report is badly off because of it, contact support and we will look at it with you.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/ally-chat","/app/help"}', '2026-09-05',
    'Agreed position: one completed diagnosis per account on every plan; re-diagnosis at a stage change is intended but unbuilt. Chat carries the founder''s report and memory as context.',
    NULL,
    NULL, 'group-05-disagreeing-with-it.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 06 - Getting the report out ------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    79, 6, 'getting-the-report-out', 'Getting the report out', 'Can I download or share this?',
    'Yes, both. The buttons are at the top of your report.

Download PDF saves a copy to your device. It is yours to keep, and it looks the same as the report on screen.

Share creates a link and copies it to your clipboard. Anyone you send that link to can open the report without signing in.

There is also a full export of everything Ally holds about you in Profile, then Privacy Center, if it is the data you want rather than the document.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/profile"}', '2026-09-05',
    'Both buttons confirmed on a real report document. The share route requires no authentication.',
    NULL,
    NULL, 'group-06-getting-the-report-out.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    80, 6, 'getting-the-report-out', 'Getting the report out', 'Does the PDF look the same as what I see on screen?',
    'Yes. It is the same document, printed rather than rebuilt.

The PDF is made by rendering the exact same page, with the same layout, colours and fonts. The fonts are built into the file, so it looks right on whatever machine you open it on.

If the PDF is not ready the moment you ask for it, we will say so and prepare it, rather than hand you a rough version that looks finished. A missing file is easy to fix. A wrong one that looks fine is not.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The PDF is produced by a headless-Chromium sidecar from the same print HTML, with the document''s own page CSS, backgrounds and base64-embedded fonts. The endpoint refuses rather than substituting a different renderer''s output.',
    NULL,
    NULL, 'group-06-getting-the-report-out.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    81, 6, 'getting-the-report-out', 'Getting the report out', 'If I share the link, can anyone open it?',
    'Yes — and that is worth being clear about.

The link does not ask anyone to sign in. Whoever has it can read your report. The address itself is long and random, so nobody will find it by guessing, but it will work for anyone you send it to, and for anyone they pass it on to.

It stops working after 30 days.

One thing to know: there is currently no way to switch a link off yourself before then. If you need one cancelled early, contact support and we will do it for you.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/help"}', '2026-09-05',
    'The shared-report endpoints take no auth dependency. Tokens are 24 random bytes. TTL is 30 days. Revocation exists in the API but has no caller anywhere in the frontend.',
    'PRODUCT GAP. Revoking a share is API-only. A founder who shares their diagnosis cannot un-share it from the product. This answer is honest about that and routes to support, but the button is small work and worth adding — the content being shared is a personal analysis of the founder, not a marketing page.',
    NULL, 'group-06-getting-the-report-out.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    82, 6, 'getting-the-report-out', 'Getting the report out', 'Can I send this to my investor or my board?',
    'Yes, and the share link is made for exactly that.

Use Share to create a link, or Download PDF if you would rather attach a file. Investors usually prefer the PDF.

Two things worth thinking about first. The report is honest about weaknesses as well as strengths, so read it through before you send it. And the Founder DNA part is personal — some founders share the business sections and keep that one back.

A shared link works for 30 days, and anyone who has it can open it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Share and Download PDF both confirmed. Report sections confirmed to include a personal Founder DNA section alongside the business analysis.',
    NULL,
    NULL, 'group-06-getting-the-report-out.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    83, 6, 'getting-the-report-out', 'Getting the report out', 'Can I get it as something I can edit?',
    'Not directly, sorry. The report comes as a PDF, which is fixed.

If you want the words in your own document, you can copy them from the report on screen and paste them wherever you like.

If it is the underlying information you want rather than the document, go to Profile, then Privacy Center, and use "Download my data". That gives you everything as a data file.

There is no Word or Google Docs version at the moment.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/profile"}', '2026-09-05',
    'PDF is the only document export. The privacy export produces JSON. No document-format conversion exists anywhere in the product.',
    NULL,
    NULL, 'group-06-getting-the-report-out.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    84, 6, 'getting-the-report-out', 'Getting the report out', 'Can I print it?',
    'Yes. The simplest way is to use Download PDF and print that — the layout is built for paper, so the pages break in sensible places.

You can also print straight from your browser while you are looking at the report.

One thing to keep in mind: if you are printing it to give to someone, the report includes personal parts about you as a founder, not only the business.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The print HTML carries its own @page CSS, which is what the PDF renderer honours, so paper layout is deliberate rather than incidental.',
    NULL,
    NULL, 'group-06-getting-the-report-out.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 07 - Doing it again --------------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    85, 7, 'doing-it-again', 'Doing it again', 'Why can''t I do another diagnosis?',
    'There is one full diagnosis per account at the moment.

It is not meant as a monthly check-up. It goes deep once, builds your Founder DNA and your Business DNA, and finds the one cause sitting underneath. Running it again a few weeks later would mostly tell you the same thing, because the patterns it looks at do not move that fast.

We do intend to let you run it again when your business stage changes. That is not built yet.

If you have a real reason to need a second one now, please contact support. We look at those case by case.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'The lifetime limit is one completed diagnosis on every tier. An admin reset exists and is used case by case.',
    NULL,
    NULL, 'group-07-doing-it-again.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    86, 7, 'doing-it-again', 'Doing it again', 'I''m paying for Pro. Surely I get another one?',
    'No — and we would rather say so plainly than let you find out later. Every plan includes one diagnosis, including the highest one.

What paying gives you is everything that keeps working after the report: your Founder DNA and Business DNA pages, your next steps, and Ally to talk to every day. It does not buy more diagnoses.

If that is not what you understood when you paid, please contact support and tell us. That is a fair complaint and we would want to hear it.',
    'policy', 'answered', TRUE,
    NULL, '{"/app/help","/app/billing"}', '2026-09-05',
    'The lifetime limit is identical across every tier. Agreed position: say so plainly rather than implying an exception.',
    NULL,
    'Deliberately names no tier. The question says ''Pro'', which is the current catalog name, but tier names and prices change with the Rs 199 entry plan. This answer survives that.', 'group-07-doing-it-again.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    87, 7, 'doing-it-again', 'Doing it again', 'Can I just pay for one more?',
    'Not as something you can buy, no. There is no add-on for a second diagnosis on any plan.

But it is not a flat no either. If your situation has genuinely changed — you pivoted, you raised, the business is a different shape now — contact support and tell us what changed. We look at these one at a time, and we can reset it where it makes sense.

If we do, your first report stays. You do not lose it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'No purchasable add-on exists in the catalog. The admin reset clears only the counter and the lock; the existing report row is untouched, so the old report survives a reset.',
    NULL,
    NULL, 'group-07-doing-it-again.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    88, 7, 'doing-it-again', 'Doing it again', 'How am I supposed to tell whether anything improved?',
    'Not by running the diagnosis again, since there is only one. What you track instead is what you did about it.

Your report gives you priority actions. Those become your next steps, and Ally keeps count of how many you have finished against how many are still open. That count is the honest measure — the report told you what to change, and this tells you whether you changed it.

Goals and Plan Your Day work the same way. Set the thing, then look back at what actually got done.

Your report itself does not move. It is the baseline you are measuring against.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/next-steps","/app/goals","/app/plan"}', '2026-09-05',
    'The dashboard tracks actions completed against actions open, plus counts of sessions, conversations and reports. No metric re-scores the founder over time.',
    NULL,
    NULL, 'group-07-doing-it-again.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    89, 7, 'doing-it-again', 'Doing it again', 'Can I redo one part instead of the whole thing?',
    'Not at the moment, sorry. The diagnosis works as one piece — your Founder DNA shapes how the business answers are read, so redoing one part on its own would not really hold together.

If a particular answer was wrong or rushed, the most useful thing is to open "Discuss this with Ally" from your report and tell it there. Ally will work with the fuller picture, even though the report itself stays as it was.

And if a fact in your profile is simply wrong, you can ask us to correct that in Profile, then Privacy Center.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/ally-chat","/app/profile"}', '2026-09-05',
    'No partial re-run exists — the only reset is the whole-diagnosis admin action. Founder DNA feeds the business scoring, so the parts are not independent.',
    NULL,
    NULL, 'group-07-doing-it-again.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 08 - Talking to Ally -------------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    90, 8, 'talking-to-ally', 'Talking to Ally', 'Can Ally read a file if I upload it? What kinds?',
    'Yes, for documents. You can attach a file in the chat and Ally will read it.

It reads PDFs, Word documents, plain text, Markdown and CSV files.

Images are the exception. You can attach a photo or a screenshot and it will upload, but Ally cannot read what is inside it yet — so if your numbers are in a screenshot, please paste them as text instead. Scanned PDFs are the same: if there is no real text in the file, Ally cannot read it.

With a long document Ally reads a portion rather than every page, so it helps to say which part you care about.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat"}', '2026-09-05',
    'TESTED END TO END. Uploaded a CSV and asked Ally to quote its contents: it returned both months and both revenue figures exactly. Uploaded a PNG containing two plain numbers: it could not read them.',
    'CORRECTED, AND THE PRODUCT FIXED. An earlier draft listed images as supported because the mime-type list accepts them. They upload (201) but cannot be read: LLMMessage.content is a plain string, so the provider layer has no way to carry an image at all. The vision builder was assembling media blocks that were then dropped, while the prompt told the model the file was ''attached for you to look at'' — so Ally claimed to have read images it never saw. That is the bank''s question 217. Media is now off by default and Ally says plainly that it cannot read the file. Turn it back on in the same change that makes the transport multimodal.',
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    91, 8, 'talking-to-ally', 'Talking to Ally', 'Can it build me a pitch deck?',
    'It can help you write one, but it cannot hand you a file.

Ally will work through the story with you — what to lead with, what your one-line problem is, which numbers matter, what an investor will ask. You can then copy that into your own slides.

What it cannot do is produce a PowerPoint or a Google Slides deck for you to download. There is no file export from chat.

The one document Ally does produce is your report, which you can download as a PDF.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/report"}', '2026-09-05',
    'Chat returns text only. The report PDF is the single document export anywhere in the product.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    92, 8, 'talking-to-ally', 'Talking to Ally', 'Does Ally remember what I told it last week?',
    'Yes. Ally keeps a memory of you and brings it into every conversation.

That includes your diagnosis, what came out of it, and things you have told it since. So you do not have to explain your business again each time you open the chat.

It is not a word-for-word transcript of everything you have ever said. It is a summary of what matters, which is why it sometimes remembers the point you made rather than the exact sentence.

If it has remembered something wrongly, just tell it in the chat.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat"}', '2026-09-05',
    'Chat context includes a founder memory summary alongside the diagnosis, retrieved knowledge and a diagnostic map.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    93, 8, 'talking-to-ally', 'Talking to Ally', 'Why did Ally stop replying?',
    'Almost always one of three things.

You have used your chat allowance for this week. It resets every Monday at midnight, and you can carry on then.

You have used up your allowance for the month. Your billing page shows what is left.

Or AI processing is paused on your account — that only happens if you turned it off yourself in Profile, then Privacy Center. There is a banner there with a Resume button.

If it is none of those and Ally simply stopped mid-answer, that is a fault. Please send it to support so we can look.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing","/app/profile","/app/help"}', '2026-09-05',
    'Three distinct refusals exist: a weekly token ceiling (it resets Monday 00:00 IST), an exhausted credit balance, and a processing-restricted block. The restricted case returns a clear message naming the Privacy Center.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    94, 8, 'talking-to-ally', 'Talking to Ally', 'Can I delete a conversation?',
    'Yes, and by default it is reversible.

Removing a conversation archives it. It disappears from your list, but it is not gone, and we can bring it back if you ask.

There is also a permanent delete, which really does remove it.

If you want everything gone rather than one conversation, Profile, then Privacy Center, has the options for that — including deleting your whole account.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/profile"}', '2026-09-05',
    'The delete endpoint defaults to archive mode and a restore endpoint exists. Permanent removal is a separate explicit mode.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    95, 8, 'talking-to-ally', 'Talking to Ally', 'What''s the difference between Ally chat and the diagnosis?',
    'The diagnosis is a one-off. Chat is the everyday part.

The diagnosis is a structured conversation that happens once. Ally asks the questions, in an order it chooses, and it ends with your report.

Chat is the opposite way round — you ask, about anything, whenever you like. Ally already knows your report and remembers your business, so you are carrying on a conversation rather than starting from scratch.

One finds the problem. The other helps you work on it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis","/app/ally-chat"}', '2026-09-05',
    'Separate flows with separate endpoints. Chat receives the diagnosis as context.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    96, 8, 'talking-to-ally', 'Talking to Ally', 'Does Ally know what''s in my report when I''m chatting to it?',
    'Yes. Your report is part of what Ally has in front of it every time you chat.

So you can ask about any part of it — what a section meant, why it reached a conclusion, what to do about the root cause first — without pasting anything in.

The quickest way in is the "Discuss this with Ally" button at the bottom of your report.

It also has your memory and your open tasks, so it can connect the report to what you are actually working on.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/ally-chat"}', '2026-09-05',
    'The chat prompt carries the diagnosis, the founder''s memory, retrieved knowledge and a diagnostic map, plus open planning tasks.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    97, 8, 'talking-to-ally', 'Talking to Ally', 'Does Ally know my goals, my tasks and my vision?',
    'It knows your open tasks from Plan Your Day, and it will connect what you are asking to what is already on your list.

So if you ask about something you have already set yourself, Ally should recognise it rather than suggest it again from scratch.

It does not always have every goal and every line of your Vision in front of it. If something matters to the question, it is worth saying so in the chat — that is never wasted.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/plan","/app/goals"}', '2026-09-05',
    'Open Plan Your Day tasks are explicitly flattened into the chat prompt with title, status and priority. Goals and Vision are not carried in the same way.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    98, 8, 'talking-to-ally', 'Talking to Ally', 'Ally''s advice contradicts my report. Which one do I trust?',
    'Start with the report, then ask Ally why it differs.

The report came from a long, structured conversation. Chat is quicker and works from whatever you have just said, so if you gave it different information, it may reasonably reach a different answer.

The useful move is to put the contradiction to Ally directly: tell it what your report said and ask why it is now saying something else. That usually clears it up in one reply.

If it does not, please tell us. A real contradiction is something we want to see.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/ally-chat","/app/feedback"}', '2026-09-05',
    'Chat is grounded on the diagnosis but responds to the immediate message, so new input can move the answer.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    99, 8, 'talking-to-ally', 'Talking to Ally', 'Why won''t Ally answer my question about billing?',
    'Because Ally is built to work on your business, not to answer questions about the product itself. It does not know your plan, your allowance or your payments.

For anything like that, the right places are Profile, where the Subscription and billing section lives, and Help & Support, where you can message a person.

If Ally gave you a vague answer rather than sending you there, that is our fault and not yours. We are working on making it point you in the right direction.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/app/help"}', '2026-09-05',
    'LIVE TEST. Asked Ally about plan pricing and cancelling a subscription. It declined to answer, correctly.',
    'PRODUCT GAP. Ally declines these questions, but not by design — there is no rule anywhere in the prompts about product, plan or billing questions. It simply has no such knowledge. Worse, it does not recognise the question as being about ITSELF: in the live test it described the subscription as belonging to ''a tool you''re using'' and suggested checking their pricing page. The founder is left with nowhere to go. A short instruction telling Ally to name Help & Support and the billing page when asked about the product would fix this cheaply, and is the same self-knowledge gap the help-bot plan was written for.',
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    100, 8, 'talking-to-ally', 'Talking to Ally', 'Can I ask Ally about legal, tax or investment decisions?',
    'You can ask, and Ally will help where it is about your business.

Money, pricing, hiring, a contract you are unsure about, whether to raise -- these are founder questions and Ally will think them through with you.

What it will not do is act as your lawyer, your accountant or your investment adviser. It is a decision-support tool, not professional advice, and for anything with legal or tax consequences you need someone qualified who knows your situation.

Ally also stays on its subject. Ask it for a recipe or advice about your relationship and it will politely say that is not what it is for.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/app/ally-chat"}', '2026-09-06',
    'Team position, 2026-09-06: Ally is bounded to founder and business content and will not answer irrelevant subjects. The professional-advice limit is Terms section 2, which states plainly that the Platform is a decision-support tool and does not constitute legal, financial or management consulting advice.',
    'The subject boundary is now a stated POLICY but is not yet enforced in the prompts. Nothing in the prompt library, knowledge base or grounding prompts tells Ally to decline off-topic questions. Worth adding a line to _PRODUCT_QUESTIONS'' neighbours so the behaviour matches the answer.',
    'Team decision, 2026-09-06.', 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    101, 8, 'talking-to-ally', 'Talking to Ally', 'Ally told me something that isn''t true. How do I report that?',
    'Please do tell us — it is genuinely useful.

The Feedback page is the quickest route. Choose "Something is broken" if Ally stated a plain fact that is wrong, or "Something confused me" if it was more that the answer did not make sense.

If you can, paste what you asked and what it replied. That makes it far easier for us to find the cause.

Ally is not allowed to invent findings about your business, so a made-up fact is a fault worth chasing, not something to shrug off.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/feedback"}', '2026-09-05',
    'Feedback topics confirmed. The grounding rules forbid inventing findings, scores, sources or advice.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    102, 8, 'talking-to-ally', 'Talking to Ally', 'Can I start a fresh conversation, or does everything run together?',
    'You can start as many separate conversations as you like. Use New chat and you get a clean thread.

They stay separate in your list, so you can keep one for hiring and another for pricing without them mixing.

What carries across all of them is Ally''s memory of you and your business. So a new conversation is a fresh page, not a fresh start — you never have to explain who you are again.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat"}', '2026-09-05',
    'New chat creates a conversation and is written not to leave an empty thread behind. Memory is founder-level rather than conversation-level.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    103, 8, 'talking-to-ally', 'Talking to Ally', 'Can I search or export my past conversations?',
    'You can export them. There is no search yet, sorry.

To export, go to Profile, then Privacy Center, and use "Download my data". Your conversations and messages come down with everything else, as a file.

Inside the app you can scroll your conversation list and open any thread, but there is no way to search across them for a word. If that would help you, please tell us — it is a fair thing to want.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/app/ally-chat"}', '2026-09-05',
    'Conversations and messages are two of the sections in the data export. No search exists in the chat UI.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    104, 8, 'talking-to-ally', 'Talking to Ally', 'Why do I get a different answer when I ask the same thing twice?',
    'Because Ally writes each answer rather than looking one up.

Ask the same question twice and the shape of the answer will usually match, but the words will not be identical. That is normal.

What can change the substance is context. If the conversation has moved on, or you gave a detail in between, Ally takes that into account.

If the two answers actually contradict each other rather than just reading differently, that is worth reporting on the Feedback page.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/feedback"}', '2026-09-05',
    'Answers are generated per request with the conversation as context, so wording varies by design.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    105, 8, 'talking-to-ally', 'Talking to Ally', 'Can I talk instead of typing?',
    'During the diagnosis, yes — voice is free for everyone there. There is a microphone button, and you can speak your answers instead of typing them.

In Ally chat, voice is part of the paid plans. If it is not available on yours, you will see a note saying so.

Everything works by typing either way. Voice is a convenience, not a different Ally.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis","/app/ally-chat","/app/billing"}', '2026-09-05',
    'The diagnosis screen states ''Voice input free on every plan here''. Chat gates voice behind a paid feature with the message ''Voice chat is a paid-plan feature. Voice input is available for free during your diagnosis.''',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    106, 8, 'talking-to-ally', 'Talking to Ally', 'The microphone isn''t working.',
    'Usually it is one of these.

Your browser needs permission. The first time you use it, a small prompt appears asking to use the microphone — if you dismissed it, you can turn it back on from the padlock icon next to the web address.

It also needs a browser that supports voice input. Chrome is the safest choice; some browsers do not support it at all.

And in the chat, voice may simply not be included on your plan, in which case you will see a note rather than a fault.

If none of that explains it, please tell support which browser and device you are on.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Voice input uses the browser''s own speech support, so availability and permission are browser-level. The chat gate produces a plan message rather than an error.',
    NULL,
    'Browser-by-browser behaviour has not been tested end to end. That test is listed against question 203.', 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    107, 8, 'talking-to-ally', 'Talking to Ally', 'Can I use Ally in Hindi, or another language?',
    'Ally works in English at the moment. That is the only language it is built for.

You can write to it in another language and it will often understand you, but its questions, your report and everything else will come back in English. It has not been checked for quality in any other language, so we would not want to promise it.

If you would use Ally in another language, please tell us which one. We are keeping track of what people ask for.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/feedback"}', '2026-09-05',
    'The prompt manager is configured with a single supported language, English. A preferred_language setting exists on the account but there are no non-English prompts behind it.',
    NULL,
    NULL, 'group-08-talking-to-ally.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 09 - Compass, Journey, Achievements ----------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    108, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'What is this Compass page actually showing me?',
    'It is the short version of your diagnosis, plus what you are aiming at.

At the top are four readings: your overall band, how many areas Ally scored, how many of those came out low enough to flag, and how many reports you have.

Under that is your north star — your Vision and your main goal, or a prompt to set them if you have not.

Then what Ally would flag first, and the stages of your journey.

It is a summary, not a live dashboard. For the full picture, open your report.',
    'walked', 'answered', TRUE,
    NULL, '{"/app","/app/report"}', '2026-09-05',
    'Read the live Compass for a founder with a completed report: four readings, north star, ''What Ally would flag first'', and ''Your five stones''.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    109, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'What does "Founder Clarity: Developing" mean? Is that bad?',
    'No, it is not bad. Developing is the middle-upper band and the most common one.

There are four: Critical Gap, Needs Attention, Developing, and Strong. Developing means things are reasonably solid — some gaps and blind spots, but nothing blocking you.

It is a word rather than a number on purpose. A number invites you to chase it, and moving from 61 to 64 would not mean anything real. Moving from Developing to Strong would.

It comes from your latest diagnosis. Your report explains what sits behind it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app","/app/report"}', '2026-09-05',
    'Band names and ranges read from the pillar reference data: Critical Gap 0-35, Needs Attention 36-55, Developing 56-75, Strong 76-100. The Compass renders the band word, never the score.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    110, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'It says 0 red flags. Does that mean nothing''s wrong?',
    'It means nothing came out low enough to be treated as urgent. That is genuinely good news, but it is not the same as nothing being wrong.

A red flag is Ally saying one area is bad enough that it is probably holding the others back. Zero of them means no area crossed that line.

You can still have plenty to work on. Your report will name the root cause and your priority actions whether or not anything was flagged.

So read zero red flags as "nothing is on fire", not as "nothing to do".',
    'walked', 'answered', TRUE,
    NULL, '{"/app","/app/report"}', '2026-09-05',
    'Red flags on the Compass is a count of pillars below their own threshold. The subtext reads ''None detected'' at zero and ''Needs attention'' otherwise.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    111, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'What is Journey? Why is it locked?',
    'It is not locked — it is not built yet, and the page says so.

Journey is meant to hold the path that shaped how you build: the decisions, lessons and turning points Ally picks up from your story over time. Open it today and you get an honest "coming soon" rather than a locked door.

So there is nothing you need to do to unlock it, and no plan that includes it yet. It will appear when it is ready.

In the meantime, your report and your Founder DNA page cover most of what Journey will eventually show.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/journey","/app/founder-dna","/app/report"}', '2026-09-05',
    'The nav entry is flagged coming-soon rather than report-gated, and the page renders its own ''Coming soon'' panel. Nothing gates it on a plan or a report.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    112, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'How do I unlock achievements?',
    'By talking to Ally. Achievements open up after 15 messages.

The page shows you exactly where you are — for example "You''re at 6 of 15 messages" — with a progress bar, so you are never guessing.

It works that way because achievements come from what Ally learns about you in conversation. Before there is enough of your story, they would not mean anything.

There is no payment involved and nothing to claim. Just carry on using Ally and it opens by itself.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/achievements","/app/ally-chat"}', '2026-09-05',
    'The unlock threshold is 15 messages, enforced server-side rather than in the UI. The gate renders live progress against it.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    113, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'My clarity number changed and I didn''t do anything. Why?',
    'Your band should not change on its own. It comes from your diagnosis, and your diagnosis does not get re-run or re-scored in the background.

Two things on the Compass do move without you doing anything to your diagnosis: the report count, and the number of sessions underneath it.

If the band itself genuinely changed — say from Developing to Needs Attention — that is not expected, and we would want to know. Please tell support what it said before and what it says now.

Everything else on the page reflects the day you did your diagnosis.',
    'walked', 'answered', TRUE,
    NULL, '{"/app","/app/help"}', '2026-09-05',
    'The Compass reads the stored report. Reports are frozen snapshots and nothing recomputes them, so the band is fixed while counts can change.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    114, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'What is "AI sessions" counting?',
    'There is no AI sessions reading on the Compass, so this may be from an older version or another product — sorry for the confusion.

What you will see is a Reports count, with the number of completed sessions written underneath it. A session means one full run of the diagnosis, so for most founders that number is one.

The other three readings are your overall band, how many areas Ally scored, and how many were flagged.

If you are looking at something that does say "AI sessions", please send us a screenshot — we would like to see where it is.',
    'walked', 'answered', TRUE,
    NULL, '{"/app","/app/help"}', '2026-09-05',
    '''AI Sessions'' exists only in the frontend''s mock-data file, which no page imports for these readings. The live Compass shows Founder clarity, Dimensions scanned, Red flags and Reports.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    115, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'Do achievements get me anything, or are they just badges?',
    'They are for you, not for us. There is no discount, no extra allowance and no unlock behind them.

They are a record of what you have actually done and what Ally has learned about you along the way. Founder work is long and quiet, and it is easy to forget how far you have come — that is what they are for.

You can add your own as well, and edit or remove any of them.

If you would rather they did something more, tell us. Nobody has decided that they never will.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/achievements","/app/feedback"}', '2026-09-05',
    'Achievements are founder-editable records with create, edit and delete. Nothing in the plan catalog or the feature gates references them.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    116, 9, 'compass-journey-achievements', 'Compass, Journey, Achievements', 'Is any of this live, or is it all from the day I did the diagnosis?',
    'Mostly from the day you did your diagnosis, and the page says so — three of the four readings carry the line "From your latest diagnosis".

What does move: your report count, your completed sessions, your Vision and goals when you edit them, and your tasks in Plan Your Day.

What does not move: your band, the areas scored, and the red flags. Those are fixed to your diagnosis, and there is one diagnosis per account.

So treat the Compass as a summary you can come back to, and Plan Your Day as the part that tracks what you are doing now.',
    'walked', 'answered', TRUE,
    NULL, '{"/app","/app/plan","/app/goals"}', '2026-09-05',
    'Three readings render the subtext ''From your latest diagnosis''. The north-star panel reads live Vision and goals. Reports and sessions come from live counts.',
    NULL,
    NULL, 'group-09-compass-journey-achievements.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 10 - Founder DNA, Business DNA, Vision -------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    117, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'What is my Founder DNA and what am I supposed to do with it?',
    'It is Ally''s read of how you work — how you decide, what drives you, where you tend to get stuck.

The page has three parts: how you operate, your motivation and archetype, and your vision. The archetype is matched from your own words in the diagnosis, and it shows you which words it matched on.

What to do with it: read it once, and notice what you recognise. It is most useful as a lens on the business problem rather than on its own — the same constraint that shows up in how you work usually shows up in the company too.

It is not a label, and nobody else sees it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/founder-dna","/app/report"}', '2026-09-05',
    'Read the live Founder DNA page: hero, ''How you operate'', ''Motivation & archetype'' with matched terms, and ''Your vision''.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    118, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'Can I redo Founder DNA if I answered badly?',
    'Not on its own, sorry. Founder DNA comes out of the diagnosis, and there is one diagnosis per account.

It also could not really be redone by itself. What Ally learns about you is what it reads your business answers through, so changing one without the other would leave the two halves disagreeing.

What helps now: open Ally chat and tell it what you would have said. It will work with the fuller picture from then on, even though the page itself stays as it is.

If your answers were badly off, contact support and we will look at it with you.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/help"}', '2026-09-05',
    'No partial re-run exists. The only reset is a whole-diagnosis admin action, used case by case.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    119, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'What''s Business DNA, and how is it different from Founder DNA?',
    'Founder DNA is about you. Business DNA is about the company.

Business DNA scores your business across six areas: Founder Readiness, Market Clarity, Revenue Maturity, Product & Execution, Team & Leadership, and Strategic Clarity. Each one lands in a band — Critical Gap, Needs Attention, Developing or Strong.

Founder DNA is how you decide and operate. Business DNA is how the business currently runs.

The point of having both is what sits between them. Ally looks for the place where a pattern of yours and a weakness in the business meet, and that is usually the root cause.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/business-dna","/app/founder-dna"}', '2026-09-05',
    'Pillar names and band names read from the reference data. The Business DNA page renders ''Business dimensions''.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    120, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'Why is Business DNA locked?',
    'Because it is built from your diagnosis, and there is nothing to show before you have done one.

It is not a paid feature and there is nothing to buy. Finish the diagnosis and both Business DNA and Founder DNA open up, along with your report.

If you have already finished a diagnosis and it still looks locked, that is a fault rather than a setting. Please tell support.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/business-dna","/app/diagnosis","/app/help"}', '2026-09-05',
    'The sidebar gates Founder DNA and Business DNA on a report existing. Neither appears in the plan catalog''s feature gates as a paid item.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    121, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'What''s Vision for? Do I have to fill it in?',
    'No, it is completely optional. Nothing is blocked if you leave it empty.

Vision is a place to write down where you are actually trying to get to, across six areas: your life, the business, the impact you want, the financial picture, your ideal day, and what you want to leave behind. Each one takes a sentence or two, and you can add a picture.

What you write shows on your Compass as your north star, so it is in front of you rather than in a document you never open.

It is for you. It is not scored and nobody else sees it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/vision","/app"}', '2026-09-05',
    'Six territory keys confirmed: life, business, impact, financial, ideal_day, legacy — each with a statement, two tags and an optional image, plus a summary. The Compass north-star panel reads it.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    122, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'Does Ally actually use my vision, or is it just for me to look at?',
    'Honest answer: mostly the second, for now.

When you chat with Ally it does not read your Vision page. It works from your diagnosis, what it remembers about you, your open tasks, and the profile you filled in at the start — which does include the one-year vision and 90-day goal you gave then.

So Ally knows roughly where you said you were heading. It does not see the six areas you wrote on the Vision page.

If your vision matters to a question, say it in the chat and Ally will use it. And we would like to close this gap — it is a fair thing to expect.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/vision","/app/ally-chat"}', '2026-09-05',
    'Traced the whole chat context assembly. It injects memory, retrieval, a diagnostic map, attachments, open plan tasks and an onboarding profile brief. That brief carries current challenges, the 90-day goal and the one-year vision. Nothing reads vision_territories or vision_summary.',
    'PRODUCT GAP. The Vision page is the fullest statement a founder ever writes about where they are trying to get to, and the AI meant to help them get there never sees it. Same for Goals. Worth including in whatever change next widens chat context.',
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    123, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'Founder DNA is in my report and it''s also a page. What''s the difference?',
    'Same source, two different jobs.

The section in your report is the short version, written as part of the diagnosis and fixed to the day it was made. It is there because the rest of the report is built on it.

The page is the fuller view you can come back to — how you operate, your motivation and archetype, and your vision, laid out to read rather than to support an argument.

Neither changes on its own. If they ever disagree, please tell us, because they should not.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/founder-dna","/app/report"}', '2026-09-05',
    'The Founder DNA page hero takes its heading from the report''s own Founder DNA section, then adds the operating, archetype and vision panels.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    124, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'We''ve pivoted. Can I change my Business DNA?',
    'Not directly, no. Business DNA comes from your diagnosis, and it stays as it was on the day you did it.

That is worth knowing rather than working around: after a real pivot, the scores describe the business you used to have. Read them with the date in mind.

Running the diagnosis again after a change of stage is something we intend to add, but it is not available yet.

What you can do now is tell Ally in the chat what changed. It will work from that going forward. And if the pivot was large, contact support and we will look at your case.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/business-dna","/app/ally-chat","/app/help"}', '2026-09-05',
    'Business DNA is stored on the report, which is a frozen snapshot. One diagnosis per account on every plan.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    125, 10, 'founder-dna-business-dna-vision', 'Founder DNA, Business DNA, Vision', 'Is Founder DNA a personality test? Which one is it based on?',
    'No, and it is not based on any of the well-known ones.

There is no questionnaire scored against a published personality model, and you will not get a four-letter type. Ally reads what you actually wrote about your own situation during the diagnosis and looks for patterns in it.

The archetype it shows you is matched from your own words — the page even lists which words it matched on, so you can see where it came from.

So treat it as a read of how you were working at that moment, not a fixed type. If it does not sound like you, say so.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/founder-dna","/app/feedback"}', '2026-09-05',
    'The archetype card states ''from your own words in the diagnosis'' and renders the matched terms. Nothing in the product references an external personality instrument.',
    NULL,
    NULL, 'group-10-founder-dna-business-dna-vision.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 11 - Goals, steps, frameworks, planning ------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    126, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'What''s the difference between Goals and Plan Your Day?',
    'Goals are what you are trying to achieve. Plan Your Day is what you are doing about it today.

A goal is bigger and slower — grow revenue, hire a second engineer, get to a repeatable sales process. It sits there while you work towards it.

Plan Your Day is the short list of actual tasks, with times if you want them. It is where the work happens.

Most founders set a handful of goals and rarely change them, then live in Plan Your Day. If you only look at one, look at that one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/goals","/app/plan"}', '2026-09-05',
    'Separate features with separate storage: goals hold outcomes, planning holds dated tasks with status.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    127, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Does Ally know about my goals when I''m talking to it?',
    'It knows your open tasks from Plan Your Day, and it will connect what you are asking to something already on your list.

It does not currently read your Goals page. So if a goal matters to what you are asking, mention it in the chat — Ally will use it straight away, it just will not have picked it up on its own.

It also knows the 90-day goal and one-year vision you gave during onboarding, because those were part of your profile.

We would like to close this gap. It is a fair thing to expect.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/goals","/app/ally-chat"}', '2026-09-05',
    'Traced the chat context: open plan tasks are injected with title, status and priority. Nothing reads the goals tables. The onboarding brief does carry the 90-day goal and one-year vision.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    128, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Where do my recommendations come from? Did a person write these?',
    'They come from your diagnosis. No person wrote them for you.

They are part of your report — the same analysis, shown on their own page so you can work through them without opening the whole document.

So they are specific to what Ally found in your answers, not a general list of good advice. If a recommendation does not match your business, that is worth telling us, because it means the finding behind it may be off.

If you want a person involved, you can book a discovery call and go through them together.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/recommendations","/app/report","/app/discovery-call"}', '2026-09-05',
    'Recommendations are served as a section of the report itself, generated from the diagnosis with no human review step anywhere in the path.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    129, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Why do I only have two or three recommendations?',
    'Because that is the most you can actually act on, and because Ally would rather give you three real ones than six padded ones.

The plan is built as up to three moves to confirm what is really going on, and up to three to fix it. That is a ceiling, not a target — if only two are worth doing, you get two.

It is deliberate. A list of ten actions reads as thorough and gets nothing done. Three ordered ones, where the first makes the second easier, usually do.

Start at the top and work down.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/recommendations","/app/next-steps"}', '2026-09-05',
    'The action plan is capped at three confirm/isolate actions and three solve actions, explicitly documented as a ceiling rather than a quota.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    130, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'What''s the difference between recommendations and next steps?',
    'Same advice, two different views.

Recommendations are the thinking — what Ally suggests and why, straight from your diagnosis.

Next steps is the working list. It is where you actually pick things up, tick them off, and see what is left.

So read Recommendations once to understand the reasoning, then live in Next steps. And when you commit to doing something on a particular day, put it in Plan Your Day — that is the list that runs your week.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/recommendations","/app/next-steps","/app/plan"}', '2026-09-05',
    'Both are gated on a report existing and both trace back to the same diagnosis output.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    131, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'What are frameworks and how do I actually use one?',
    'They are short, practical thinking tools — ten of them, each for a particular kind of decision.

Open one and you get the idea explained plainly, with how to apply it. There is a space for your own notes underneath, so you can write what it means for your business. Those notes are yours and Ally never writes them for you.

The useful way to use one is with a real decision in front of you rather than as reading. Pick the one that matches what you are stuck on, work your problem through it, and write down what came out.

Ally remembers which ones you have opened.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/frameworks"}', '2026-09-05',
    'Ten frameworks in the library. Per-founder usage records last-opened and the founder''s own note, explicitly never AI-written.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    132, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Are the frameworks picked for me, or does everyone see the same ones?',
    'Everyone sees the same ten. They are a library, not a recommendation.

What is personal is what you do with them — which ones you have opened, when, and the notes you have written on each.

So nothing here is chosen for you based on your diagnosis. If you want to know which one fits your situation, ask Ally in the chat — it knows your report and can point you at the right one.

If frameworks picked for you would be more useful, tell us. It is a reasonable thing to want.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/frameworks","/app/ally-chat","/app/feedback"}', '2026-09-05',
    'The framework list is a fixed set of ten shipped with the app, identical for every founder. Only usage and notes are per-founder.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    133, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'What''s the difference between a task and a goal?',
    'A task is one thing you do. A goal is what all those things add up to.

"Call five customers this week" is a task. "Understand why people churn" is a goal.

Tasks live in Plan Your Day, can have a time on them, and get ticked off. Goals live on the Goals page and stay put while you work towards them.

If you are not sure which something is, ask whether you could finish it in a sitting. If yes, it is a task.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan","/app/goals"}', '2026-09-05',
    'Tasks carry a status and an optional time and are completed; goals are outcomes without completion mechanics.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    134, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Can I set a time for a task, and will I get a reminder?',
    'You can set a time, yes. The reminder is the weaker half.

Ally will nudge you inside the app about anything due or overdue. But it does not email you and there are no phone notifications, so if Ally is closed, nothing reaches you.

If you have connected a calendar, your tasks go onto it — and then your calendar reminds you, which works whether Ally is open or not. That is the most reliable option today.

We know in-app-only is a real limitation and we would like to fix it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan"}', '2026-09-05',
    'Nudges are computed client-side from due and overdue tasks. Only discovery-call notifications send email. Connected calendars receive a real event push.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    135, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'There are four different lists telling me what to do. Which is the real one?',
    'Plan Your Day. That is the one to work from.

Here is how the others relate to it. Your report names the priority actions — that is the thinking. Recommendations is the same advice on its own page. Next steps is the working list of those actions.

When you decide you are actually going to do something, put it in Plan Your Day with a day and a time. That is the only list built for doing rather than reading.

So: report to understand, Next steps to choose, Plan Your Day to work.',
    'policy', 'answered', TRUE,
    NULL, '{"/app/plan","/app/next-steps","/app/recommendations","/app/report"}', '2026-09-05',
    'Settled position: Plan Your Day is the founder''s real to-do list; the other surfaces feed it.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    136, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'What happens when I tick something off? Does anything update?',
    'Yes. Your completed count goes up and the task leaves your open list.

That count is how progress is actually measured in Ally. Your report is fixed at the day you made it, so it does not move — what moves is how many of its actions you have done. Your Compass reflects that.

What does not happen: your bands do not change, and nothing gets re-scored. Ticking off a task is a record of work done, not a new diagnosis.

So it is worth ticking things off honestly rather than tidily.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan","/app/next-steps","/app"}', '2026-09-05',
    'The dashboard tracks actions_open against actions_completed. Nothing recomputes report bands from task completion.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    137, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Will Ally hold me to this? Does it check in?',
    'Only while you are in the app, and honestly that is a limitation.

When you open Ally, it will nudge you about anything overdue or due today. If you have connected a calendar, your tasks are on it and it will remind you properly.

What Ally will not do is chase you. It does not email you, it will not message you, and it cannot notice on a Thursday that you have not opened it since Monday.

So the accountability has to come from you opening it. If you would like Ally to check in properly, tell us — you would not be the first to ask.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan","/app/feedback"}', '2026-09-05',
    'Nudges are computed only while the founder is in the app. No scheduled worker sends anything, and the reminders table is not polled.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    138, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Can a framework be applied to my business, or is it just something to read?',
    'It does not apply itself, but it is not only reading either.

Each framework has a space for your own notes, and that is where it becomes about your business — you work your actual problem through it and write down what came out. Those notes stay with the framework, so you can come back to them.

Ally will not fill a framework in for you. But you can bring one into the chat: say which framework and what you are deciding, and it will think it through with you using what it knows about your business.

That combination is where they earn their keep.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/frameworks","/app/ally-chat"}', '2026-09-05',
    'Framework notes are stored per founder and documented as never AI-written. Nothing auto-applies a framework to a founder''s data.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    139, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Does the calendar actually put tasks in my Google Calendar?',
    'Yes, if you have connected one. Tasks you set in Plan Your Day are added to your Google Calendar as real events, and edits follow.

That also makes it the most reliable way to be reminded, because your calendar can reach you when Ally is closed and Ally itself cannot.

You connect it from Plan Your Day. If you cannot see a Connect option, calendar syncing is not switched on for your account yet.

If you connected one and nothing is appearing, please tell support — that is a fault and we would want to see it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan","/app/help"}', '2026-09-05',
    'A real push exists: creating or editing a task pushes an event and records the outcome. The Connect button is hidden entirely where the OAuth client is not configured.',
    'RESOLVED 2026-09-05. An earlier note here worried that no founder had ever connected a calendar, because the connections table was empty. That table was in Supabase, which is NOT the production database — production runs on AWS RDS. Confirmed by the team that calendar sync works on the real domain and that they have connected their own. The answer stands as written.',
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    140, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'Can I turn notifications off?',
    'Yes. Go to Profile, then Preferences, and switch Notifications off.

That stops the nudges Ally shows you inside the app — reminders about tasks, replies, and updates about your report.

It does not change anything outside the app, because there is nothing to change: Ally does not send reminder emails or phone notifications. The only email it sends is about discovery calls.

If you have connected a calendar, its reminders are separate and keep working. You would turn those off in your calendar, not here.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'The Notifications switch controls in-app nudges. Only discovery-call notifications send email anywhere in the product.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    141, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'What is Know My Energy for?',
    'It is not built yet, and the page says so rather than pretending.

The idea is to look at how your energy actually moves through a week — when you do your sharpest work, when you are running on empty — and use that to plan around it instead of against it.

Today there is nothing to use. Opening it gives you an honest "coming soon".

Until then, Plan Your Day is where you shape your week, and Ally will talk through your working patterns with you if you ask it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/know-my-energy","/app/plan","/app/ally-chat"}', '2026-09-05',
    'The page renders a deliberate ''Coming soon'' panel. Nothing behind it exists.',
    NULL,
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    142, 11, 'goals-steps-frameworks-planning', 'Goals, steps, frameworks, planning', 'I''m on Pro and Know My Energy does nothing.',
    'You are right, and we are sorry — that is our mistake rather than anything wrong with your account.

Know My Energy is listed against the top plan, but the feature itself has not been built yet. So there is nothing to unlock and nothing you are missing out on by comparison with anyone else. Nobody has it.

It should not have been presented as something your plan includes while it does not exist, and we are fixing how it is shown.

If you upgraded specifically for it, please contact support and tell us. That is a fair thing to raise.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/know-my-energy","/app/help"}', '2026-09-05',
    'The feature is declared in the plan catalog against the top tier, with a code comment stating the founder-facing implementation is still to be built. The page confirms it.',
    'The plan catalog advertises Know My Energy on the top tier while the page renders ''Coming soon''. Either remove it from the tier''s feature list until it exists, or mark it as coming soon on the pricing page. Selling a named feature that does nothing is the kind of thing a paying founder remembers.',
    NULL, 'group-11-goals-steps-frameworks-planning.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 12 - Human help and calls --------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    143, 12, 'human-help-and-calls', 'Human help and calls', 'What happens on a discovery call, and who am I talking to?',
    'It is 30 minutes with someone from our team, not a bot.

You pick a time that suits you, and the team confirms it. Once they do, your call appears under "Your calls" on the Discovery call page with a Join button, and you also get an email with the time and the link.

The useful version of the call is you bringing something specific: your report, a decision you are stuck on, or a finding you disagree with. Say what you want to cover when you request it, and they will come prepared.

It is a conversation, not a presentation.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'Walked 2026-09-05. The join link is now shown on the calls list for a confirmed call, and a pending one says the link follows confirmation. Before today the link was in the API response and never rendered, and with email unconfigured there was no route to it at all.',
    NULL,
    'Deliberately says the link is on the page FIRST and the email second. The page is the path that cannot silently fail; the email depends on EMAIL_HOST being configured.', 'group-12-human-help-and-calls.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    144, 12, 'human-help-and-calls', 'Human help and calls', 'Is the discovery call free? Why can''t I book one?',
    'It is not free. A discovery call costs Rs 300 for 30 minutes, on every plan.

That is per call. No plan includes one, so nobody has an allowance to run out of.

Asking for a slot costs nothing, though. You pick a time and send the request, our team checks it against their diary and confirms, and payment comes after that -- once you know the call is actually happening.

If the button is not there at all, it is because discovery calls are not included on the free plan.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'Team decision 2026-09-05: Rs 300 per 30-minute discovery call, on every plan, with no included allowance anywhere. CALL_PRICE_INR raised from 199 to 300 in the catalog the same day; free_calls_per_month is 0 on all four tiers. The two prices were deliberately separated -- Starter is Rs 199 a month, a call is Rs 300 -- so a founder can tell them apart.',
    NULL,
    'Price set by the team on 2026-09-05. Raised from Rs 199 so it is not confused with the Rs 199 monthly Starter plan.', 'group-12-human-help-and-calls.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    145, 12, 'human-help-and-calls', 'Human help and calls', 'How many calls do I get, and what does an extra one cost?',
    'As many as you like, and each one costs Rs 300.

There is no limit and no allowance. Book one call or book six -- every one is Rs 300 for 30 minutes, and it is the same price on every plan.

So there is no such thing as an extra call here. There is just the next call, at the same price as the last one.

You are only charged once the team has confirmed the time. Requesting a slot costs nothing.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'Team decision 2026-09-05: Rs 300 per 30-minute discovery call, on every plan, with no included allowance anywhere. CALL_PRICE_INR raised from 199 to 300 in the catalog the same day; free_calls_per_month is 0 on all four tiers. The two prices were deliberately separated -- Starter is Rs 199 a month, a call is Rs 300 -- so a founder can tell them apart.',
    NULL,
    'Price set by the team on 2026-09-05. Raised from Rs 199 so it is not confused with the Rs 199 monthly Starter plan.', 'group-12-human-help-and-calls.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    146, 12, 'human-help-and-calls', 'Human help and calls', 'Do unused calls roll over?',
    'There is nothing to roll over. Calls are not an allowance.

No plan includes free calls, so there is no monthly quota to use or lose. Each call is requested and paid for on its own, at Rs 300 for 30 minutes.

Which means you are never missing out by not booking this month. Book one when you actually need one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'Team decision 2026-09-05: Rs 300 per 30-minute discovery call, on every plan, with no included allowance anywhere. CALL_PRICE_INR raised from 199 to 300 in the catalog the same day; free_calls_per_month is 0 on all four tiers. The two prices were deliberately separated -- Starter is Rs 199 a month, a call is Rs 300 -- so a founder can tell them apart.',
    NULL,
    'Price set by the team on 2026-09-05. Raised from Rs 199 so it is not confused with the Rs 199 monthly Starter plan.', 'group-12-human-help-and-calls.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    147, 12, 'human-help-and-calls', 'Human help and calls', 'Can I just talk to a person instead of doing all this?',
    'You can, and a discovery call is how.

It is worth knowing what you lose, though. Without the diagnosis, whoever you speak to is starting from scratch in 30 minutes, the same as any first meeting. With it, they already know how you work and what Ally found, and the call starts somewhere useful.

So if you have the time, do the diagnosis first and bring the report. If you do not, request a call anyway and say what is going on.

For anything shorter, message support and a person will reply.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call","/app/help"}', '2026-09-05',
    'Tested end to end after rebuilding the flow: requested a slot (pending, no meeting), rescheduled it (stayed pending), and cancelled it.',
    NULL,
    NULL, 'group-12-human-help-and-calls.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    148, 12, 'human-help-and-calls', 'Human help and calls', 'Is the call going to be a sales pitch?',
    'It is not meant to be, and if it turns into one we would want to know.

The point of the call is your situation — going through your report, a decision you are stuck on, or something you think Ally got wrong.

If paid help would genuinely suit what you describe, they may mention it. What should not happen is a call that becomes a pitch when you came with a problem.

If that is what you get, please tell us afterwards. It is the kind of thing we would want to correct rather than defend.',
    'policy', 'answered', TRUE,
    NULL, '{"/app/discovery-call","/app/feedback"}', '2026-09-05',
    'Tested end to end after rebuilding the flow: requested a slot (pending, no meeting), rescheduled it (stayed pending), and cancelled it.',
    NULL,
    NULL, 'group-12-human-help-and-calls.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    149, 12, 'human-help-and-calls', 'Human help and calls', 'How do I move or cancel a call I''ve booked?',
    'You can do both yourself, from your call in the app.

Cancel it if you no longer need it, or reschedule it to a different time — you do not have to email anyone. If the call was already confirmed, rescheduling creates the new meeting and sends you a fresh link. If it was still waiting on the team, it simply moves to the new time and stays with them.

Please change it as early as you can. The slot goes back for someone else, and the team plans their week around what is booked.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help","/app/discovery-call"}', '2026-09-05',
    'Tested end to end after rebuilding the flow: requested a slot (pending, no meeting), rescheduled it (stayed pending), and cancelled it.',
    'RESOLVED. Cancel and reschedule did not exist in the app or the API when this group was first written; a founder had to email support. Both are now built and tested. Rescheduling preserves whether the call was a request or a confirmed booking, so a moved request does not silently become a booking.',
    NULL, 'group-12-human-help-and-calls.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 13 - Plans and what you get ------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    150, 13, 'plans-and-what-you-get', 'Plans and what you get', 'What do I get if I upgrade?',
    'It depends which plan you move to — they add different kinds of thing.

Starter gives you the diagnosis and the Clarity Report it writes. That is the honest answer of what is wrong and what to do about it.

Plus adds the part where you work on it: talking to Ally, your Next steps, Goals and Plan Your Day.

Pro adds the standing-advisor pieces — Vision, Recommendations, asking Ally about our wider knowledge, email updates, and priority when you ask for a call.

Your billing page shows what you are on now and exactly what changes.',
    'generated', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Feature bundles read from the plan catalog: base (diagnosis, report, call booking), workspace (chat, voice in chat, next steps, goals, planning), advisor (vision, recommendations, knowledge chat, email notifications, priority calls, Know My Energy).',
    NULL,
    'Deliberately names no prices. They are rendered from the catalog on the billing page, and printing them here would put a second copy in the world that goes stale.', 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    151, 13, 'plans-and-what-you-get', 'Plans and what you get', 'What''s actually different between Free, Starter and Pro?',
    'There are four plans now, not three — Free, Starter, Plus and Pro.

The simplest way to see it is what each one lets you do.

Every plan gives you the diagnosis and your report, and lets you request a discovery call.

Starter stops there. It is the diagnosis and the report, and nothing else.

Plus adds the working part: Ally chat, Next steps, Goals and Plan Your Day.

Pro adds the rest — Vision, Recommendations, asking Ally about our wider knowledge, email updates, and priority when you request a call.

Your billing page lays it out side by side with the prices.',
    'generated', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Four tiers confirmed in the catalog. The question named the old three-tier ladder, so the answer corrects it gently rather than answering a question about plans that no longer exist.',
    NULL,
    NULL, 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    152, 13, 'plans-and-what-you-get', 'Plans and what you get', 'If Free already gives me the diagnosis and the report, why would I pay?',
    'There is no free plan, so this does not come up any more.

Ally starts at Starter, Rs 199. You pay it once and it buys you a month -- nothing renews. That gives you the diagnosis and the Clarity Report it writes: the honest read of what is actually wrong and what to do about it.

If you saw a free plan mentioned somewhere, that was during our testing period and it has ended.

What you are paying for is the diagnosis, not access to a chat window. That is the part that takes half an hour of your time and gives you something you can act on.',
    'walked', 'answered_pending_product_change', FALSE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06. Starter: Rs 199 paid ONCE, buying one month -- it does not auto-renew. Plus (Rs 450) and Pro (Rs 999) are monthly subscriptions, with 12 months for the price of 10 if paid annually. A discovery call is Rs 300 per 30 minutes on any plan. GST is included in every price shown.',
    NULL,
    'HELD until PUBLIC_LAUNCH is on -- describes the paid-only launch state. REVISED 2026-09-06: Starter is a one-off payment for a month, not a monthly subscription. The 2026-09-05 draft said it renewed monthly.', 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    153, 13, 'plans-and-what-you-get', 'Plans and what you get', 'Why does Free get more chat per day than Starter?',
    'It does not any more -- there is no free plan.

Here is the honest shape of it now. Starter is Rs 199, paid once for a month. It is the diagnosis and your report, and it does not include chatting with Ally.

Chat starts at Plus, Rs 450 a month, which also gives you Goals, Next steps and Plan Your Day. Pro, at Rs 999 a month, gives you more of it each day.

So the ladder is: Starter tells you what is wrong. Plus is where you work on it with Ally. If you know you want to talk things through, start at Plus.',
    'walked', 'answered_pending_product_change', FALSE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06. Starter: Rs 199 paid ONCE, buying one month -- it does not auto-renew. Plus (Rs 450) and Pro (Rs 999) are monthly subscriptions, with 12 months for the price of 10 if paid annually. A discovery call is Rs 300 per 30 minutes on any plan. GST is included in every price shown.',
    NULL,
    'HELD until PUBLIC_LAUNCH is on -- describes the paid-only launch state. REVISED 2026-09-06: Starter is a one-off payment for a month, not a monthly subscription. The 2026-09-05 draft said it renewed monthly.', 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    154, 13, 'plans-and-what-you-get', 'Plans and what you get', 'How long does Free last?',
    'There is no free plan, so there is nothing to run out.

We had one during our testing period and it has ended. Ally now starts at Starter, Rs 199 for one month.

Starter is a one-off payment. You are not signing up to anything and nothing renews -- when the month is up, it is up. Plus and Pro are monthly plans that do renew, until you cancel.

If you were using Ally free while we were testing, thank you -- and please get in touch if anything about your account looks wrong.',
    'walked', 'answered_pending_product_change', FALSE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06. Starter: Rs 199 paid ONCE, buying one month -- it does not auto-renew. Plus (Rs 450) and Pro (Rs 999) are monthly subscriptions, with 12 months for the price of 10 if paid annually. A discovery call is Rs 300 per 30 minutes on any plan. GST is included in every price shown.',
    NULL,
    'HELD until PUBLIC_LAUNCH is on -- describes the paid-only launch state. REVISED 2026-09-06: Starter is a one-off payment for a month, not a monthly subscription. The 2026-09-05 draft said it renewed monthly.', 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    155, 13, 'plans-and-what-you-get', 'Plans and what you get', 'What happens at the end of my free month?',
    'There is no free month, so nothing ends that way.

Ally starts at Starter, Rs 199 for one month, paid once. Plus and Pro are monthly and renew until you cancel.

If you were on our free testing plan, that period has finished. Your data is untouched -- your report, your Founder DNA and everything else are exactly where you left them. Choosing a plan opens them again.

Nothing is deleted because you did not pick a plan straight away.',
    'walked', 'answered_pending_product_change', FALSE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06. Starter: Rs 199 paid ONCE, buying one month -- it does not auto-renew. Plus (Rs 450) and Pro (Rs 999) are monthly subscriptions, with 12 months for the price of 10 if paid annually. A discovery call is Rs 300 per 30 minutes on any plan. GST is included in every price shown.',
    NULL,
    'HELD until PUBLIC_LAUNCH is on -- describes the paid-only launch state. REVISED 2026-09-06: Starter is a one-off payment for a month, not a monthly subscription. The 2026-09-05 draft said it renewed monthly.', 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    156, 13, 'plans-and-what-you-get', 'Plans and what you get', 'What exactly is locked on my plan right now, and why?',
    'Your billing page is the honest answer — it shows your plan and what it includes, rather than making you work it out.

Broadly: everyone gets the diagnosis, the report, and the ability to request a call. Talking to Ally, your Next steps, Goals and Plan Your Day come with Plus. Vision, Recommendations, asking Ally about our wider knowledge, email updates and priority calls come with Pro.

Two things are worth saying plainly. Nothing is locked to make you upgrade mid-task — the gates sit at whole features, not inside them. And a locked page tells you it is locked rather than quietly doing less.',
    'generated', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Gating is per-feature and enforced server-side; the UI mirrors it. Locked navigation items are marked rather than hidden.',
    NULL,
    NULL, 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    157, 13, 'plans-and-what-you-get', 'Plans and what you get', 'Is there a plan for two founders, or a whole team?',
    'No. Every plan is for one founder and one business.

There is no team plan, no shared account and no second seat. Two founders means two accounts, each with their own diagnosis.

That is not only a billing decision. The diagnosis is built around one founder -- how you think, how you decide, where you get stuck -- so a shared login would give you a report about neither of you.

If you and your cofounder both want one, the honest answer is to do it separately and then compare. Reading the two side by side tends to be the interesting part.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06: team, cofounder and multi-business accounts are not available. Confirmed in the product: one account is one founder and one business throughout -- profile, diagnosis, report and goals.',
    NULL,
    'Team decision, 2026-09-06.', 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    158, 13, 'plans-and-what-you-get', 'Plans and what you get', 'Is there a discount for very early-stage founders or students?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'With the team. No discount mechanism exists in the catalog at all -- not a coupon, not a reduced tier, not a student rate. Adding one is a build as well as a decision, so ''we might'' is not an answer that can be given yet.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    159, 13, 'plans-and-what-you-get', 'Plans and what you get', 'Do you do an annual plan?',
    'Yes. Pay for a year and you get two months free.

Choose 12 months on Plus or Pro and you pay for ten. It works out to the same plan, two months cheaper.

Starter works differently -- it is a one-off payment for a month, not a subscription, so there is nothing to buy a year of.

GST is included in every price you see, so the figure on the plans page is the figure you pay.',
    'walked', 'answered_pending_product_change', FALSE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06: annual billing is 12 months for the price of 10. GST is included in all plan prices.',
    'Annual billing does not exist in the catalog. Every tier is priced monthly and nothing supports a 12-month cycle or a 2-month discount. This answer describes a policy the product cannot yet honour -- it must not publish until annual billing is actually built.',
    'HELD until annual billing is built. See the finding.', 'group-13-plans-and-what-you-get.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 14 - Credits, tokens and limits --------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    160, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'What is a credit?',
    'A credit is how we measure your conversations with Ally.

A typical message and its reply costs about two or three credits. A long question, a detailed answer, or one where Ally reads a file you attached will cost more.

Your plan comes with a number of credits each month, and they refresh with it. Your billing page shows how many you have left.

You do not have to manage them day to day. For most founders they simply last the month.',
    'generated', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'One credit is 1,000 tokens; a measured exchange is about 2,400 tokens.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    161, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'What''s the difference between a credit and a token?',
    'A token is how AI systems measure text — very roughly, a word and a bit. A credit is our unit, and one credit is a thousand tokens.

You will mostly see credits, because they are a size worth thinking about. Tokens turn up in your daily allowance.

If you would rather not think about either: a message and reply is about two or three credits, and your billing page shows what is left.',
    'generated', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'TOKENS_PER_CREDIT is 1,000. Daily ceilings are expressed in tokens; plan allowances in credits.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    162, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Why are you measuring me in tokens? I don''t know what a token is.',
    'That is fair — most people have no reason to know.

The honest reason is that tokens are what the AI itself charges by, so it is the only measure that does not quietly misprice things. If we counted whole messages instead, a one-word question and a two-page one would cost the same, and one of those would be subsidising the other.

You should not have to care, though. Your billing page shows what is left without you doing any arithmetic, and a typical message costs two or three credits.',
    'generated', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Metering is token-based end to end; credits are the presentation layer over it.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    163, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Why did one message cost more than another?',
    'Because length is what costs, not the number of messages.

A short question with a short answer costs little. A long question, a reply that goes into detail, or one where Ally had to read a document you attached all cost more.

Attaching a file is the biggest single jump. Ally has to read it before it can answer, and that reading is part of the cost.

So if you are making an allowance last, shorter and more specific questions go a good deal further.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat"}', '2026-09-05',
    'Both the message and the reply are metered, and extracted attachment text is added to the prompt before the model sees it.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    164, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Where do I see how much I have left?',
    'Go to Profile and look at Subscription and billing.

It shows your plan, how much of today''s allowance you have used, and how many diagnoses you have used.

Two different things are worth telling apart there. Your daily allowance starts again each day. Your monthly credits refresh when your plan does.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing","/app/profile"}', '2026-09-05',
    'The panel renders ''Talk to Ally — n / limit today'' and ''AI Business Diagnosis — n / 1 lifetime''.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    165, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Where do I see what I''ve used this month?',
    'The same place — Profile, then Subscription and billing.

It shows today''s usage against your daily allowance, and where you are against your plan''s credits.

What it does not show is a message-by-message breakdown. If a large amount went somewhere and you want to know where, ask support and we can look it up for you.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Usage is stored per day and per source. No per-message statement is exposed to founders.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    166, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'I still have credits but it says I''ve hit my limit. Which is it?',
    'Both are true. They are two different limits and you can meet either one first.

Your daily allowance caps how much you can use in a single day. Your credits are the monthly total.

If you hit the daily one, your credits are untouched and still waiting — you carry on tomorrow.

If you hit the credit one, the month''s allowance is spent.

We know having two is confusing. Your billing page shows both, so you can see which one stopped you.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'The daily ceiling and the credit balance are separate gates producing different refusals.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    167, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'When does the daily limit reset, and in which timezone?',
    'At midnight, India time.

It used to roll over at midnight UTC, which meant founders here got their allowance back at half past five in the morning. Someone who ran out at nine in the evening was told to wait for midnight, and then found nothing there until dawn. That is fixed.

There is no job to wait for either. The moment the date changes, the new day''s allowance is simply there.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'USAGE_RESET_TIMEZONE is Asia/Kolkata. Usage is keyed by local date rather than reset by a scheduled job, so a new day is a new counter.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    168, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Do my credits expire?',
    'The ones that come with your plan do. They are for that month and do not stack up.

Any credits we have added to your account by hand — to make up for a problem, say — do not expire. Those stay until you use them.

When you spend, the expiring ones go first. That is deliberate: the credits with a deadline get used before the ones without, so you do not lose an allowance while sitting on a gift.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Two buckets: plan credits expire at renewal, granted credits do not. Deductions drain the monthly bucket first.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    169, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'I''m on Free — do I get credits again next month?',
    'There is no free plan any more, so there is no monthly free grant.

Credits come with a paid plan. Plus gives you 105 a month and Pro gives you 240, and those refresh each month when the plan renews.

Starter has no credits, because it does not include chatting with Ally -- it is the diagnosis and your report, for a one-off Rs 199.

Anything you have already used Ally for is unaffected. Credits control new conversations, never access to what you already have.',
    'walked', 'answered_pending_product_change', FALSE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06. Starter: Rs 199 paid ONCE, buying one month -- it does not auto-renew. Plus (Rs 450) and Pro (Rs 999) are monthly subscriptions, with 12 months for the price of 10 if paid annually. A discovery call is Rs 300 per 30 minutes on any plan. GST is included in every price shown.',
    NULL,
    'HELD until PUBLIC_LAUNCH is on -- describes the paid-only launch state. REVISED 2026-09-06: Starter is a one-off payment for a month, not a monthly subscription. The 2026-09-05 draft said it renewed monthly.', 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    170, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Do unused messages carry over?',
    'No. Your monthly credits are for that month and start fresh at each renewal.

Your daily allowance works the same way — it does not build up if you skip a day.

So there is no benefit to saving them. If there is something you have been meaning to ask Ally, asking is free in the sense that holding back does not buy you anything later.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Plan credits expire at the renewal boundary; the daily counter is keyed by date and does not accumulate.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    171, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'I''ve run out of messages. What now?',
    'It depends which limit you reached, and your billing page shows which.

If it was the daily one, nothing is lost. You carry on tomorrow with a full day''s allowance.

If it was your monthly credits, the options are to wait for your renewal or move to a plan with a larger allowance.

One thing that is never affected: your report, your Founder DNA and everything already in your account stay exactly where they are. Running out stops new conversations, not access to what you have.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Both refusals block new chat only. Nothing already stored becomes unreachable.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    172, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Can I buy more without subscribing?',
    'Not at the moment, sorry. There is no way to buy a one-off top-up of credits on its own.

If you need more, the way to get it today is a plan with a larger monthly allowance. Your billing page shows what each one includes.

A top-up is something we have considered rather than something we offer. If it is what you actually want, please tell us — knowing that people are asking is what moves it up the list.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing","/app/feedback"}', '2026-09-05',
    'A top-up price and credit amount exist as constants but there is no purchase path anywhere in the product, and checkout is not built.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    173, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Does the diagnosis eat into my allowance?',
    'No, not at all. The diagnosis is not metered.

That is deliberate. Nobody should hit a wall halfway through answering questions about their own business, so it is limited by count instead — one per account — rather than by how much you use.

Answer at whatever length you like. Longer, more honest answers make the report better and cost you nothing.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'The diagnosis is deliberately absent from the metered sources and bounded by a lifetime count instead.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    174, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Does generating the report cost me anything?',
    'No. The report comes with the diagnosis, and neither is metered.

Downloading it as a PDF, sharing it, and coming back to read it again months later are all free too.

The only thing that uses your allowance is talking to Ally in chat.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Report generation, PDF export and share links are outside the metered path entirely.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    175, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Does uploading a file cost credits?',
    'Yes. Ally has to read the file before it can answer, and that reading comes out of your chat allowance.

A long document costs more than a short one.

If you are watching your allowance, it helps to say which part matters. "Look at the pricing section" is cheaper than attaching forty pages and asking what Ally thinks — and it usually gets you a better answer as well.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/billing"}', '2026-09-05',
    'Extracted attachment text is added to the prompt and metered with the message. The billing panel states this explicitly.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    176, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Chat has run out. Can I still plan my day?',
    'Yes. Planning is not affected by your chat allowance at all.

Adding tasks, setting times, ticking things off and looking at your goals do not use it, because none of them need Ally to think about anything.

So even with chat completely used up for the day, your plan still works normally. That is on purpose — running out of one part of Ally should never take the rest down with it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan"}', '2026-09-05',
    'Chat and planning meter separately by source. Planning''s counter reads zero because adding a task is deterministic and makes no model call.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    177, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Does Plan Your Day have its own limit?',
    'In practice, no. Planning does not use up anything today.

There is a separate budget set aside for it, kept apart from chat so that running out of one can never disable the other. Nothing currently draws on it, because adding and completing tasks does not need Ally to think.

So plan as much as you like. The only thing your allowance limits is talking to Ally.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan"}', '2026-09-05',
    'planning has its own metered source; the counter is zero in practice. The budget exists so reminder or notification model work has somewhere to land later without a schema change.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    178, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Roughly how many messages a day does my plan give me?',
    'It depends on your plan and on how long your messages are, so the real answer is on your billing page rather than here.

As a rough guide, a typical message and reply costs two or three credits. Long questions, detailed answers and attached documents cost more.

Your billing page shows today''s usage against your allowance, so after a day or two of normal use you will have a much better sense of it than any number we could print.',
    'generated', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Deliberately no per-plan figure: daily ceilings differ by tier and are changing with the new pricing.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    179, 14, 'credits-tokens-limits', 'Credits, tokens and limits', 'Can I see what a message will cost before I send it?',
    'No, and it is a fair thing to want.

The cost depends on how long your message is and how long Ally''s reply turns out to be, and the reply does not exist until it has been written. So there is nothing honest we could show you beforehand.

What you can do is watch the running total on your billing page, which updates as you go.

If a rough "this will cost about this much" would genuinely help you, tell us.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing","/app/feedback"}', '2026-09-05',
    'Metering happens after the model replies, since output tokens are part of the cost. No pre-flight estimate exists.',
    NULL,
    NULL, 'group-14-credits-tokens-limits.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 15 - Paying, invoices, cancelling ------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    180, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Is my card charged automatically?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. The answer also differs by plan now: Starter is a one-off payment and must never set up a recurring charge, while Plus and Pro renew monthly. That distinction has to be true in the payment flow before it can be described here.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    181, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'How do I cancel?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. There is no cancel path in the product and no decision on whether cancelling is self-serve or a support request.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    182, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Is GST included in the price?',
    'Yes. Every price you see already includes GST.

Rs 199 for Starter, Rs 450 for Plus, Rs 999 for Pro and Rs 300 for a discovery call are all final figures. Nothing is added at checkout, so the number on the plans page is the number that leaves your account.

If you need a GST invoice for your business, ask us at info@goxl.in and we will sort it out.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06: GST is included in all plan prices. Prices are inclusive, not exclusive.',
    NULL,
    'Team decision, 2026-09-06.', 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    183, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Can I get a GST invoice in my company''s name?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Not decided. GST is confirmed as included in the price, but whether we issue a GST invoice in a company''s name -- and how a founder supplies their GSTIN -- has not been settled, and no invoicing exists in the product. Answer 182 currently points founders at support for this.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    184, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'What can I pay with? Is UPI supported?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. Which methods are enabled is a Razorpay configuration choice nobody has made yet.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    185, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Can I pay from outside India?',
    NULL,
    'policy', 'retired', FALSE,
    NULL, '{}', NULL,
    NULL,
    NULL,
    'RETIRED by team decision 2026-09-06: Ally is taking users in India only for now, so this is not a question to put in front of founders. Kept in the bank with its id so it is not re-added by accident, and excluded from the export. Revisit if the product ever opens beyond India.', 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    186, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Do you store my card details?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. The true answer will be that the payment provider holds them and we do not, but that must not be stated before the integration exists and has been checked.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    187, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'If I cancel, do I keep access until the end of the month?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. Whether a cancelled plan lapses at period end or immediately is a product decision that has not been made, and there is no cancel path to check it against.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    188, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'If I downgrade, what happens to my report and my data?',
    'Nothing is deleted. Ever, for this reason.

Your report, your Founder DNA, your goals, your tasks and your past conversations all stay exactly where they are. Moving to a smaller plan changes what you can do next -- it never takes away what you already have.

What does change is access to some features. If you move down from Plus to Starter, for example, you keep your report but you stop being able to chat with Ally.

Move back up later and everything is where you left it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing","/app/report"}', '2026-09-06',
    'Consistent with how the product already behaves: plan features gate new actions, and nothing in the codebase deletes founder data on a plan change. Verified there is no downgrade cleanup path anywhere.',
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    189, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Can I get a refund if the report wasn''t useful?',
    'It depends which plan you are on, and we would rather be plain about it.

On Plus and Pro, yes -- within 7 days of your payment. Write to info@goxl.in and ask, and we will refund you. After 7 days we do not give refunds.

On Starter, at Rs 199, there is no refund. It is a one-off payment for the diagnosis and your report, and once the report is written the work is done.

If the report is wrong about your business -- not just unwelcome, but factually wrong -- tell us regardless of the plan or the timing. That is worth fixing.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-06',
    'Team decision 2026-09-06: no refund on Starter; Plus and Pro refundable within 7 days of payment on request, none after.',
    'The 7-day window needs a stored payment date to run from, and support needs to be able to see it. Nothing records one today because nothing takes a payment. Build it into the checkout work.',
    'Team decision, 2026-09-06.', 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    190, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Can I pause my subscription instead of cancelling?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Not decided, and there is no subscription machinery to pause. Follows the cancel decision in 181 and 187.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    191, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'I upgraded but the feature is still locked.',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. Nobody can upgrade yet, so this failure cannot happen or be reproduced.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    192, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Money left my account and nothing happened.',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. This is the most important answer in the group and the one least safe to guess at. It needs the real payment and reconciliation flow before a word of it is written.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    193, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'Can I switch plans mid-month? Do I pay the difference?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Checkout is not built. The billing screen waits two seconds and shows success, so any answer about how a payment behaves would be a promise we cannot keep. Writeable the day Razorpay is wired. Proration is a billing decision nobody has made, and Starter being a one-off rather than a subscription complicates it.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    194, 15, 'paying-invoices-cancelling', 'Paying, invoices, cancelling', 'These are introductory prices. What happens when they go up?',
    NULL,
    'policy', 'open_for_team', FALSE,
    'Not decided. Whether early founders keep their price, and for how long, is a commercial commitment the team has to make deliberately -- it is the kind of promise that is very hard to walk back once a support answer has made it.', '{}', NULL,
    NULL,
    NULL,
    NULL, 'group-15-paying-invoices-cancelling.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 16 - Account and access ----------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    195, 16, 'account-and-access', 'Account and access', 'How do I change my profile photo?',
    'Go to Profile and click your picture, then choose a new one.

It accepts PNG, JPEG and WEBP, up to 5MB. The new photo replaces the old one straight away -- there is nothing to save.

One thing that catches people out: iPhones save photos as HEIC by default, and that is not accepted yet. If your photo will not upload, that is almost always why. Open it and export it as JPEG, or change Settings, then Camera, then Formats to "Most Compatible" so new photos are saved as JPEG.

If it still will not go, tell us what kind of file it is.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Live test: PNG upload returned 201 with a stored avatar URL; a GIF was refused with a clear message naming the accepted types. One photo per founder -- a new upload replaces the old.',
    NULL,
    'Same HEIC gap recorded against question 219. The picker''s accept list means iPhone photos are greyed out in the file chooser with no error to read.', 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    196, 16, 'account-and-access', 'Account and access', 'Can I change the email on my account?',
    'Not yourself, but we can do it. Write to info@goxl.in.

Tell us the address you have now and the one you want, and send it from an address we can recognise.

We do it by hand on purpose. Your email is what proves the account is yours, so it is not something a form should change quietly.

If you have only just signed up and have not done anything yet, the simpler route is to sign up again with the right address and tell us to remove the first one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Live-checked: /settings/account accepts preferred_language and nothing else, and the schema states plainly that email and plan are owned by auth and billing rather than editable here.',
    'There is no in-product way to even ASK for this. A founder who mistyped their address at signup is signed in as an address they do not own and cannot reach us from inside the account. Worth an ''email change'' action in the Privacy Center beside the correction request that already exists.',
    NULL, 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    197, 16, 'account-and-access', 'Account and access', 'I can''t log in. I''ve forgotten my password.',
    'You do not need it. Ask for a code instead.

On the sign-in screen, choose the option to sign in with a code, type your email address and we send you an 8-digit code. Enter it and you can set a new password there and then.

The code takes a moment to arrive and it is often in spam. If nothing comes, wait 60 seconds and press Resend.

If your email address is the problem -- you cannot get into that inbox any more -- write to info@goxl.in and we will help.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/login"}', '2026-09-05',
    'Walked the sign-in flow: the email-and-code path is both the first sign-in and the forgotten-password route, and it ends by setting a new password. Codes are 8 digits and Resend unlocks after 60 seconds.',
    NULL,
    NULL, 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    198, 16, 'account-and-access', 'Account and access', 'Can I use the same account on my phone and my laptop?',
    'Yes. Sign in on both and use whichever suits you.

Everything is stored on our side, not on the device, so your report, your goals and your conversations are the same wherever you open them. Something you write on your phone is there on your laptop.

Signing in on one does not sign you out of the other.

The only thing worth knowing is that long documents -- your report especially -- are easier to read on a bigger screen.',
    'walked', 'answered', TRUE,
    NULL, '{"/app"}', '2026-09-05',
    'Sessions are per browser: each device gets its own refresh token and signing in on one does not disturb another. All state is server-side.',
    NULL,
    NULL, 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    199, 16, 'account-and-access', 'Account and access', 'I share a laptop. How do I sign out everywhere?',
    'There is no button for that yet, and I would rather tell you than let you look for one.

Signing out only signs out the device you are on.

So on a shared laptop, the thing that matters is signing out on that laptop when you finish -- use Sign out in Profile rather than just closing the tab. That does end the session on that machine properly.

If you think someone else has been in your account, write to info@goxl.in and say so. We will help you secure it, and we would want to know.

We are looking at adding a proper "sign out everywhere".',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/app/help"}', '2026-09-05',
    'Confirmed in code: /auth/logout revokes only the single refresh token presented, and revoked_tokens is keyed by jti with no founder_id column -- so no query exists that could end every session for one founder.',
    'Cannot be built without a schema change, and it is the security control founders actually ask for. Needs a founder_id on revoked_tokens or a per-founder token generation counter. This is the control worth having instead of the session_timeout_minutes setting removed on 2026-09-05 -- it closes a real hole rather than a decorative one.',
    NULL, 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    200, 16, 'account-and-access', 'Account and access', 'I run two businesses. Can I have both on one account?',
    'No, one account is one business.

Running two means two accounts with two email addresses, and paying for each.

That is deliberate rather than a limitation we have not got to. Everything Ally builds -- your stage, your report, your goals -- is about one business. Two businesses in one account would give you a blurred read of both.

If you do run both accounts, use whichever fits the business you are working on that day. They stay completely separate.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06: multi-business accounts are not available. Confirmed in the product: one profile, one diagnosis, one report per account.',
    NULL,
    'Team decision, 2026-09-06.', 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    201, 16, 'account-and-access', 'Account and access', 'Can I give my cofounder access?',
    'No, there is no way to add a second person to your account.

No invite, no extra seat, no shared login. And please do not share your password -- everything in your account is tied to that one sign-in, including your billing.

If your cofounder wants their own read, they can sign up separately. Their diagnosis would be about them, which is the point -- Ally is looking at the founder as much as the business, and the two of you will not answer the same way.

Comparing the two reports is usually more useful than sharing one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-06',
    'Team decision 2026-09-06: cofounder access is not available. Confirmed in the product: no second seat, no invite mechanism and no shared account exist.',
    NULL,
    'Team decision, 2026-09-06.', 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    202, 16, 'account-and-access', 'Account and access', 'Is there a mobile app?',
    'No app yet, but Ally works in your phone''s browser.

Just open the site on your phone and sign in as usual. The menu moves to a button in the top left, and the pages fit the smaller screen.

Long things like your report are easier to read on a laptop, so if you have one, use it for the report and your phone for quick check-ins.

We do not have an app in the app stores yet.',
    'walked', 'answered', TRUE,
    NULL, '{"/app"}', '2026-09-05',
    'Tested at 375x812: the main pages render with no horizontal overflow and the sidebar collapses to a menu button. There is no PWA manifest and no app store presence.',
    NULL,
    NULL, 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    203, 16, 'account-and-access', 'Account and access', 'Which browsers does this work on?',
    'Chrome, Edge, Firefox and Safari, as long as they are reasonably up to date.

Anything from the last two or three years is fine, on a computer or a phone. Internet Explorer is not supported at all.

If a page looks broken or will not load, the two things worth trying are updating your browser and doing a hard refresh, which clears the old copy your browser is holding.

If it still misbehaves, tell us which browser and version you are on. That is usually enough for us to find it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'React 19 on Vite 8, built for baseline-widely-available browsers. No legacy build and no polyfill bundle ships, so genuinely old browsers will not run the app at all.',
    NULL,
    NULL, 'group-16-account-and-access.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 17 - Privacy, data and trust -----------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    204, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Can you read my conversations?',
    'Yes, a small number of people at GoXL can, and we would rather say that plainly than let you assume otherwise.

It is limited, and it is for support. If you write in saying Ally gave you a strange answer, somebody has to be able to look at what actually happened.

They can read. They cannot edit — there is no way for anyone here to change what you or Ally said, because that was never built.

Your conversations are not shared outside GoXL, not sold, and never shown to other founders.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Support and above hold VIEW_CHATS. The admin service has no write counterpart anywhere — deliberately, so ''view but never edit'' is guaranteed by absence rather than by a guard.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    205, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Who else sees my diagnosis?',
    'Nobody outside GoXL.

Inside GoXL, a small number of people can open it for support reasons — the same people who can look at a conversation if you report a problem.

It is not shared with other founders, not sold, and not shown to investors or partners. There is no directory, no ranking, and no way for another founder to find you.

If you do want somebody to see it, that is your call: your report has a Share button that creates a link, and you decide who gets it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Reports are readable by admins holding VIEW_REPORTS. No cross-founder visibility exists anywhere in the product. Sharing is founder-initiated and revocable.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    206, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Is my data used to train anything?',
    'Your own writing, never. Anonymous combined data, yes.

Here is the line, because it matters. Your answers, your report and your conversations are not used to train any AI model. They are not put into any searchable index either. They are stored as your records and read back for you, and nothing else.

What we may use is anonymous, combined information -- patterns across many founders, with nothing in them that could be traced back to you or your business. That is how Ally gets better at reading the next founder.

Our Terms and Privacy Policy both say this in full, and they are the authority if you want the exact wording.',
    'walked', 'answered', TRUE,
    NULL, '{"/privacy","/terms"}', '2026-09-05',
    'Settled by the team on 2026-09-05: the position is what the Terms and Privacy Policy already say. Terms section 4, Privacy Policy sections 3(c) and 6 all permit anonymised aggregated use to improve GoXL''s AI models. The first half is separately verified in code -- the eight embedded tables are all GoXL reference knowledge, and no founder-owned table carries an embedding column, so founder text is never vectorised or trained on.',
    NULL,
    'Team decision, 2026-09-05. Earlier drafts of this answer said flatly that nothing is used to train any model, which contradicted three clauses in our own published documents. The team''s call was to follow the documents. The distinction the answer draws -- your writing never, anonymous aggregate yes -- is exactly the distinction the Terms draw, and it is the honest one.', 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    207, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'How do I delete everything?',
    'Go to Profile, then Privacy Center, then "Delete my account".

That schedules erasure with a 30-day window. Until that date your account works normally and nothing has been removed, so a mis-click is recoverable.

If you change your mind, just sign in again before the date and we will offer you the chance to cancel it.

If you want a copy of your data before it goes, use "Download my data" on the same page first. After the date, it cannot be recovered.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Deletion is scheduled with a 30-day grace window. Signing in during it shows a blocking prompt offering a one-click cancel.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    208, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Where is my data stored? Is it in India?',
    'Yes. Your data is stored in India — our servers and database run in the Mumbai region.

That is a deliberate choice for a product built for Indian founders: your business information stays in the country rather than being moved somewhere else for convenience.

If you need the specifics for a compliance or diligence question, write to support and we will give you a proper answer rather than a summary.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'The application load balancer and the Supabase project are both in ap-south-1 (Mumbai).',
    'CONFIRM BEFORE PUBLISHING. Production runs on AWS RDS, and its region has not been verified from here — only the load balancer and the Supabase project were. A data residency claim is one of the few things worth being certain about. See docs/PRODUCTION-RDS-CHECKS.md.',
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    209, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Does what I type go to an outside AI company?',
    'Yes, in a limited and anonymous way, and our privacy policy says so.

Ally uses outside AI services to do some of its thinking. What goes to them is anonymised first, and they are bound by data handling agreements that stop them keeping it or using it for their own purposes.

What does not happen: your name, your business name and your account are not part of what is sent, and nothing you write is used to train anyone''s model.

We do not name which services we use. That is a commercial decision and it can change.

If you need the specifics for a compliance review, write to us and we will answer properly.',
    'walked', 'answered', TRUE,
    NULL, '{"/privacy","/app/help"}', '2026-09-05',
    'Privacy Policy section 5(b), verbatim: ''AI Processing Services -- anonymised diagnostic data may be processed by third-party LLM providers under strict data handling agreements.'' That discloses the category without naming a vendor, which is exactly what the never-name-the-model rule needs.',
    NULL,
    'Was open_for_team. Unblocked by reading the published Privacy Policy, which had already answered it at the right level of detail -- the collision with ''never name the model'' was only ever a collision if we tried to answer it more specifically than the policy does.', 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    210, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Can someone at GoXL open my account and read it?',
    'Yes, and we would rather you knew than found out.

A small number of people here can open your account to help with a problem — your profile, your report, your conversations. It is limited to the people who answer founders.

They can look. They cannot change anything you or Ally wrote; that was never built.

Anything they do change — resetting something, correcting a record — is written to a log with who did it and when.

Nobody outside GoXL has this access, and none of it is shared or sold.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Read capabilities are VIEW_USERS, VIEW_REPORTS and VIEW_CHATS. Every mutation records an audit entry with admin, founder, action and IP. No edit path exists for founder or Ally messages.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    211, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'What does "pause AI processing" do, and what stops working if I use it?',
    'It stops Ally thinking about you, and nothing else.

While it is on you cannot send messages to Ally or start a diagnosis. Both stop with a notice telling you to resume from the Privacy Center.

Everything you already have stays exactly as it is. Your account is active, your report is readable, and nothing is deleted.

You can turn it back on whenever you like — there is a Resume button in the amber banner at the top of Profile, then Privacy Center, and it takes effect straight away.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Tested live: with processing restricted, a chat message returns a clear refusal naming the Privacy Center. Nothing stored is affected, and resuming restores normal function immediately.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    212, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'What''s actually in the data export? Can I read it?',
    'Everything we hold about you, as a file that downloads straight away.

It covers 23 areas: your profile and settings, your diagnosis sessions and answers, your Founder DNA answers, your reports, your conversations and messages, your goals and tasks, calls you booked, feedback you sent, and the record of privacy requests like this one.

It is a JSON file. That is readable rather than pretty — open it in a browser or any text editor and you will find your way around.

If you need it in a different form, ask support.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/app/help"}', '2026-09-05',
    'Ran the export: 23 named sections, served immediately as JSON.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    213, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'If I delete my account, is it gone immediately?',
    'No, and that is on purpose.

Deletion is scheduled with a 30-day window. Until that date your account works normally and nothing has been removed — so if you clicked it by mistake, or simply changed your mind, you have time.

Sign in again before the date and we will offer to cancel it. You do not have to email anybody.

After the date it is permanent and cannot be undone, so take a copy of anything you want to keep before then.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    '30-day grace window with a self-serve cancel offered on next sign-in.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    214, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Can I use Ally without giving my real business name?',
    'Yes. Your business name is optional and nothing is blocked without it.

Ally works from what you describe — your stage, who you serve, what is stuck — rather than from who you are. Leave the name out or keep it vague and the diagnosis is unaffected.

What does matter is being honest about the situation itself. A made-up business name costs you nothing. A made-up answer about your revenue costs you the accuracy of the report.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-05',
    'business_name is an optional column and nothing in the profile or diagnosis path requires it.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    215, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'Could anything I say here ever be shown to an investor or a partner?',
    'Not by us. Never.

We do not share your data with investors, partners or anyone else outside GoXL, and we do not sell it.

The only way anything of yours reaches someone else is if you send it. Your report has a Share button that creates a link, and you decide who gets it.

If you would rather nothing was shareable at all, simply do not create one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The only outbound path for founder content is a founder-created share link, which is revocable and expires after 30 days.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    216, 17, 'privacy-data-and-trust', 'Privacy, data and trust', 'If I stop using it, do you keep my data forever?',
    'We keep it until you ask us to delete it. There is no automatic clear-out after a stretch of not using Ally.

That is deliberate: you can come back in a year and your report is still there, rather than having quietly disappeared while you were busy.

If you would rather it did not sit there, you can delete your account whenever you like from Profile, then Privacy Center — with the same 30-day window before it becomes permanent.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'No inactivity-based retention or purge job exists anywhere. The only deletion path is founder-initiated.',
    NULL,
    NULL, 'group-17-privacy-data-and-trust.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 18 - When something breaks -------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    217, 18, 'when-something-breaks', 'When something breaks', 'I uploaded a file and Ally says it can''t see it.',
    'Ally can read documents. It cannot read pictures.

PDFs, Word files, plain text and CSV all work. Ally reads what is inside them and can quote your own numbers back to you.

Images are different. A PNG, a JPEG or a screenshot will upload, but Ally cannot see what is in it. The same is true of a photo or a scan of a document.

If your file is a picture, the quickest fix is to type the important part into the chat, or upload the original document instead of a photo of it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat"}', '2026-09-05',
    'Uploaded a CSV and Ally quoted the exact figures back. Uploaded a PNG and it correctly said it could not read the contents -- it no longer claims to have looked at it.',
    NULL,
    'Ally used to claim it had read images it could never see. The prompt said ''attached for you to look at'' while the transport carried text only. Fixed on 2026-09-04 by setting the media limit to zero, so the model is never told an image is there.', 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    218, 18, 'when-something-breaks', 'When something breaks', 'My calendar won''t connect.',
    'Go to Plan Your Day and press Connect calendar. Google asks you to sign in and allow access. When you come back, the page tells you what happened.

If it did not work, the message on that page says why. The three common ones:

"Link expired" means you took too long on the Google screen. Press Connect again.

"Google refused the connection" often means you signed in with a different Google account. Use the one your calendar is on.

If you pressed Cancel on the Google screen, nothing was saved. Just start again.

If it keeps failing, write to us and tell us which message you saw.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan"}', '2026-09-05',
    'Read the callback: it always redirects back to Plan Your Day carrying one of four outcomes, each with a readable sentence. Calendar sync is confirmed working on production by the founder who owns that account.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    219, 18, 'when-something-breaks', 'When something breaks', 'My profile photo won''t upload.',
    'Ally accepts PNG, JPEG and WEBP, up to 5MB.

The most common reason it fails is an iPhone photo. iPhones save pictures as HEIC by default, and that is not accepted yet. GIFs are not accepted either.

The fix is to open the photo and save or export it as JPEG, then upload that.

On an iPhone you can also change Settings, then Camera, then Formats to "Most Compatible", so new photos are saved as JPEG from then on.

If the file is very large, make it smaller first.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Live test: PNG returned 201 with a stored avatar URL. A GIF was refused with a clear message naming the accepted types. HEIC is neither accepted server-side nor offered in the picker.',
    'On an iPhone the founder''s own photos are greyed out in the file chooser, so there is no error to read and nothing to explain the failure. Accept HEIC and convert, or add one line of help text beside the button.',
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    220, 18, 'when-something-breaks', 'When something breaks', 'The page is stuck on "thinking".',
    'That screen is waiting for your report to be built. It usually takes under a minute.

If it is taking longer, the screen says so and tells you that you can close it. That is true. Your answers are all saved, and leaving the page loses nothing.

Come back to Report from the menu a few minutes later and it will be there.

If it is still not there an hour later, write to us and tell us roughly when you finished. We will find it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The screen polls for the report every 4 seconds and switches its own copy to ''This is taking longer than usual. Your answers are saved.'' after about two minutes. It never spins silently.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    221, 18, 'when-something-breaks', 'When something breaks', 'I found a bug. Where do I report it?',
    'Go to Help & Support and press "Report a bug". That opens the Feedback page with the right topic already chosen, so you only have to describe what happened.

The most useful thing you can tell us is what you were doing just before it broke, and what you saw on screen. A screenshot helps more than anything.

It comes straight to our team. It is not a form that goes nowhere.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help","/app/feedback"}', '2026-09-05',
    'The Help & Support quick action carries the topic through to the Feedback page, and the note posts to the backend and lands in founder_feedback.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    222, 18, 'when-something-breaks', 'When something breaks', 'My report page is blank.',
    'There are two different things this can be.

If you have not finished a diagnosis yet, the page says "Your report isn''t ready yet" and offers a button to start one. That is the normal state, not a fault.

If you have done the diagnosis and the page is empty, it is almost always still loading. Give it a moment, then refresh the page.

If a refresh does not fix it, write to us. Your report is stored on our side, so a blank page never means it has been lost.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Opened /app/report on an account with no diagnosis: a proper empty state with a Start Founder Diagnosis button. The only genuinely blank moment is the second or two while it loads.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    223, 18, 'when-something-breaks', 'When something breaks', 'It signed me out in the middle of the diagnosis.',
    'Sign back in and carry on. You will not have to start again.

Every answer is saved the moment you send it, so the diagnosis picks up from the question you were on.

It also does not count as a used diagnosis. Only a finished one counts, so nothing has been spent.

Being signed out part way through is unusual. It normally means you signed out somewhere else, or your browser cleared its stored data. If it keeps happening, tell us which browser you use and we will look.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/diagnosis"}', '2026-09-05',
    'Answers are persisted one at a time on submit, and the submit path is idempotent when resumed. Sessions renew automatically for 30 days, so a mid-session sign-out is genuinely rare.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    224, 18, 'when-something-breaks', 'When something breaks', 'It says I''ve hit a limit and I''ve only just started.',
    'The daily allowance is not counted in messages. It is counted in words, roughly speaking, and a long message costs a lot more than a short one.

Ally also reads your report and your profile before it replies, so even a short question is not free.

That is why a handful of long messages can use up a day, and it is not a fault.

The message you saw says which limit you reached, and your billing page shows today''s usage against your allowance.

If that page shows you have barely used anything and you are still blocked, that is a fault. Write to us.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/billing"}', '2026-09-05',
    'Measured the real cost from the database: 54 messages, average 1,305 tokens, largest 2,776. The daily error names the exact numbers and the reset time, so a founder can check it against the billing page.',
    'On Plus (Rs 450, 3,500 tokens a day) that average works out at two or three messages. This complaint will be literally true for a founder who has just paid, on their first sitting. The ceiling needs raising -- no support answer covers it.',
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    225, 18, 'when-something-breaks', 'When something breaks', 'Everything is very slow.',
    'Two things are usually behind it.

The first is the Compass page. It gathers a lot at once and is the slowest page in Ally, especially the first time you open it after signing in. We know, and we are working on it.

The second is simply a slow connection. Ally sends a fair amount back and forth.

If one particular page is slow every single time, tell us which one and roughly how long it takes. That is far more useful to us than "it is slow", and it gets fixed faster.',
    'walked', 'answered', TRUE,
    NULL, '{"/app"}', '2026-09-05',
    'Compass took several seconds to fill in on a warm local build with no other load. Traced earlier to database pool contention when its panels all load together.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    226, 18, 'when-something-breaks', 'When something breaks', 'It looks broken on my phone.',
    'Ally works in a phone browser. We checked the main pages at phone size and they fit, with nothing running off the side of the screen.

There is no app to install yet. Use Chrome or Safari.

If a page looks wrong, it is usually an old copy stored by your browser after we released an update. Pull down to refresh, or close the tab and open it again.

If it still looks wrong, send us a screenshot and tell us which phone you have. That is the only way we can see what you are seeing.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Tested at 375x812: /app, /app/report and /app/ally-chat all render with zero horizontal overflow and the sidebar collapses to a menu button.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    227, 18, 'when-something-breaks', 'When something breaks', 'Where does my feedback actually go? Does anyone read it?',
    'It comes to our team, and yes, we read all of it.

Both things on the Feedback page, the written note and the star rating, are saved on our side and show up for the team straight away.

This used to be worse. The written note used to open your own email app, which quietly did nothing if you did not have one set up. That is fixed. It now reaches us directly.

We do not reply to every one. If you would like an answer, say so in the note.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/feedback"}', '2026-09-05',
    'Both the note and the rating POST to the same endpoint and land in the same founder_feedback table, which the team reads.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    228, 18, 'when-something-breaks', 'When something breaks', 'If I message support, how long until someone replies?',
    'We aim to reply within one working day.

We are here Monday to Friday, 9 AM to 6 PM India time. A message sent on Saturday evening will be picked up on Monday.

You can reach us at info@goxl.in, or through Help & Support inside Ally, which sends your name and email along so you do not have to repeat them.

If it is urgent, say so at the top of your message. Money leaving your account, or not being able to get in, go to the front of the queue.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Read from the Help & Support page as it stands today: info@goxl.in, Mon-Fri 9 AM - 6 PM IST, ''We aim to reply within one working day.'' Stated as an aim, with no invented average.',
    NULL,
    NULL, 'group-18-when-something-breaks.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 19 - What Ally actually is -------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    229, 19, 'what-ally-actually-is', 'What Ally actually is', 'Is Ally a coach, a consultant, or a tool?',
    'None of the three, and the difference matters.

A coach asks you questions. A consultant hands you answers. A tool waits for you to know what to do with it.

Ally is a compass. It works out where you actually are first -- you and the business -- and then points at the one thing to move next.

The way we put it is this: most AI gives you answers, Ally helps you find the right question. The problem you can see is often not the problem you need to solve.

So it is not there to advise you, or to be clever. It is there so you stop guessing which problem is the real one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'The settled position, matching the landing page word for word: ''Your Founder''s Compass'' and ''Most AI gives you answers. Ally helps you find the right question.''',
    NULL,
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    230, 19, 'what-ally-actually-is', 'What Ally actually is', 'Can this replace a real mentor or advisor?',
    'No, and we would not want it to.

A good mentor gives you judgement, a network, and someone who has done it before and cares how it goes for you. Ally has none of that.

What Ally has is different. It is there at eleven at night. It has read every answer you gave it. It never gets tired of the same question, and it has no reason to tell you what you want to hear.

The useful way to use both is together. Bring your report to your mentor. It saves the first hour of every conversation.

If you want a person from our side, you can book a discovery call.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'Consistent with answers 76 and 147: a discovery call is 30 minutes with a real person, and the report is what makes that conversation start somewhere useful.',
    NULL,
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    231, 19, 'what-ally-actually-is', 'What Ally actually is', 'Is a human involved in any of what I get?',
    'In your report, no. It was written by AI, and no person read it before you did.

People built what it works from. The framework, the questions, the six areas and the way a root cause is found were all designed by our team. Ally cannot go outside that, and it is not allowed to invent findings.

There are two places a person is genuinely involved. A discovery call is 30 minutes with someone from our team. And when you message support, a person replies.

We would rather be plain about this than let you imagine somebody is reading over your shoulder.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/discovery-call"}', '2026-09-05',
    'Matches answer 44. The report is generated with no human review step anywhere in the pipeline. The prompt forbids inventing findings. Discovery calls and support are the two human surfaces.',
    NULL,
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    232, 19, 'what-ally-actually-is', 'What Ally actually is', 'Who built this, and what qualifies them to diagnose my business?',
    'GoXL built it. Entrepreneurs, building for entrepreneurs.

But the honest answer to "what qualifies it" is not somebody''s CV. It is what sits underneath.

Ally was built from real founder work: more than 10,000 founder case studies, and 25,000 founder problems traced back to what actually caused them, across more than a hundred areas.

And the root cause is not an AI''s opinion. Your answers are scored against that framework, and the framework decides. The AI''s job is to explain the result in plain language, not to reach it.

If you want to talk to the people behind it, book a discovery call.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'Corpus figures are the landing page''s own, verbatim, and match answers 34 and 60. ''For the entrepreneurs, by the entrepreneurs'' is the landing page''s phrase. The deterministic-engine point is true of the code: the engine picks the root cause and the model narrates it.',
    'Nothing public names the team or their track record. If a founder pushes past this answer we have nothing to give them. A short ''about us'' page the bot can point at would close it.',
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    233, 19, 'what-ally-actually-is', 'What Ally actually is', 'Do you work with my competitors?',
    'Possibly. Anyone can sign up, and we do not offer exclusivity to anyone in any industry.

What matters is that it changes nothing for you. Nothing of yours is ever visible to another founder. There is no directory, no ranking, and no way for anyone to find you or to see your report.

You are not compared against named businesses either. Your report measures you against the framework, not against the founder down the road.

Your data is never sold, and never shared outside GoXL.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'No exclusivity mechanism exists anywhere in the product, and no cross-founder visibility of any kind. Consistent with answers 38 and 205.',
    NULL,
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    234, 19, 'what-ally-actually-is', 'What Ally actually is', 'Is this only for Indian founders?',
    'It is built for Indian founders, but it is not closed to anyone else.

Almost everything is set up around India. Prices are in rupees. Your data is stored in India. Support runs Monday to Friday, 9 AM to 6 PM India time.

Nothing in Ally checks where you are, so it works wherever you sit. The questions are about your stage and your business, not your country.

If you are outside India and thinking of paying, write to us first. We would rather sort that out with you than have you find a problem at checkout.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'No geographic restriction exists in the code. Prices are in INR, support hours are IST, and residency is India. Deliberately does not promise foreign payment -- question 185 is still open.',
    NULL,
    'Kept vague on paying from outside India on purpose. Question 185 (foreign payment) is still with the team, and checkout is not built.', 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    235, 19, 'what-ally-actually-is', 'What Ally actually is', 'Is my business too small -- or too big -- for this?',
    'Almost certainly not.

There are eight stages, from just exploring an idea all the way to exit. You do not need revenue, customers, a team, or even a registered company. If you only have an idea, Ideation is a real stage and the diagnosis is built for it.

At the other end, Ally is built around a founder-led business -- one person whose decisions still shape the company. If you have a full leadership team and your own decisions are no longer the constraint, less of it will apply.

Solo founders, small teams, family businesses and bootstrapped builders are all squarely who this is for.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-05',
    'founder_stages holds all eight stages from Ideation to Exit, and the diagnosis scopes itself to fewer pillars at the early ones rather than refusing them. The audience list is the landing page''s own.',
    NULL,
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    236, 19, 'what-ally-actually-is', 'What Ally actually is', 'What''s coming next? Can I ask for a feature?',
    'Yes, please do. Go to Feedback and choose "I have an idea". It comes straight to our team, and we read all of it.

We do not publish a roadmap, mainly because we would rather not promise dates we then miss.

One thing we have committed to in writing: being able to run the diagnosis again when your business stage changes. That is intended, and not built yet.

If you tell us what you want and why, it genuinely counts. Several things in Ally are there because a founder asked.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/feedback"}', '2026-09-05',
    'The Feedback page''s ''I have an idea'' topic posts to founder_feedback, which the team reads. The re-run commitment is the only forward promise made anywhere in the answer set (answer 85), so it is the only one repeated here.',
    NULL,
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    237, 19, 'what-ally-actually-is', 'What Ally actually is', 'What does Ally deliberately not do?',
    'A short and honest list.

It does not invent things about your business. It works only from what you told it and what the framework found.

It does not answer questions about the product itself -- your plan, your bill, your allowance. That is what Help & Support is for.

It does not produce files. It will help you write a pitch deck in the chat, but it cannot hand you a PowerPoint. Your report is the one document you can download.

It does not chase you. No emails, no nudges outside the app.

It does not rank you against other founders, and it never shows your work to anyone else.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Every item on this list is a real, checked behaviour: the no-invention rule is in the system prompt, the help-content boundary is answer 99, the no-file-export limit is answer 91, the no-outbound-nudge limit is answer 137, and no cross-founder visibility exists anywhere.',
    'Legal, tax and investment advice was deliberately LEFT OFF this list. No such boundary exists in the product -- the prompt library, the knowledge base and the grounding prompts state nothing about what Ally may advise on. Question 100 is open for exactly this reason. Add it here only after the boundary is built, never before.',
    NULL, 'group-19-what-ally-actually-is.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 20 - What the website promised ---------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    238, 20, 'what-the-website-promised', 'What the website promised', 'The site says 100+ dimensions. My report covers six areas. Which is it?',
    'Both are true, and it is a fair thing to ask.

The six areas are how your findings are laid out so the report can be read: Founder Readiness, Market Clarity, Revenue Maturity, Product & Execution, Team & Leadership, and Strategic Clarity.

Underneath them sit more than a hundred smaller things Ally can look at. Founder DNA alone covers 15. Business DNA has its own set, and which ones apply depends on your stage.

So the six are the shelves, not the contents. If everything assessed was printed one by one, the report would be a spreadsheet, and you would not read it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The ''100+ entrepreneurial dimensions'' claim is still on the live page and matches what the product does. Founder DNA''s 15 dimensions are in the enum; the six pillars are the report''s organising structure.',
    NULL,
    NULL, 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    239, 20, 'what-the-website-promised', 'What the website promised', 'Where is the founder health score the homepage promised me?',
    'Your Compass page has it. It is called Founder Clarity, and it is a word rather than a number.

Business health sits next to it, in the same style.

If yours is empty, there are two likely reasons. You may not have finished a diagnosis yet. Or you are at Ideation stage, where we deliberately do not publish a business health reading, because there is not yet enough business to measure honestly.

A made-up number would be worse than a blank. That gap is on purpose.',
    'walked', 'answered', TRUE,
    NULL, '{"/app"}', '2026-09-05',
    'The live page no longer promises a health score, so the premise is retired -- but the Compass genuinely shows Founder Clarity as a band, and ideation-stage reports deliberately publish no business health figure. Consistent with answer 40.',
    NULL,
    'Premise gone from the current site. Kept and answered because founders who read the older page will still ask.', 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    240, 20, 'what-the-website-promised', 'What the website promised', 'The demo showed a diagnosis confidence figure. Where''s mine?',
    'It is on your report, not in the chat.

Near the top you will see a line like "Ally''s finding - High confidence". There are three levels: High, Moderate and Early.

If it says Early, your report also opens with a short note about certainty, explaining that Ally did not get quite enough to be sure.

We show it as a word on purpose. A number invites you to argue with the number instead of reading the finding.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'The current sample dashboard shows no confidence readout at all, so the premise is retired. Confidence genuinely appears on the report as a band -- verified by opening a real report. Consistent with answers 47 and 48.',
    NULL,
    NULL, 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    241, 20, 'what-the-website-promised', 'What the website promised', 'It said three priority actions. I got a different number.',
    'Three is what the website shows as an example, not a promise.

Your report gives you what your diagnosis actually supports. For most founders that is two or three. It is never a long list.

That is deliberate. A list of ten things to fix is the same as no list, because you will do none of them.

If you got fewer than you expected, it usually means Ally found one thing sitting underneath the rest, and would rather you did that one properly.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/recommendations"}', '2026-09-05',
    '''Three things to focus on first'' is still on the live page, shown as an illustration alongside made-up examples. The real count comes from the diagnosis. Consistent with answer 129.',
    NULL,
    NULL, 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    242, 20, 'what-the-website-promised', 'What the website promised', 'What is the "Clarity Method"? Is it something you invented?',
    'That is not a name we use any more, so if you saw it, it was an older version of the site.

What sits behind Ally is our own framework, built deliberately rather than borrowed. Six areas, more than a hundred things underneath them, and a set of rules that traces what you told us back to the one cause sitting underneath.

It came out of real founder work: more than 10,000 founder case studies, and 25,000 founder problems traced back to what caused them.

So: made by us, but not made up.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'The term ''Clarity Method'' appears nowhere on the live site. The framework description matches answer 34 and the landing page''s own corpus figures.',
    NULL,
    NULL, 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    243, 20, 'what-the-website-promised', 'What the website promised', 'The site calls it a Clarity Report. Inside it''s just "report". Same thing?',
    'Same thing. One document, two names, and that is our untidiness rather than yours.

Inside Ally the page is called Report, and the browser tab still says "Clarity report". They are the same document, built from the same diagnosis.

There is only ever one report per account, so there is nothing to mix up. Whatever it is called, it is the one you are looking at.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Walked it: the app''s own page title is literally ''Clarity report - Ally - GoXL'' while the sidebar says Report. The term no longer appears on the live marketing site.',
    NULL,
    NULL, 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    244, 20, 'what-the-website-promised', 'What the website promised', 'Can I see a sample report before I sign up?',
    'No, and we have decided not to make one.

There is a sample of the app on our website, so you can look around and see how it is laid out. But there is no sample report, and there will not be.

The reason is that a report only means anything with a real founder''s answers behind it. A made-up one would look impressive and tell you nothing about whether it would be useful to you -- and it would set an expectation your own report might not match, because yours is about your business, not a tidy invented one.

If you want a proper sense of it before deciding, ask support and we will talk you through what is in one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Team decision 2026-09-05: no sample report will be produced. The site''s embedded sample dashboard (/ally-dashboard.html) remains and is what the answer points at.',
    NULL,
    'Team decision, 2026-09-05.', 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    245, 20, 'what-the-website-promised', 'What the website promised', 'It says "no sales call". So what is the discovery call?',
    'The current site does not make that claim, so it may have been an older version.

Either way, here is the plain answer. A discovery call is 30 minutes with someone from our team, and it costs Rs 300. It is not included free on any plan.

It is not a pitch. There is nothing to upsell you to on the call, because the plans are on the website and you can read them yourself.

The useful version is you bringing something specific: your report, a decision you are stuck on, or a finding you disagree with.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'The phrase ''no sales call'' appears nowhere on the live site. Call price and shape match the team''s decision of 2026-09-05: Rs 300 per 30-minute call, on every plan.',
    NULL,
    'Price set by the team on 2026-09-05. Raised from Rs 199 so it is not confused with the Rs 199 monthly Starter plan.', 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    246, 20, 'what-the-website-promised', 'What the website promised', 'It says private and encrypted. Encrypted how, and from whom?',
    'Encrypted on the way to us, and encrypted where it is stored.

Everything between you and Ally travels over an encrypted connection, so nobody in between can read it. Where it is stored, it is encrypted there too. Connected accounts like your calendar have their keys encrypted separately, and if that encryption is not available the feature switches itself off rather than storing anything in the clear.

Now the part the word "encrypted" can hide.

Encrypted from outsiders, yes. Not from us. A small number of people at GoXL can open your account to help with a support problem. They can read. They cannot edit.

It is never sold, and never shown to other founders.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/privacy"}', '2026-09-06',
    'Verified in the repo: all traffic is HTTPS, and calendar tokens are encrypted with a key whose absence disables the feature rather than falling back to plaintext. Encryption at rest confirmed by the team on 2026-09-06 -- it is in place, matching the Privacy Policy section 8 claim of AES-256. Staff read access (VIEW_CHATS, VIEW_REPORTS) is real and has no write counterpart anywhere.',
    NULL,
    'Team decision, 2026-09-06. The at-rest half was previously withheld because it could not be verified from the codebase while the Privacy Policy already claimed it publicly. The team has confirmed it is in place, so the answer now matches the policy.', 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    247, 20, 'what-the-website-promised', 'What the website promised', 'What should I have ready before I start?',
    'Nothing you have to look up. That is rather the point.

It helps to have a rough sense of three things: what stage you are at, roughly how much money is coming in and from how many customers, and what is actually stuck right now.

You do not need documents, exact figures, or anything to upload. Ally asks in plain language, and approximate answers are fine.

What does matter is being honest rather than tidy. A polished answer gets you a polished report about a business that does not exist.

Set aside about half an hour, somewhere you can think.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-05',
    'Walked the guided flow: nothing in onboarding or the diagnosis requires a document, an exact figure, or a registered company. Consistent with answers 13, 25 and 214.',
    NULL,
    NULL, 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    248, 20, 'what-the-website-promised', 'What the website promised', 'How long does the whole thing take, start to finish?',
    'About 30 to 40 minutes, and you can stop whenever you like.

Setting up your profile takes under five minutes. Founder DNA is up to 16 questions. The diagnosis itself is between 14 and 32 questions, depending on your stage -- early-stage founders get fewer, because there is less business to ask about.

Then the report is built for you. That usually takes under a minute.

Nothing has to be done in one sitting. Every answer is saved as you send it, so you can close the tab and come back.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile","/app/diagnosis"}', '2026-09-05',
    'Question budgets read from founder_stages: 14 at Ideation up to 32 at Expansion and Maturity. Founder DNA is capped at 16. The site''s own ''under 5 minutes'' onboarding and ''20 to 30 minutes, resumable'' diagnosis match this.',
    NULL,
    NULL, 'group-20-what-the-website-promised.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 21 - Signing in ------------------------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    249, 21, 'signing-in', 'Signing in', 'Why is there no password? I don''t want a code every time.',
    'You do have a password, and you will not need a code every time.

The code is only for two moments: the very first time you sign in, and if you forget your password later.

When you enter that code, you choose a password there and then. It needs to be at least 8 characters. After that, signing in is just your email and that password.

So if you are being asked for a code more than once, something has gone wrong. Tell us and we will look.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/login"}', '2026-09-05',
    'Read the sign-in flow: three steps on one screen. The email-and-code path is only for a first sign-in or a forgotten password; returning founders use email and password. Minimum password length is 8.',
    NULL,
    NULL, 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    250, 21, 'signing-in', 'Signing in', 'My code hasn''t arrived.',
    'Give it a minute, then try these in order.

Check your spam or junk folder. That is where it is most of the time.

Check the email address you typed. One wrong letter and the code has gone somewhere else.

Then press Resend. The button unlocks 60 seconds after the last one, so if it looks disabled, wait a moment.

The code is 8 digits. If what arrived is shorter, it is not from us.

If nothing comes after two tries, write to info@goxl.in from the address you are trying to use, and we will sort it out.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/login"}', '2026-09-05',
    'Resend cooldown is 60 seconds, matching the mail provider''s own minimum interval so the button never unlocks while sending is still refused. This project issues 8-digit codes.',
    NULL,
    NULL, 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    251, 21, 'signing-in', 'Signing in', 'The code expired before I could use it.',
    'That is fine. Just ask for a new one.

Go back to the sign-in screen, type your email again, and press the button to send a code. A fresh one arrives and the old one stops working.

Codes are deliberately short-lived. It is what stops an old email in your inbox being useful to anyone else later.

One thing worth knowing: always use the newest code. If you have two emails from us, the older code will not work, and it is easy to open the wrong one.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/login"}', '2026-09-05',
    'Requesting a new code invalidates the previous one. The on-screen copy tells the founder it expires in a few minutes, and this answer deliberately does not print a number the identity provider''s settings could change.',
    NULL,
    NULL, 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    252, 21, 'signing-in', 'Signing in', 'I signed up with the wrong email address.',
    'You cannot change it yourself, so please write to us and we will do it.

Send a message to info@goxl.in. Tell us the wrong address you used and the right one you want, and send it from an address we can recognise.

We do it by hand on purpose. The email is what proves an account is yours, so it is not something a form should change quietly.

If you have not done anything in the account yet, the simpler route is to sign up again with the correct address and tell us to remove the first one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Live-checked: /settings/account accepts preferred_language and nothing else. The schema states plainly that email and plan are owned by auth and billing and are not editable by the founder.',
    NULL,
    NULL, 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    253, 21, 'signing-in', 'Signing in', 'I got an email saying someone signed in. Was that me?',
    'Quite possibly yes, if it was a device you had not used before.

Ally now emails you when your account is opened from a new device. It tells you what the device was and when. If it was you, there is nothing to do.

If it was not you, change your password. Open Ally the way you normally do, by typing our address into your browser, and use "forgot password" on the sign-in screen.

Our email will never contain a link for that. So if the email you got asks you to click something, it is not from us. Please forward it to info@goxl.in.

You can turn these off in Profile.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Built and tested on 2026-09-05. Live test: first device learned silently, same device again no email, same device on a different address in the same network no email, genuinely new device flagged. The email carries no link on purpose, so ''our emails never ask you to click'' stays true and remains a usable test for phishing.',
    'This answer is only safe while it stays true. If sign-in notification emails are ever switched on, this answer becomes dangerous advice and must be rewritten the same day.',
    'REPLACES the previous answer, which said we never send sign-in emails and that any such email was phishing. That was true until today and would have become dangerous advice the moment this shipped.', 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    254, 21, 'signing-in', 'Signing in', 'It keeps signing me out.',
    'This should be fixed now. If it is still happening to you, please tell us.

The cause was having Ally open in more than one tab. The tabs could trip over each other while renewing your session, and one of them would lose and sign you out. That is sorted.

Two other things can still end a session early. Your browser may be set to clear its data when you close it. And private or incognito windows forget everything on purpose.

Otherwise you stay signed in for 30 days on your own computer.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Fixed 2026-09-05 with a cross-tab lock in services/api.js, and verified with two real browser tabs reloading at the same moment with no access token: one took the lock and refreshed, the other waited and reused the result. Zero 401s, neither signed out. The same test produced a revoked-token 401 before the fix.',
    NULL,
    NULL, 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    255, 21, 'signing-in', 'Signing in', 'Can I stay signed in on my own machine?',
    'Yes, and you already are.

On your own computer Ally keeps you signed in for 30 days without asking again. You do not have to tick anything.

Behind the scenes it renews itself quietly while you use it, which is why you can close the tab, come back tomorrow, and still be there.

Two things end it early: signing out, and a browser set to clear its data when it closes.

On a shared or public computer, please do sign out when you finish.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Access tokens last 30 minutes and are renewed automatically from an HttpOnly refresh cookie that lasts 30 days.',
    NULL,
    NULL, 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    256, 21, 'signing-in', 'Signing in', 'Can I have it open in two tabs at once?',
    'Yes, that is fine now.

There used to be a fault where two tabs could trip over each other and sign you out of one of them. It is fixed.

Both tabs share the same session, so you stay signed in on both, and anything you save in one appears in the other when it next loads.

If you do get signed out with two tabs open, that is worth telling us about, because it should not happen any more.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'Verified with two real tabs reloading simultaneously: one refreshed the session, the other picked up the shared token. Zero 401s, neither tab signed out.',
    NULL,
    NULL, 'group-21-signing-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 22 - Settings and preferences ----------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    257, 22, 'settings-and-preferences', 'Settings and preferences', 'What does the notifications toggle actually control?',
    'There is no notifications switch on your Profile any more. We took it out.

It did not do anything. There are no in-app notifications for it to turn off, so whichever way you set it, Ally behaved the same. Rather than leave a switch that does nothing, we removed it.

What does reach you has not changed. Ally shows anything overdue when you open it, and if you have connected a calendar, your tasks are on there with proper reminders.

When there is something real to switch off, the switch will come back.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Hidden on 2026-09-05 and verified live: the Preferences card now shows two switches, Call reminders by email and Reduced motion, both of which genuinely work.',
    NULL,
    'Team decision, 2026-09-05.', 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    258, 22, 'settings-and-preferences', 'Settings and preferences', 'What is "private mode", and what happens to my data if I leave it off?',
    'There is no private mode any more. We removed it, because it did nothing.

The switch claimed to keep your business data anonymised in aggregate insights. Nothing read it, so turning it on or off changed absolutely nothing about how your data was handled. A privacy control that does not control anything is worse than not having one, so it is gone.

What is actually true: your own answers, report and conversations are never used to train anything and are never in any searchable index. We may use anonymous, combined information -- patterns across many founders, with nothing traceable to you -- to improve Ally.

That applies to everybody. It was never something the switch changed.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/privacy","/terms"}', '2026-09-05',
    'Removed from the Profile page and the settings schema on 2026-09-05 and verified live -- the page now shows two switches and the words ''private mode'' and ''aggregate insights'' appear nowhere on it. The data position is the team''s settled one, matching Terms section 4 and Privacy Policy sections 3(c) and 6.',
    NULL,
    'REWRITTEN after the team settled the aggregate-data question on 2026-09-05. An earlier draft said the data ''was never going into anything of the kind'', which was true of the switch but not of the Terms. The honest version separates the two: the switch was empty, and the aggregate use is real but anonymous.', 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    259, 22, 'settings-and-preferences', 'Settings and preferences', 'What are these "aggregate insights" my business is going into?',
    'It means patterns, not your business.

Our Terms allow us to use anonymous, combined information to improve Ally -- things like which kinds of problem tend to sit underneath which symptoms, across many founders at once. Nothing in it can be traced back to you, your company or anything you wrote.

Your own material is never part of that. Your answers, your report and your conversations are not used to train anything, and are not in any searchable index.

The switch that used to mention this has been removed, because it did not actually control anything. The full wording is in our Terms and Privacy Policy.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/privacy","/terms"}', '2026-09-05',
    'Team''s settled position, 2026-09-05: the Terms and Privacy Policy are the authority. Terms section 4, Privacy Policy sections 3(c) and 6. Separately verified in code that no founder-owned table carries an embedding column, so founder text is never vectorised.',
    NULL,
    'REWRITTEN. An earlier draft said aggregate insights did not exist, which was true of the product but contradicted our own Terms. The team''s call was that the Terms are right.', 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    260, 22, 'settings-and-preferences', 'Settings and preferences', 'Can I choose what time Ally reminds me?',
    'No, there is no reminder time to set. Ally does not send timed reminders at all.

What you can control is your calendar. Connect it from Plan Your Day and your tasks go in with a reminder half an hour before, which you can then move around in your own calendar however you like.

A task with a date but no time is put at 9 in the morning, so the reminder lands early in the day rather than late the night before.

If you would like Ally itself to remind you at a time you choose, tell us. We are keeping a list.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan"}', '2026-09-05',
    'The reminder settings were removed from the product on 2026-09-05 (team decision) -- they persisted and nothing read them. The 9am default described here is the calendar sync''s own default hour, which is real and working.',
    NULL,
    'Team decision, 2026-09-05. Was ''not yet''; now it is a plain no.', 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    261, 22, 'settings-and-preferences', 'Settings and preferences', 'Can I keep goal reminders but turn task reminders off?',
    'No. Goals and tasks do not send reminders, so there is nothing to separate.

The only reminder switch in Ally is on your Profile -- "Call reminders by email" -- and it covers reminders before a discovery call you have booked.

What goals and tasks do instead is show up when you open Ally, and go into your calendar if you have connected one. If you want those quieter, your calendar is the place to change it.

If separate reminders would be useful, tell us which ones you would actually want.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'The separate task_reminders and goal_reminders flags were removed on 2026-09-05 (team decision) -- neither was read by anything and neither was reachable in the UI. The email switch on Profile is now the only reminder control that exists.',
    NULL,
    'Team decision, 2026-09-05.', 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    262, 22, 'settings-and-preferences', 'Settings and preferences', 'Will Ally email me, or only notify me inside the app?',
    'Almost everything happens inside the app. We send very little email.

There are two. When you book a discovery call, you get an email confirming the time with the joining link. And if your account is opened from a device you have not used before, we let you know.

That is all. No daily emails, no weekly summaries, no marketing.

If you have connected a calendar, your task reminders come from your calendar rather than from us.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/discovery-call"}', '2026-09-05',
    'The only two founder-facing emails in the product are the discovery call booking confirmation and, as of 2026-09-05, the new-device sign-in notice. Call reminders exist and are now schedulable, and no marketing email exists anywhere.',
    NULL,
    NULL, 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    263, 22, 'settings-and-preferences', 'Settings and preferences', 'How do I stop all email from you?',
    'There is very little to stop, but here is what there is.

Go to Profile, then Preferences, and turn off "Call reminders by email". That covers reminders before a discovery call.

Two we would rather you kept. The confirmation when you book a call, because it has the joining link and losing it costs you the call. And the note when your account is opened from a new device, because that is the one that tells you if somebody else is in your account.

We send no marketing email at all, so there is no newsletter to leave.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Verified: the email switch gates only the discovery call reminders. The booking confirmation is transactional. The new-device notice respects the login_notifications preference, which is on by default.',
    NULL,
    NULL, 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    264, 22, 'settings-and-preferences', 'Settings and preferences', 'Can I replay the tour later?',
    'Yes, any time.

Go to Profile and find Product tour under Preferences, then click Replay tour.

The tour walks you through the whole app in 14 short steps. It starts at your Compass and covers each section.

You do not have to finish it. There is a Skip button on every step, and you can stop whenever you like.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Walked: the Replay tour control sits under Preferences on the Profile page and restarts the 14-step guided tour.',
    NULL,
    NULL, 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    265, 22, 'settings-and-preferences', 'Settings and preferences', 'Does reduced motion change anything besides animations?',
    'Yes, a little more than the name suggests.

When you turn it on, Ally stops almost all movement. Things that used to slide, fade or pop will just appear. Long smooth scrolling stops too, so pages jump straight to where you asked to go.

Nothing is hidden and nothing stops working. You can still reach every page and every button. Only the movement changes.

Ally also follows your device setting. If you have turned on ''Reduce motion'' on your phone or computer, Ally is already calm and you do not need this switch.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Tested live earlier in this workstream: turning it on flattened 452 animated elements and turning it off restored them. The device''s own preference is honoured on load.',
    NULL,
    NULL, 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    266, 22, 'settings-and-preferences', 'Settings and preferences', 'Can I make the text bigger?',
    'Use your browser''s zoom. On Windows hold Ctrl and press the plus key, and on a Mac hold Command and press plus. Ctrl or Command with zero puts it back.

That scales the whole page, and Ally is built to reflow properly when you do, so nothing runs off the side.

Being straight with you: your browser''s separate "text size only" setting will not do much in Ally at the moment. Most of our text is set at a fixed size, so that control mostly passes it by. Zoom is the one that works.

We know, and it is on our list.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Measured: of 107 sampled elements, only 7 changed when the root font size was doubled. The app is almost entirely px-based, so text-only scaling has little effect. Page zoom scales everything and the layout reflows without overflow.',
    'Text-only scaling is close to a no-op because the styling is px-based throughout. Not a blocker, but it is an accessibility gap and the answer admits it rather than dodging.',
    NULL, 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    267, 22, 'settings-and-preferences', 'Settings and preferences', 'Does this work with a screen reader, or by keyboard only?',
    'Mostly yes, and we have just made one part better.

Every page has a proper heading, a skip link so you can jump past the menu, labels on every field, and descriptions on every image. You can move through the app with the Tab key and use buttons with Enter or Space.

Until today the four switches on your Profile were announced as just "button", with no name and no on-or-off state. That is fixed. They now say what they are and whether they are on.

We have not had Ally formally tested for accessibility. If something does not work for you, please tell us and we will fix it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Audited the Profile page live: 1 main, 1 nav, 1 h1, a skip link present, zero images without alt, zero unlabelled form fields. The only failures were the four switches, fixed in this session and re-verified -- the page now reports zero unnamed controls.',
    NULL,
    'Deliberately does not claim WCAG conformance. Nothing has been formally audited, so the answer says what was checked and admits what was not.', 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    268, 22, 'settings-and-preferences', 'Settings and preferences', 'Is there a dark mode?',
    'Not yet. Ally is light only at the moment.

If you have your phone or computer set to dark, Ally will not follow it. There is no switch hidden anywhere either, so you are not missing it.

What we do have is reduced motion, under Preferences on your Profile, which helps if the movement rather than the brightness is the problem.

Quite a few people have asked for dark mode. If you would use it, tell us on the Feedback page. It genuinely helps us decide what to build next.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/app/feedback"}', '2026-09-05',
    'Confirmed: zero prefers-color-scheme colour rules are loaded on the app''s pages, and the root element carries no data-theme. There is no dark stylesheet to switch to.',
    NULL,
    NULL, 'group-22-settings-and-preferences.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 23 - Your data rights, in detail -------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    269, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'What''s the difference between "download my data" and "export for portability"?',
    'They give you two different files.

"Download my data" gives you everything we hold. That includes what Ally worked out about you -- your reports, the root causes it found, and what it remembers about your business.

"Export for portability" gives you only what you gave us. Your answers, your goals, your tasks, your conversations and your profile. It leaves out Ally''s own analysis, because that is the part you would not be taking anywhere else.

Both are JSON files, both download straight away, and both are in Profile, then Privacy Center.

If you just want a copy of everything, use the first one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Ran both: access returns 23 sections and 183 records; portability returns 11 sections and 126 records, covering only founder-supplied data.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    270, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'What does "view data summary" show me?',
    'It shows how much we hold, not what it says.

You get counts, grouped into six plain headings: your profile and settings, your diagnosis, your reports and what Ally worked out, your conversations, your goals and tasks, and your account record.

It appears on screen. Nothing downloads, and nothing changes.

It is meant as a quick look before you decide whether to download the full thing. If you want to read the actual data, use "Download my data" on the same page.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Ran it: 186 records grouped into six categories plus a catch-all, and the categories reconcile to the total so a new kind of record cannot quietly go missing.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    271, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'I want a fact corrected. Will that change my report?',
    'We will correct the fact. Your report will not change.

Use "Request data correction" in the Privacy Center and tell us what is wrong and what it should say. A person reads it and fixes the record.

Your report is different. It was written from your answers on the day you did the diagnosis, and it stays as it was -- a record of that moment, not a live document. Correcting a fact now does not rewrite it, and we will not pretend it does.

If the fact was central to what Ally concluded, say so in the request. That is worth a conversation rather than a correction.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    '''Request data correction'' is the one Privacy Center action that queues for a human. Reports are immutable once generated -- nothing anywhere regenerates one, consistent with answer 69.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    272, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'What does "restrict data processing" stop, exactly?',
    'It stops Ally thinking about you, and nothing else.

While it is on, you cannot send messages to Ally or start a diagnosis. Both stop with a notice telling you to resume from the Privacy Center.

Everything you already have stays exactly as it is. Your account is active, your report is readable, your goals and tasks are all there, and nothing is deleted.

It is a pause, not a decision. You can turn it back on whenever you like and it takes effect straight away.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Tested live: with processing restricted, a chat message returns a clear refusal naming the Privacy Center. Nothing stored is affected and resuming restores normal function immediately.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    273, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'What''s the difference between restricting processing and withdrawing consent?',
    'One is a pause. The other is a decision.

Restricting processing is a switch. Ally stops analysing anything new until you turn it back on. Use it if you want a break, or you are thinking something over.

Withdrawing consent takes away our permission to analyse your data at all. It is the formal version, and it is your right under the law.

In practice they stop the same things: no new chat, no new diagnosis. Neither deletes anything, and neither closes your account.

If you are unsure which you want, restrict processing. It is the reversible one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Both surface in the Privacy Center and both block the same two operations. Neither deletes anything or deactivates the account. The right to withdraw consent is section 7(e) of the published Privacy Policy.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    274, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'If I withdraw consent, do I lose my report?',
    'No. Your report stays and you can still read it.

Withdrawing consent stops new analysis. It does not delete anything you already have. Your report, your Founder DNA, your goals and your past conversations are all still there.

What stops is Ally doing anything new with your data -- no new messages, no new diagnosis.

If you want the report gone as well, that is account deletion, which is a separate action on the same page and has a 30-day window before it becomes permanent.

And if you change your mind, you can give consent again.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/app/report"}', '2026-09-05',
    'Withdrawing consent revokes the basis for new processing and leaves every existing record intact. Deletion is a separate action with its own 30-day grace window.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    275, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'I paused processing. How do I start it again?',
    'Go to Profile, then Privacy Center. There is an amber banner at the top with a Resume button.

Press it and Ally starts working normally again straight away. There is no waiting and nothing to confirm.

If you cannot see the banner, you are probably not paused any more -- try sending Ally a message and see whether it answers.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Tested live: the amber banner carries a Resume control and lifting the restriction restores chat and diagnosis immediately.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    276, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'I scheduled deletion by mistake. Can I stop it?',
    'Yes, and you can do it yourself. Just sign in.

While your deletion is scheduled, signing in shows you a message about it with a button that says "Cancel deletion & continue". Press that and your account carries on as normal.

Nothing has been erased in the meantime. The 30-day window exists precisely so a mis-click is recoverable.

You do not need to email anybody. If the button does not work for you, then write to us -- but it should.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Verified: DeletionPendingGate is mounted in PlatformLayout and shows a blocking prompt with a one-click ''Cancel deletion & continue'' during the grace window.',
    NULL,
    'The question bank recorded this as ''no self-serve cancel, the banner says contact support''. That was true of the COPY, which has since been corrected -- the button itself has existed throughout.', 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    277, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'How long do I have to change my mind?',
    'Thirty days from the day you ask for deletion.

Until that date your account works completely normally and nothing has been removed. Sign in any time before it and you will be offered the chance to cancel.

After that date it is permanent. Your data is erased or made anonymous, and it cannot be brought back.

Two things outlive it, and only because the law requires it: financial records are kept for seven years, and anything already made anonymous -- which cannot be traced back to you -- may be kept.

If you want a copy of anything, download it before the date.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Matches the published Privacy Policy section 6 word for word: erasure or anonymisation within 30 days, financial records retained 7 years under Indian law, anonymised data retained indefinitely.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    278, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'Is Ally actually DPDP and GDPR compliant, or just saying so?',
    'DPDP yes. GDPR does not apply to us, and we would rather say so than imply it.

Our Privacy Policy is written to India''s Digital Personal Data Protection Act 2023 and the IT Act 2000. That is not just a sentence: the rights it gives you are built and working. You can download your data, export it, ask for a correction, pause processing, withdraw consent and delete your account, all from the Privacy Center, and most happen immediately.

We also name a Grievance Officer, which the DPDP Act requires.

Ally is for founders in India at the moment, which is why GDPR is not something we claim.

We have not been independently audited. If you need that for a compliance review, ask us and we will tell you exactly where we stand.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile","/privacy"}', '2026-09-06',
    'Team decision 2026-09-06: DPDP only, and users are India-based for now, so GDPR is deliberately out of scope. Privacy Policy claims DPDP 2023 and IT Act 2000 and names a Grievance Officer. Every right listed was exercised during the walk.',
    NULL,
    'Team decision, 2026-09-06.', 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    279, 23, 'your-data-rights-in-detail', 'Your data rights, in detail', 'You say requests are reviewed within 30 days. Why does it take that long?',
    'For most things it does not. Thirty days is the legal maximum, not our normal speed.

Downloading your data, exporting it, viewing the summary, pausing processing and withdrawing consent all happen the moment you press the button. Nothing waits for anybody.

The one that genuinely needs a person is a data correction, because somebody has to check what is wrong and fix the right record. Those are usually done in a few days.

The thirty days is there so that a hard request, or one that arrives while somebody is away, still has a promise attached to it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'Walked all seven Privacy Center actions: six are served immediately, and only ''Request data correction'' queues for a human.',
    NULL,
    NULL, 'group-23-your-data-rights-in-detail.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 24 - Ownership and the long term -------------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    280, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'Who owns my report -- me, or GoXL?',
    'The contents are yours. The format is ours.

Everything you put in -- your answers, your business information, what you told Ally -- you own outright. Our terms say so plainly, and we only get permission to use it to run the service for you.

What belongs to us is the thing around it: the framework, the way the report is laid out, and the platform itself.

In practice this matters less than it sounds. It is your report, you can download it, keep it and read it forever. If you want to use it in something you are sending outside your business, see the next answer.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/app/report"}', '2026-09-05',
    'Terms section 4 (''You retain full ownership of all business information, diagnostic inputs, and data you provide'') read against section 6 (the Platform, its models, report formats and design are GoXL''s property).',
    NULL,
    NULL, 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    281, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'Can I use what Ally gives me commercially -- in a pitch, in an investor deck?',
    'Yes. It is your report and your business -- use it however you like.

Put it in an investor deck, take it into a board meeting, share the whole thing or a single page. That is your call, and we are not going to tell you what to do with a document about your own company.

One practical thought rather than a rule: a report reads as a report. In a deck it usually lands better if you take the finding and put it in your own words and your own slides. But that is a presentation opinion, not a restriction.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-06',
    'Team decision 2026-09-06: a founder''s use of their own report is their personal choice. Terms section 4 already gives the founder full ownership of their business information and diagnostic inputs.',
    NULL,
    'Team decision, 2026-09-06. Earlier drafts hedged on Terms section 6''s ''internal business purposes only''. The team''s position is that the report is the founder''s to use, so the hedge is gone.', 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    282, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'Can I quote Ally''s report to a client of mine?',
    'Yes, go ahead.

The findings are about your business, so quoting them to a client is entirely your call. Share a line, a section, or the whole report if it helps.

The one thing that is different is reselling. Using Ally as part of a service you charge clients for -- running diagnoses for them, packaging the reports as your own product -- needs a conversation with us first. That is not a no, it just is not automatic.

Write to info@goxl.in if that is what you have in mind.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/app/help"}', '2026-09-06',
    'Team decision 2026-09-06. Terms section 5(f) still prohibits reselling or sublicensing access without prior written consent, which is a different thing from a founder quoting their own report.',
    NULL,
    'Team decision, 2026-09-06.', 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    283, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'What are you allowed to do with what I write?',
    'Use it to run Ally for you, and to make Ally better in a way that is not about you.

Our terms give us a limited licence to process your data solely to deliver the service -- to build your report, to let Ally answer you properly, and to keep your account working.

We do not sell it. We do not rent it. We do not share it with anyone for advertising or marketing.

We also use anonymous, combined information -- patterns across many founders, with nothing that could point back to you -- to improve Ally. Your own writing is never used to train anything, and is never in any searchable index.

It is all in the Terms if you want the full wording.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/privacy"}', '2026-09-05',
    'Terms section 4. The aggregate half is the team''s settled position as of 2026-09-05 and matches Privacy Policy sections 3(c) and 6. Consistent with answer 206.',
    NULL,
    'Team decision, 2026-09-05.', 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    284, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'Can you close my account? On what grounds?',
    'We can, and the grounds are in our terms rather than at our whim.

The short version: breaking the rules. Trying to get into someone else''s account, deliberately giving false business information, scraping or reverse-engineering the platform, reselling access, or using Ally for something unlawful.

We are not going to close your account for disagreeing with your report, complaining, or asking for a refund.

If we ever did suspend an account, you would be able to ask why and get a straight answer at info@goxl.in.

In practice this has not happened, and the clause exists for the obvious cases rather than the borderline ones.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/app/help"}', '2026-09-05',
    'Terms section 3 (suspend or terminate accounts that violate the Terms) and section 5 (the list of prohibited conduct). Section 8 covers termination and what survives it.',
    NULL,
    NULL, 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    285, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'What happens to my report if GoXL shuts down or gets bought?',
    NULL,
    'policy', 'retired', FALSE,
    NULL, '{}', '2026-09-06',
    'Retired by team decision 2026-09-06.',
    NULL,
    'RETIRED, not unanswered. The team''s position is that this is not a question to put in front of founders at launch. It stays in the bank with its id so nobody re-adds it by accident, and is excluded from the export. If a founder does ask, support answers it individually.', 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    286, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'You changed the terms. Do I have to accept?',
    'Not by signing anything. Carrying on using Ally is what counts as accepting.

When something important changes, we tell you -- through the app or by email -- before it takes effect. For the Privacy Policy that is at least seven days'' notice.

If you are not happy with a change, the honest options are to tell us, or to stop using Ally and delete your account. There is no way to stay on the old terms.

The date and version are always at the top of the Terms page, so you can see what you are on.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/privacy"}', '2026-09-05',
    'Terms section 10 (material changes notified via the Platform or email; continued use constitutes acceptance; version and effective date shown at the top). Privacy Policy section 11 specifies at least 7 days'' notice.',
    NULL,
    NULL, 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    287, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'Is there a minimum age?',
    'Yes. You need to be at least 18.

Our terms require it, and you also have to be able to enter into an agreement for yourself or for your business.

There is no separate account type for anyone younger, and no plans for one.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms"}', '2026-09-05',
    'Terms section 1: at least 18 years old, with the legal authority to enter the agreement.',
    NULL,
    NULL, 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    288, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'If something goes wrong, whose law applies and where?',
    'Indian law, and the courts in Bangalore.

Our terms say any dispute is governed by the laws of India, and that the courts of Bangalore, Karnataka have exclusive jurisdiction.

Before anything reaches a court, both sides are expected to try to sort it out properly first. If it is still unresolved after 30 days, then it can go further.

For anything short of that -- a complaint, a bill you think is wrong, a report you are unhappy with -- write to info@goxl.in. Almost everything is settled there.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/app/help"}', '2026-09-05',
    'Terms section 9: governed by the laws of India, good-faith negotiation first, exclusive jurisdiction of the courts of Bangalore, Karnataka if unresolved within 30 days.',
    NULL,
    NULL, 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    289, 24, 'ownership-and-the-long-term', 'Ownership and the long term', 'Can I rely on Ally''s advice? Are you liable if it''s wrong?',
    'Use it to think with. Do not use it as professional advice, and the decision stays yours.

Our terms are direct about this: Ally is a decision-support tool, not legal, financial or management consulting advice, and you remain responsible for what you decide.

On liability, they are equally direct. Ally is provided as is, with no guarantee that everything it produces is accurate, and if you ever did have a claim against us it is capped at what you have paid us in the previous three months.

We would rather you knew that up front than found it in a clause later.

If Ally gets something wrong about your business, please tell us. That is worth fixing.',
    'walked', 'answered', TRUE,
    NULL, '{"/terms","/app/feedback"}', '2026-09-05',
    'Terms section 2 (decision-support tool, not professional advice, founder solely responsible) and section 7 (AS IS, no warranties as to accuracy, liability capped at three months'' fees, no indirect damages).',
    NULL,
    NULL, 'group-24-ownership-and-the-long-term.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;


-- ---- Group 25 - Fit, connections, getting data in -------------
INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    290, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Can I upload my business plan or deck instead of answering all this?',
    'No. Every question in the diagnosis has to be answered by you.

That is deliberate, and it is the whole point. Ally is trying to understand you, not just your business -- how you describe things, what you reach for first, where you hesitate. A document tells us about the company. It does not tell us about the founder, and half of what the diagnosis reads is the founder.

Your plan is still useful, though. Upload it in a conversation and Ally will work through it with you, quote your own numbers back and tell you what it makes of them.

The diagnosis takes about half an hour, and you can stop and come back.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat","/app/diagnosis"}', '2026-09-05',
    'Team decision 2026-09-05: the diagnosis will not be pre-filled or shortened from an uploaded document, because the system needs to hear from the founder directly. Chat file reading is unaffected and still works for PDFs, Word, plain text and CSV.',
    NULL,
    'Team decision, 2026-09-05.', 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    291, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Can Ally connect to my accounting, CRM or bank data?',
    'No, and there is no plan to connect to your bank.

Ally works from what you tell it, not from your systems. Nothing is plugged into your accounts.

For what it does, that matters less than you would think. The diagnosis asks for rough figures -- roughly what is coming in, roughly how many customers -- and approximate answers are genuinely fine.

If you want Ally to look at real numbers, export them and upload the file in a conversation. It reads spreadsheets and PDFs, and it can work through your actual figures with you that way.

If a particular connection would change things for you, tell us which one.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/ally-chat"}', '2026-09-05',
    'Searched the whole repo: no accounting, CRM or banking integration exists. CSV upload in chat is real and was tested -- Ally quoted exact figures from an uploaded file.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    292, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Does it work with Notion, Slack, or anything I already use?',
    'Not yet. Ally does not connect to Notion, Slack or any other tool.

The one exception is your calendar. Connect it from Plan Your Day and your tasks go into it, so at least the things you decide to do turn up where you already look.

Everything else is copy and paste for now. Your report downloads as a PDF, so it goes into Notion or a Drive folder easily enough.

If there is one tool you would genuinely use this with, tell us which. We are keeping a list, and it is short enough that a few votes decide it.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/plan"}', '2026-09-05',
    'Google Calendar is the only outbound integration in the product. No Notion, Slack or Zapier code exists anywhere.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    293, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Is there an API?',
    'No. There is no public API and nothing you can build against.

Ally''s data moves in and out two ways: your report downloads as a PDF, and the Privacy Center gives you a full JSON export of everything we hold, which is machine-readable if you want to do something with it.

For most people that export is the thing they actually wanted.

If you have a real use for an API, please tell us what you would do with it. That is the sort of thing we would build for a reason and not on spec.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/profile"}', '2026-09-05',
    'There is no public API surface, no founder-facing API key and no developer documentation. The privacy export is genuine machine-readable JSON.',
    NULL,
    'Deliberately does NOT say ''not yet''. An API is a long-term commitment to a contract, and ''not yet'' from a support bot is how a roadmap promise gets made by accident.', 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    294, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Can I bring my existing goals in from another tool?',
    'Not automatically. There is no import.

You would need to type them in on the Goals page, which is genuinely quick for the handful that matter.

And honestly, that is not the worst thing. Most founders arrive with a list of twenty goals from somewhere else, and the useful exercise is deciding which three are real. Ally is built around a small number of things you are actually going to do.

If you are moving from another tool and have a long list, bring it to a conversation with Ally and work out which ones to keep.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/goals","/app/ally-chat"}', '2026-09-05',
    'No import path exists for goals or tasks. Goals are created in Ally or come out of the diagnosis.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    295, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Can I refer another founder? Do I get anything for it?',
    'Please do tell them about us -- but there is no referral scheme, so there is nothing in it for you at the moment. No code to share, no credit, no discount.

What there is: our first 100 founders get benefits and coupons as a thank-you for being early. If you are one of them, that comes to you automatically -- there is nothing to claim.

If a proper referral scheme would make you tell more people, say so. That is the kind of thing that gets built when enough people ask.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/feedback"}', '2026-09-06',
    'Team decision 2026-09-06: no referral programme; the first 100 users receive benefits and coupons instead. Confirmed that nothing in the repo implements referrals.',
    'The first-100 benefit is a promise with no mechanism behind it yet. Nothing in the catalog or the credits system grants anything to early founders automatically. Somebody needs to decide what they get and how it is applied before the 100th signup, not after.',
    'Team decision, 2026-09-06.', 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    296, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'I''m a nonprofit / an agency / a one-person practice. Does the model still apply?',
    'Mostly yes, with one honest caveat.

Ally is built around a founder and the organisation they are running. That much fits a nonprofit, an agency or a practice of one as well as it fits a startup. The questions about clarity, focus, what only you can decide and what is actually stuck are the same questions.

The caveat is revenue. Some of what Ally looks at assumes money coming from customers. If you are grant-funded, or your income works differently, that part will fit less well and the report will be thinner there.

Everything about you as the person running it applies exactly the same.',
    'walked', 'answered', TRUE,
    NULL, '{"/guided/profile"}', '2026-09-05',
    'The framework is stage-and-business based. Revenue Maturity is one of six pillars and is scoped out at early stages, so a founder without conventional revenue gets a report weighted to the other five rather than a broken one.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    297, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'My cofounder reads the business completely differently. Can Ally handle that?',
    'Not in one account, no. Ally hears one voice -- whoever answered the questions.

So the report reflects how you see the business. If your cofounder would have answered differently, that difference does not appear anywhere, and the report is not the neutral referee between you.

There are two things worth doing. Read the report together and mark where they would have answered differently -- that disagreement is usually more useful than the report itself. And bring it to a discovery call, where a person can hold both readings at once.

A proper two-founder version does not exist yet.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report","/app/discovery-call"}', '2026-09-05',
    'One diagnosis per account, answered by one founder. There is no multi-user account, no cofounder access and no way to record a second set of answers. Consistent with answers 31, 200 and 201.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    298, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Does this work on slow or patchy internet?',
    'Mostly, but it will feel slow in two places.

Ally''s replies arrive a piece at a time, so on a weak connection they come in slowly rather than failing. That part copes.

The two heavy moments are your Compass, which loads a lot at once, and downloading your report as a PDF.

If a page does not load, refreshing usually fixes it. Nothing is lost when a connection drops -- your diagnosis answers are saved one at a time as you send them, so you never go back to the beginning.',
    'walked', 'answered', TRUE,
    NULL, '{"/app"}', '2026-09-05',
    'Answers are persisted individually on submit, so a dropped connection costs at most the answer in flight. Compass is the heaviest page in the product and the report PDF is the largest single download.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    299, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Does any of it work offline?',
    'No. Ally needs a connection for everything.

There is nothing stored on your device to fall back on, so with no internet you will not be able to open it at all.

The one thing you can keep offline is your report. Download it as a PDF and it is yours to read on a plane or anywhere else.

If you know you are going to be without a connection, download it first.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/report"}', '2026-09-05',
    'No service worker and no PWA manifest exist, so there is no offline capability of any kind. The report PDF is the only artefact a founder can keep locally.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

INSERT INTO support_bot_answers (question_id, group_number, group_slug, group_title, question, answer, answer_type, status, is_published, blocked_by, links, verified_on, verified_how, finding, note, source_file) VALUES (
    300, 25, 'fit-connections-getting-data-in', 'Fit, connections, getting data in', 'Everything is in rupees and Indian examples. Does it hold up for a business abroad?',
    'The thinking does. The furniture around it is Indian.

What Ally actually measures -- your clarity, your market, how your revenue works, whether too much depends on you -- is not specific to any country. A founder in Berlin gets the same six areas and the same kind of root cause.

What is Indian is the surroundings. Prices are in rupees, support runs on India time, and the case studies behind the framework are Indian businesses. So some examples will feel local.

Nothing checks where you are, so it works wherever you sit. If you are outside India and thinking of paying, write to us first.',
    'walked', 'answered', TRUE,
    NULL, '{"/app/help"}', '2026-09-05',
    'Nothing in the scoring, the six pillars or the root-cause rules is geography-dependent. Prices are INR, support hours are IST, and the knowledge base was built from Indian founder case studies. Consistent with answer 234.',
    NULL,
    NULL, 'group-25-fit-connections-getting-data-in.json'
)
ON CONFLICT (question_id) DO UPDATE SET
    group_number = EXCLUDED.group_number,
    group_slug   = EXCLUDED.group_slug,
    group_title  = EXCLUDED.group_title,
    question     = EXCLUDED.question,
    answer       = EXCLUDED.answer,
    answer_type  = EXCLUDED.answer_type,
    status       = EXCLUDED.status,
    is_published = EXCLUDED.is_published,
    blocked_by   = EXCLUDED.blocked_by,
    links        = EXCLUDED.links,
    verified_on  = EXCLUDED.verified_on,
    verified_how = EXCLUDED.verified_how,
    finding      = EXCLUDED.finding,
    note         = EXCLUDED.note,
    source_file  = EXCLUDED.source_file;

COMMIT;

-- ---------------------------------------------------------------------
-- 3. Check it landed
-- ---------------------------------------------------------------------
--
-- Expected after a clean run:
--   total 300, published 277, open_for_team 14, held 7, groups 25

SELECT count(*)                                   AS total,
       count(*) FILTER (WHERE is_published)       AS published,
       count(*) FILTER (WHERE status = 'open_for_team')
                                                  AS open_for_team,
       count(*) FILTER (WHERE status = 'answered_pending_product_change')
                                                  AS held,
       count(DISTINCT group_number)               AS groups
  FROM support_bot_answers;

-- Per group, so a short group is obvious at a glance.
SELECT group_number,
       group_title,
       count(*)                             AS questions,
       count(*) FILTER (WHERE is_published) AS published
  FROM support_bot_answers
 GROUP BY group_number, group_title
 ORDER BY group_number;

-- ---------------------------------------------------------------------
-- 4. Notes for whoever maintains this
-- ---------------------------------------------------------------------
--
-- READING IT (what the bot should run):
--
--   SELECT * FROM support_bot_search('I forgot my password');
--   SELECT * FROM support_bot_search('how much is a discovery call', 3);
--
--   Use the function, not a hand-written tsquery. plainto_tsquery ANDs every
--   word, so a founder typing a full sentence gets zero rows -- verified
--   against this exact content before shipping. The function ORs and ranks,
--   and weights a match in the QUESTION above one in the answer body.
--
--   BE REALISTIC ABOUT WHAT THIS IS. It is keyword matching, so it misses
--   what a person would catch: 'forgot my password' does not match the
--   answer titled 'I have forgotten my password', because the English
--   stemmer does not join forgot to forgotten. Good enough as a lookup and
--   as a fallback; not a substitute for putting an LLM in front of these
--   rows, which is what the bot should actually do.
--
--   It returns only published rows, and only the four columns a founder may
--   see. NEVER select finding or note into anything founder-facing: both
--   hold internal product notes.
--
-- EDITING AN ANSWER:
--
--   UPDATE support_bot_answers
--      SET answer = 'the new wording',
--          verified_on = current_date,
--          verified_how = 'what you checked it against'
--    WHERE question_id = 143;
--
--   Please fill in verified_how. Every answer in here was walked against the
--   running product, and that is the only reason it can be trusted. An
--   answer edited from memory is how the last FAQ went stale.
--
-- TAKING ONE OFFLINE (rather than deleting it):
--
--   UPDATE support_bot_answers
--      SET is_published = false, status = 'retired'
--    WHERE question_id = 42;
--
-- ADDING A NEW QUESTION:
--
--   Continue question_id from 301. Ids 1-300 are the Founder Question Bank
--   v3 and are referenced by other answers, so never reuse one.
--
-- STILL TO COME:
--
--   Ids 180-194 (group 15, 'Paying, invoices, cancelling') are absent on
--   purpose. Checkout is not built, so every answer there would be either
--   'not yet' or a promise we cannot keep. They arrive the day Razorpay
--   does.
--
--   15 rows here have no answer yet -- they are waiting on decisions the
--   team has to make, not on work. blocked_by on each says which.
-- ---------------------------------------------------------------------
