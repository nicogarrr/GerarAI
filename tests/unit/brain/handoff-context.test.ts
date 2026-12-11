import { afterEach, describe, expect, it, vi } from 'vitest';
import { BRAIN_OWNER_ATTR, BRAIN_PENDING_MAX_AGE_MS, OPEN_BRAIN_PENDING_KEY, brainHandoffContext, knowledgeHandoff, normalizeBrainOpen, queueBrainOpen, takeBrainOpen } from '@/lib/brain/open-brain';

describe('brain handoff context replacement', () => {
  it('AAPL review 1 does not leak into a new ticker without review_id', () => {
    let context = brainHandoffContext({ ticker: 'AAPL', review_id: 1 });
    expect(context).toEqual({ ticker: 'AAPL', reviewId: 1 });
    context = brainHandoffContext({ ticker: 'MSFT', question: 'deuda' });
    expect(context).toEqual({ ticker: 'MSFT', reviewId: undefined });
  });
  it('an empty or tickerless shortcut resets both fields', () => {
    for (const detail of [undefined, null, {}, { question: 'cartera' }, { review_id: 1 }]) {
      expect(brainHandoffContext(detail)).toEqual({ ticker: '', reviewId: undefined });
    }
  });
  it('rejects invalid tickers and invalid review IDs', () => {
    expect(brainHandoffContext({ ticker: '../AAPL', review_id: 1 })).toEqual({ ticker: '', reviewId: undefined });
    for (const review_id of [0, -1, 1.2, NaN, Infinity, Number.MAX_SAFE_INTEGER + 1]) {
      expect(brainHandoffContext({ ticker: 'aapl', review_id })).toEqual({ ticker: 'AAPL', reviewId: undefined });
    }
  });
  it('keeps an explicitly supplied valid review on the new ticker', () => {
    expect(brainHandoffContext({ ticker: 'msft', review_id: 2 })).toEqual({ ticker: 'MSFT', reviewId: 2 });
  });
});

describe('knowledge handoff validation', () => {
 it('accepts only supported scopes and bounded author names', () => {
  expect(knowledgeHandoff({knowledge:{scope:'library',authors:['Buffett']}})).toEqual({scope:'library',authors:['Buffett']});
  expect(knowledgeHandoff({ticker:'UBER'})).toBeNull();
  expect(knowledgeHandoff({knowledge:{scope:'other'} as never})).toBeNull();
 });
});


describe('temporary opening envelope', () => {
    afterEach(() => { document.body.removeAttribute(BRAIN_OWNER_ATTR); sessionStorage.clear(); vi.restoreAllMocks(); });
    it('requires the authenticated DOM marker, and ignores malformed stored fields', () => {
        queueBrainOpen({ ticker: 'ASTS' });
        expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
        expect(normalizeBrainOpen({ ticker: 123, question: {}, review_id: 4, knowledge: [] })).toEqual({});
    });

    it('rejects unrelated paths, expired entries and legacy envelopes', () => {
        document.body.setAttribute(BRAIN_OWNER_ATTR, 'u1');
        queueBrainOpen({ ticker: 'ASTS' }, '/research/ASTS');
        expect(takeBrainOpen('u1', '/portfolio')).toBeUndefined();
        expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
        const clock = vi.spyOn(Date, 'now').mockReturnValue(1000);
        queueBrainOpen({ ticker: 'ASTS' }, '/research/ASTS');
        clock.mockReturnValue(1001 + BRAIN_PENDING_MAX_AGE_MS);
        expect(takeBrainOpen('u1', '/research/ASTS')).toBeUndefined();
        expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
        sessionStorage.setItem(OPEN_BRAIN_PENDING_KEY, JSON.stringify({ question: 'old unscoped intent' }));
        expect(takeBrainOpen('u1', location.pathname)).toBeUndefined();
        expect(sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
    });
});
