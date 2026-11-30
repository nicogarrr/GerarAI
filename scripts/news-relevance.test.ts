import assert from 'node:assert/strict';
import test from 'node:test';
// @ts-expect-error TS5097: la extension explicita la exige node --experimental-strip-types.
import { isFinanciallyRelevant } from '../lib/newsRelevance.ts';

test('general headlines about consumer topics are dropped', () => {
    assert.equal(isFinanciallyRelevant({ headline: 'I am a parenting coach: 5 tips for toddlers', summary: '' }), false);
    assert.equal(isFinanciallyRelevant({ headline: 'Helicopter makes emergency landing near river', summary: 'No injuries' }), false);
});

test('market and company headlines are kept', () => {
    assert.equal(isFinanciallyRelevant({ headline: 'Fed holds rates as inflation cools', summary: '' }), true);
    assert.equal(isFinanciallyRelevant({ headline: 'Stocks slide as chip shares fall', summary: '' }), true);
    assert.equal(isFinanciallyRelevant({ headline: 'Anything at all', summary: '', related: 'NVDA' }), true);
});

test('parenting advice is not promoted by generic financial words',()=>{
 assert.equal(isFinanciallyRelevant({headline:'A parenting coach shares tips from a CEO',summary:'CNBC Make It: investor advice for raising children'}),false);
 assert.equal(isFinanciallyRelevant({headline:'Parenting products company reports earnings growth'}),true);
});

test('career advice without a market signal is dropped, even if it quotes a CEO', () => {
    assert.equal(isFinanciallyRelevant({
        headline: "Don't make yourself indispensable at work, says expert",
        summary: 'Career advice from a CEO',
    }), false);
    assert.equal(isFinanciallyRelevant({
        headline: 'Tech layoffs hit the job market as the economy cools',
        summary: '',
    }), true);
});

test('career advice with a strong signal in the headline is kept', () => {
    assert.equal(isFinanciallyRelevant({ headline: 'Career advice for graduates as Fed raises interest rates' }), true);
});

test('career advice with a strong signal only in the summary is kept', () => {
    assert.equal(isFinanciallyRelevant({ headline: 'Career advice for graduates', summary: 'The Fed raises interest rates.' }), true);
});

test('the parenting inflation example from the comment is kept', () => {
    assert.equal(isFinanciallyRelevant({ headline: 'Parenting coach explains inflation' }), true);
});
