import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/calendar' }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/components/calendar/CompanyLogo', () => ({
    CompanyLogo: ({ ticker }: { ticker: string }) => <span>{ticker}</span>,
}));

import { FollowedEarningsRow, IrLine } from '@/components/calendar/FollowedEarningsList';
import { IR_REGISTRY, irLiveAssetFor, irRegistryKey } from '@/lib/ir-registry';
import type { FollowedEarningsEvent } from '@/lib/actions/catalysts.actions';

// El registro real no trae ningun evento BME con fecha: se inyecta uno en IBE.MC (y se restaura) para
// comprobar el cableado de la bolsa del evento hacia IrLine e irLiveAssetFor.
const DATE = '2026-10-28';
const EVENT_URL = 'https://ir.test.invalid/ibe/evento';
const LIVE_URL = 'https://ir.test.invalid/ibe/directo';

const ev = (over: Partial<FollowedEarningsEvent> = {}): FollowedEarningsEvent => ({
    ticker: 'IBE', company: 'Iberdrola', exchange: 'BME', origin: 'cartera', date: DATE, session: 'pre_market',
    fiscal_label: 'Sep/2026', confirmed: true, source: 'BME', source_url: null, ...over,
});
const hrefs = (c: HTMLElement) => Array.from(c.querySelectorAll('a')).map((a) => a.getAttribute('href'));

let original: (typeof IR_REGISTRY)[string]['events'];
beforeEach(() => {
    original = IR_REGISTRY['IBE.MC'].events;
    IR_REGISTRY['IBE.MC'].events = [
        { date: DATE, period: 'T3 2026', url: EVENT_URL, assets: [{ kind: 'webcast', url: LIVE_URL, source: 'https://ir.test.invalid/ibe' }] },
    ];
});
afterEach(() => {
    IR_REGISTRY['IBE.MC'].events = original;
});

describe('irRegistryKey', () => {
    it('un ticker desconocido con bolsa BME no se aliasa', () => {
        expect(irRegistryKey('XXX', { exchange: 'BME' })).toBeNull();
    });
    it('IBE con BME resuelve IBE.MC; sin bolsa o con NASDAQ, null', () => {
        expect(irRegistryKey('IBE', { exchange: 'BME' })).toBe('IBE.MC');
        expect(irRegistryKey('IBE', { exchange: 'NASDAQ' })).toBeNull();
        expect(irRegistryKey('IBE', { exchange: null })).toBeNull();
    });
});

describe('IrLine con la bolsa del evento', () => {
    it('BME: pinta el enlace de la pagina del evento', () => {
        const { container } = render(<IrLine ticker="IBE" date={DATE} exchange="BME" />);
        expect(hrefs(container)).toContain(EVENT_URL);
    });
    it.each([null, undefined, 'NASDAQ'])('bolsa %s: no pinta ningun enlace', (exchange) => {
        const { container } = render(<IrLine ticker="IBE" date={DATE} exchange={exchange} />);
        expect(container.querySelectorAll('a')).toHaveLength(0);
    });
});

describe('FollowedEarningsRow pasa la bolsa a IrLine (dia no actual)', () => {
    it('BME: aparece el enlace IR', () => {
        const { container } = render(<ul><FollowedEarningsRow event={ev()} today="2026-10-01" /></ul>);
        expect(hrefs(container)).toContain(EVENT_URL);
    });
    it.each([null, 'NASDAQ'])('bolsa %s: NO aparece el enlace IR', (exchange) => {
        const { container } = render(<ul><FollowedEarningsRow event={ev({ exchange })} today="2026-10-01" /></ul>);
        expect(hrefs(container)).not.toContain(EVENT_URL);
        expect(hrefs(container)).not.toContain(LIVE_URL);
    });
});

describe('FollowedEarningsRow pasa la bolsa a irLiveAssetFor (isToday)', () => {
    it('precondicion: el registro inyectado da directo solo con BME', () => {
        expect(irLiveAssetFor('IBE', DATE, undefined, { exchange: 'BME' })?.asset.url).toBe(LIVE_URL);
        expect(irLiveAssetFor('IBE', DATE, undefined, { exchange: 'NASDAQ' })).toBeNull();
    });
    it('BME y hoy: el enlace de directo aparece una sola vez (el chip no se duplica)', () => {
        const { container } = render(<ul><FollowedEarningsRow event={ev()} today={DATE} /></ul>);
        expect(hrefs(container).filter((h) => h === LIVE_URL)).toHaveLength(1);
        expect(hrefs(container)).toContain(EVENT_URL);
        expect(screen.getByRole('link', { name: /Ver directo oficial/ })).toHaveAttribute('href', LIVE_URL);
    });
    it('BME y otro dia: el chip del directo sigue en la linea IR pero no el boton destacado', () => {
        const { container } = render(<ul><FollowedEarningsRow event={ev()} today="2026-10-27" /></ul>);
        expect(hrefs(container).filter((h) => h === LIVE_URL)).toHaveLength(1);
        expect(screen.queryByRole('link', { name: /Ver directo oficial/ })).toBeNull();
    });
    it.each([null, 'NASDAQ'])('bolsa %s y hoy: ni directo ni enlace IR', (exchange) => {
        const { container } = render(<ul><FollowedEarningsRow event={ev({ exchange })} today={DATE} /></ul>);
        expect(hrefs(container)).not.toContain(LIVE_URL);
        expect(hrefs(container)).not.toContain(EVENT_URL);
    });
});
