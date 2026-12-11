import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { LongTermModelPanel, weightedScenarioValue } from '@/components/research/FundamentalModelPanels';
import { createTranslator } from '@/lib/i18n/translate';

describe('LongTermModelPanel · idioma', () => {
    it('sin modelo, en inglés', () => {
        const html = renderToStaticMarkup(<LongTermModelPanel model={null} t={createTranslator('en')} locale="en" />);
        expect(html).toContain('Long-term fundamental model');
        expect(html).toContain("The model couldn&#x27;t be built with the available data.");
    });

    it('sin traductor sigue en español', () => {
        const html = renderToStaticMarkup(<LongTermModelPanel model={null} />);
        expect(html).toContain('Modelo fundamental a largo plazo');
    });
});


it('weights all three named finite scenarios, rejecting missing and malformed weights or values', () => {
    const scenario = (probability: unknown, value_per_share: unknown) => ({ probability, valuation: { value_per_share } });
    const bear = scenario(0.25, 80), base = scenario(0.50, 100), bull = scenario(0.25, 160);
    expect(weightedScenarioValue({ bear, base, bull })).toBe(110);
    expect(weightedScenarioValue({ bear, base: scenario(0.75, 100) })).toBeNull();
    expect(weightedScenarioValue({ bear, base, surprise: bull })).toBeNull();
    expect(weightedScenarioValue({ bear, base, bull: scenario(undefined, 160) })).toBeNull();
    expect(weightedScenarioValue({ bear, base: scenario(-0.1, 20), bull: scenario(0.85, 160) })).toBeNull();
    expect(weightedScenarioValue({ bear: scenario(0, 50), base: scenario(1.2, 20), bull: scenario(-0.2, 160) })).toBeNull();
    expect(weightedScenarioValue({ bear, base, bull: scenario(0.25, Infinity) })).toBeNull();
});
