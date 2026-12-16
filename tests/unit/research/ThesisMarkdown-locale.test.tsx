import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import ThesisMarkdown from '@/components/research/ThesisMarkdown';
import { thesisCodeLabel } from '@/lib/research/thesis-code-label';
import { cleanThesisMarkdown } from '@/lib/research/thesis-text';

const url = 'https://example.test/not_publishable?source=traceable_wacc&x=0.123456';

it('renders labels, missing fields and links in English without rewriting the research source', () => {
    const content = [
        'Model: not_publishable · `traceable_wacc` · `revenue` · 36.2%',
        'Value: None',
        url,
        '```text\nnot_publishable · 0.123456 · 36.2%\n```',
    ].join('\n\n');
    const { container } = render(<ThesisMarkdown content={content} locale="en" />);
    expect(container).toHaveTextContent('Model: valuation not yet publishable · traceable WACC · Revenue · 36.2%');
    expect(container).toHaveTextContent('Value: N/A');
    expect(screen.getByRole('link', { name: 'Source' })).toHaveAttribute('href', url);
    expect(container.querySelector('pre code')).toHaveTextContent('not_publishable · 0.123456 · 36.2%');
});

it('keeps Spanish as the default and does not leak formatting across renders', () => {
    const content = 'Caja: insufficient_data · `traceable_wacc` · 36.2%';
    const { rerender, container } = render(<ThesisMarkdown content={content} locale="en" />);
    expect(container).toHaveTextContent('insufficient data · traceable WACC · 36.2%');
    rerender(<ThesisMarkdown content={content} />);
    expect(container).toHaveTextContent('datos insuficientes · WACC trazable · 36,2 %');
});

it('does not translate executable examples, quotations, links or unknown identifiers', () => {
    const source = [
        '“not_publishable: 36.2%”',
        '`const quality = not_publishable;`',
        '~~~ts\nnot_publishable: 36.2%\n~~~',
        'https://example.test/preview_only?q=0.123456',
        '`unrecognised_code`',
    ].join('\n\n');
    expect(cleanThesisMarkdown(source)).toBe(source);
    expect(cleanThesisMarkdown(source, 'en')).toBe(source);
    expect(thesisCodeLabel('unrecognised_code', 'en')).toBe('unrecognised_code');
});

it('translates known inputs but never turns an unknown technical label into prose', () => {
    expect(thesisCodeLabel('valuation_not_publishable', 'en')).toBe('valuation not yet publishable');
    expect(thesisCodeLabel('estimated_inputs', 'en')).toBe('estimated inputs');
    expect(thesisCodeLabel('free_cash_flow_or_fcf_margin', 'en')).toBe('free cash flow or FCF margin');
    expect(thesisCodeLabel('revenue', 'en')).toBe('Revenue');
    expect(thesisCodeLabel('revenue')).toBe('Ingresos');
    expect(thesisCodeLabel('constructor', 'en')).toBe('constructor');
    expect(thesisCodeLabel(url, 'en')).toBe(url);
});

it('does not drop sections that only look like legacy headings inside a source block', () => {
    const content = '```md\n## 24. Análisis narrativo INFERIDO\nnot_publishable\n```\n\nBody';
    expect(cleanThesisMarkdown(content)).toBe(content);
    expect(cleanThesisMarkdown('## 24. Análisis narrativo INFERIDO\nOnly section', 'en'))
        .toBe('## 24. Narrative analysis\nOnly section');
});
