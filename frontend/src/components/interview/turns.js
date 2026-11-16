/**
 * components/interview/turns.js — how a phase transcript is laid out in focus
 * mode.
 *
 * The three phase pages (Founder DNA, Current Problem, Diagnosis) keep the
 * transcript they always kept: a flat list of `{ role, kind, text, ... }`
 * messages, appended as the conversation happens and rebuilt from the
 * server's history on resume. What changed is how it is SHOWN. A chat log
 * gives every line equal weight, so the question being asked right now is
 * just the newest bubble among twenty. Focus mode gives it the screen:
 *
 *   trail   everything before the current question, as compact Q&A pairs
 *   current the question being asked, plus whatever has happened to it since
 *           (a rejected answer, Ally's nudge, a "didn't save" notice)
 *
 * Kinds:
 *   question  Ally asking something the founder is meant to answer
 *   answer    the founder's reply
 *   note      Ally talking, not asking (the greeting, a lead-in)
 *   nudge     Ally declining an answer and asking again (the reprompt)
 *   error     something went wrong and the founder should know
 *   done      the phase is over
 *
 * Messages without a kind are read from their role, so an untagged message
 * can never vanish from the screen -- the worst it can do is render plainly.
 */

export const KIND = {
  QUESTION: 'question',
  ANSWER: 'answer',
  NOTE: 'note',
  NUDGE: 'nudge',
  ERROR: 'error',
  DONE: 'done',
};

export function kindOf(m) {
  if (m?.kind) return m.kind;
  return m?.role === 'me' ? KIND.ANSWER : KIND.NOTE;
}

/**
 * Split a transcript into the trail and the current turn.
 *
 * `intro` is the run of Ally notes sitting directly before the current
 * question with no answer in between -- the "Hi, I'm Ally" before the first
 * question, or "Now the problem itself" at the start of a phase. Shown as
 * Ally's lead-in on the card, not as stray lines above it.
 *
 * With no question in the transcript at all (start failed, the founder is
 * being redirected) the whole transcript is the current turn, so whatever
 * Ally said is still the thing on screen.
 */
export function splitTurns(messages) {
  const list = messages ?? [];
  let qi = -1;
  for (let i = list.length - 1; i >= 0; i -= 1) {
    if (kindOf(list[i]) === KIND.QUESTION) { qi = i; break; }
  }
  if (qi === -1) {
    return { trail: [], intro: [], question: null, thread: list.filter(m => kindOf(m) !== KIND.DONE) };
  }

  let start = qi;
  while (start > 0 && kindOf(list[start - 1]) === KIND.NOTE) start -= 1;

  return {
    trail: list.slice(0, start),
    intro: list.slice(start, qi),
    question: list[qi],
    thread: list.slice(qi + 1).filter(m => kindOf(m) !== KIND.DONE),
  };
}

/**
 * The trail as Q&A pairs, oldest first.
 *
 * A question owns every answer, nudge and notice that came after it until the
 * next question -- so a rejected answer and its reprompt stay with the
 * question they were about. Notes that come before any question (the
 * greeting) stand on their own.
 */
export function pairTrail(trail) {
  const out = [];
  let pair = null;
  for (const m of trail ?? []) {
    const k = kindOf(m);
    if (k === KIND.QUESTION) {
      pair = { question: m, replies: [] };
      out.push(pair);
    } else if (pair) {
      pair.replies.push(m);
    } else {
      out.push({ question: null, replies: [m] });
    }
  }
  return out;
}

/**
 * The founder's accepted answers grouped by area, for the side panel.
 *
 * An answer counts when it is the LAST answer a question received: an answer
 * Ally declined is followed by a nudge and then another answer, and only the
 * one that moved the conversation on was kept by the server. The current
 * question's answers are left out while it is still open -- it has not been
 * accepted yet, and listing it as "heard" would claim otherwise.
 *
 * Groups keep first-seen order, so the panel reads in the order the
 * conversation went; `fallback` names the group for questions with no area.
 */
export function groupHeard(messages, { fallback = 'Your answers' } = {}) {
  const { trail } = splitTurns(messages);
  const done = (messages ?? []).some(m => kindOf(m) === KIND.DONE);
  // Once the phase is over, the last question was answered and accepted too.
  const pairs = pairTrail(done ? (messages ?? []).filter(m => kindOf(m) !== KIND.DONE) : trail);

  const groups = new Map();
  for (const { question, replies } of pairs) {
    if (!question) continue;
    const answers = replies.filter(r => kindOf(r) === KIND.ANSWER);
    if (!answers.length) continue;
    // A trailing nudge means the last answer was declined, not kept.
    const last = replies[replies.length - 1];
    if (kindOf(last) === KIND.NUDGE) continue;
    const label = question.area || fallback;
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label).push({ question: question.text, answer: answers[answers.length - 1].text });
  }
  return [...groups.entries()].map(([label, items]) => ({ label, items }));
}

/** Distinct areas covered so far, in the order they were reached. */
export function areasCovered(messages) {
  return groupHeard(messages).map(g => g.label);
}
