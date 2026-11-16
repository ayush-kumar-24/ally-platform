import { describe, expect, it } from 'vitest';
import { groupHeard, pairTrail, splitTurns } from './turns';

const q = (text, area) => ({ role: 'ally', kind: 'question', text, area });
const a = (text) => ({ role: 'me', kind: 'answer', text });
const note = (text) => ({ role: 'ally', kind: 'note', text });
const nudge = (text) => ({ role: 'ally', kind: 'nudge', text });

describe('splitTurns', () => {
  it('puts the latest question on the card and everything before it in the trail', () => {
    const msgs = [q('Q1', 'Revenue'), a('A1'), q('Q2', 'Sales')];
    const t = splitTurns(msgs);
    expect(t.question.text).toBe('Q2');
    expect(t.trail.map(m => m.text)).toEqual(['Q1', 'A1']);
    expect(t.thread).toEqual([]);
  });

  it('keeps a rejected answer and its nudge with the question they were about', () => {
    const msgs = [q('Q1'), a('meh'), nudge('Try again')];
    const t = splitTurns(msgs);
    expect(t.question.text).toBe('Q1');
    expect(t.thread.map(m => m.text)).toEqual(['meh', 'Try again']);
  });

  it('lifts the greeting before the first question into the card intro', () => {
    const t = splitTurns([note('Hi'), q('Q1')]);
    expect(t.intro.map(m => m.text)).toEqual(['Hi']);
    expect(t.trail).toEqual([]);
  });

  it('shows everything as the current turn when no question was ever asked', () => {
    const t = splitTurns([{ role: 'ally', kind: 'error', text: 'Could not start' }]);
    expect(t.question).toBeNull();
    expect(t.thread.map(m => m.text)).toEqual(['Could not start']);
  });

  it('reads an untagged message by its role instead of dropping it', () => {
    const t = splitTurns([{ role: 'ally', text: 'Hello' }]);
    expect(t.thread.map(m => m.text)).toEqual(['Hello']);
  });
});

describe('pairTrail', () => {
  it('pairs each question with what followed it', () => {
    const pairs = pairTrail([note('Hi'), q('Q1'), a('A1'), q('Q2'), a('x'), nudge('n'), a('A2')]);
    expect(pairs).toHaveLength(3);
    expect(pairs[0].question).toBeNull();
    expect(pairs[2].replies.map(r => r.text)).toEqual(['x', 'n', 'A2']);
  });
});

describe('groupHeard', () => {
  it('groups accepted answers by area in conversation order', () => {
    const msgs = [q('Q1', 'Revenue'), a('A1'), q('Q2', 'Sales'), a('A2'), q('Q3', 'Revenue'), a('A3'), q('Q4', 'Team')];
    const groups = groupHeard(msgs);
    expect(groups.map(g => g.label)).toEqual(['Revenue', 'Sales']);
    expect(groups[0].items.map(i => i.answer)).toEqual(['A1', 'A3']);
  });

  it('does not list the answer to the question still open', () => {
    const msgs = [q('Q1', 'Revenue'), a('A1'), q('Q2', 'Sales'), a('pending')];
    expect(groupHeard(msgs).flatMap(g => g.items.map(i => i.answer))).toEqual(['A1']);
  });

  it('keeps only the answer that was accepted, not the declined one', () => {
    const msgs = [q('Q1', 'Revenue'), a('meh'), nudge('again'), a('real'), q('Q2')];
    expect(groupHeard(msgs)[0].items[0].answer).toBe('real');
  });

  it('counts the last answer once the phase is done', () => {
    const msgs = [q('Q1', 'Revenue'), a('A1'), { role: 'ally', kind: 'done', text: 'Done' }];
    expect(groupHeard(msgs)[0].items.map(i => i.answer)).toEqual(['A1']);
  });

  it('files questions with no area under the fallback', () => {
    const msgs = [q('Q1'), a('A1'), q('Q2')];
    expect(groupHeard(msgs, { fallback: 'In your words' })[0].label).toBe('In your words');
  });
});
