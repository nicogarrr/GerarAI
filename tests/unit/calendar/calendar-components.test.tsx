import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

let pathname = '/calendar';
vi.mock('next/navigation', () => ({ usePathname: () => pathname }));
// EarningsDayStrip usa getT(): sin cookie ni cabecera Accept-Language,
// el servidor muestra el idioma por defecto (es).
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers(),
}));

const getFollowedEarnings = vi.fn();
vi.mock('@/lib/actions/catalysts.actions', () => ({ getFollowedEarnings: (...a: unknown[]) => getFollowedEarnings(...a) }));
const createCalendarFeed = vi.fn();
const revokeCalendarFeed = vi.fn();
vi.mock('@/lib/actions/calendar-feed.actions', () => ({
    createCalendarFeed: (...a: unknown[]) => createCalendarFeed(...a),
    revokeCalendarFeed: (...a: unknown[]) => revokeCalendarFeed(...a),
}));
vi.mock('@/components/calendar/CompanyLogo', () => ({
    CompanyLogo: ({ ticker, className }: { ticker: string; className?: string }) => <span data-testid="logo" className={className}>{ticker}</span>,
}));

import { createFormatters } from '@/lib/format';
import { CalendarTabs } from '@/components/calendar/CalendarTabs';
import EarningsDayStrip from '@/components/calendar/EarningsDayStrip';
import SubscriptionManager, { SubscribeButtons } from '@/components/calendar/SubscriptionManager';
import {
    FollowedEarningsRow,
    EventMaterialsLine,
    IrLine,
    MaterialsLine,
    dayHeading,
    fiscalLabel,
} from '@/components/calendar/FollowedEarningsList';
import type { FollowedEarningsEvent } from '@/lib/actions/catalysts.actions';

const ev = (over: Partial<FollowedEarningsEvent> = {}): FollowedEarningsEvent => ({
    ticker: 'KO', company: 'Coca-Cola', origin: 'cartera', date: '2026-10-28', session: 'pre_market',
    fiscal_label: 'Sep/2026', confirmed: true, source: 'Nasdaq', source_url: 'https://example.com/ko', ...over,
});

beforeEach(() => {
    pathname = '/calendar';
    getFollowedEarnings.mockReset();
    createCalendarFeed.mockReset();
    revokeCalendarFeed.mockReset();
});

describe('CalendarTabs', () => {
    it('incluye la pestaña Macro y la activa solo en /macro-calendar', () => {
        pathname = '/macro-calendar';
        render(<CalendarTabs />);
        expect(screen.getByRole('link', { name: 'Macro y 8-K' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Catalizadores' })).not.toHaveAttribute('aria-current');
    });

    it('marca solo la pestaña de href más largo: /calendar/suscripcion no enciende /calendar', () => {
        pathname = '/calendar/suscripcion';
        render(<CalendarTabs />);
        expect(screen.getByRole('link', { name: 'Suscribir' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Catalizadores' })).not.toHaveAttribute('aria-current');
    });
    it('una subruta enciende su pestaña y /calendar solo la de catalizadores', () => {
        pathname = '/calendar/suscripcion/x';
        const { unmount } = render(<CalendarTabs />);
        expect(screen.getByRole('link', { name: 'Suscribir' })).toHaveAttribute('aria-current', 'page');
        unmount();
        pathname = '/calendar';
        render(<CalendarTabs />);
        expect(screen.getByRole('link', { name: 'Catalizadores' })).toHaveAttribute('aria-current', 'page');
    });
    it('«Catalizadores» es la primera pestaña y enlaza a /calendar', () => {
        pathname = '/macro-calendar';
        render(<CalendarTabs />);
        const links = screen.getAllByRole('link');
        expect(links[0]).toHaveTextContent('Catalizadores');
        expect(links[0]).toHaveAttribute('href', '/calendar');
        expect(links[0]).not.toHaveAttribute('aria-current');
    });
    it('fuera de las pestañas no hay ninguna activa', () => {
        pathname = '/otra';
        render(<CalendarTabs />);
        expect(document.querySelector('[aria-current="page"]')).toBeNull();
    });
    it('muestra un degradado a la derecha solo si hay pestañas fuera de pantalla', () => {
        pathname = '/calendar';
        const widths = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(500);
        const client = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(390);
        const { unmount } = render(<CalendarTabs />);
        expect(screen.getByTestId('calendar-tabs-fade-right')).toBeInTheDocument();
        expect(screen.queryByTestId('calendar-tabs-fade-left')).toBeNull();
        unmount();
        widths.mockReturnValue(390);
        render(<CalendarTabs />);
        expect(screen.queryByTestId('calendar-tabs-fade-right')).toBeNull();
        widths.mockRestore();
        client.mockRestore();
    });
    it('desplaza la barra solo si la pestaña activa no cabe', () => {
        pathname = '/macro-calendar';
        const spy = vi.spyOn(HTMLElement.prototype, 'offsetLeft', 'get').mockReturnValue(500);
        vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100);
        vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(200);
        render(<CalendarTabs />);
        expect(spy).toHaveBeenCalled();
        // left=0 (500-500), right=100 <= 0+200: cabe, no se mueve
        expect(screen.getByRole('navigation', { name: 'Calendarios' }).scrollLeft).toBe(0);
    });
    it('desplaza hacia la derecha si la activa queda fuera por la derecha', () => {
        pathname = '/macro-calendar';
        let call = 0;
        vi.spyOn(HTMLElement.prototype, 'offsetLeft', 'get').mockImplementation(() => (call++ % 2 === 0 ? 900 : 0));
        vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100);
        vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(200);
        render(<CalendarTabs />);
        expect(screen.getByRole('navigation', { name: 'Calendarios' }).scrollLeft).toBe(900 + 100 - 200 + 8);
    });
    it('desplaza hacia la izquierda si la activa queda a la izquierda', () => {
        pathname = '/calendar/suscripcion';
        const { rerender } = render(<CalendarTabs />);
        const nav = screen.getByRole('navigation', { name: 'Calendarios' });
        nav.scrollLeft = 300;
        pathname = '/calendar';
        rerender(<CalendarTabs />);
        expect(nav.scrollLeft).toBe(0);
    });
    it('mantiene la activa visible al estrechar la barra o crecer las etiquetas, no al desplazarla a mano', () => {
        pathname = '/macro-calendar';
        const observed = new Set<Element>();
        let resize: (target: Element) => void = vi.fn();
        vi.spyOn(window, 'ResizeObserver').mockImplementation(class {
            constructor(callback: ResizeObserverCallback) {
                resize = (target: Element) => { if (observed.has(target)) callback([], this); };
            }
            observe(target: Element) { observed.add(target); }
            unobserve(target: Element) { observed.delete(target); }
            disconnect() { observed.clear(); }
        });
        const { unmount } = render(<CalendarTabs />);
        const nav = screen.getByRole('navigation', { name: 'Calendarios' });
        const macro = screen.getByRole('link', { name: 'Macro y 8-K' });
        const first = screen.getByRole('link', { name: 'Catalizadores' });
        let left = 360;
        Object.defineProperty(nav, 'clientWidth', { value: 320 });
        Object.defineProperty(macro, 'offsetLeft', { get: () => left });
        Object.defineProperty(macro, 'offsetWidth', { value: 98 });
        act(() => resize(nav));
        expect(nav.scrollLeft + nav.clientWidth).toBeGreaterThanOrEqual(left + macro.offsetWidth);
        left += 60;
        act(() => resize(first));
        expect(nav.scrollLeft + nav.clientWidth).toBeGreaterThanOrEqual(left + macro.offsetWidth);
        nav.scrollLeft = 0;
        fireEvent.scroll(nav);
        expect(nav.scrollLeft).toBe(0);
        expect(macro).not.toHaveFocus();
        act(() => first.focus());
        act(() => resize(nav));
        expect(nav.scrollLeft).toBe(0);
        expect(first).toHaveFocus();
        act(() => first.blur());
        // El indicador del enlace cambia de tamaño antes de recibir la nueva ruta.
        const pending = first.querySelector('[data-calendar-pending]')!;
        pending.append(document.createElement('span'));
        act(() => resize(first));
        expect(nav.scrollLeft).toBe(0);
        pending.replaceChildren();
        act(() => resize(first));
        expect(nav.scrollLeft + nav.clientWidth).toBeGreaterThanOrEqual(left + macro.offsetWidth);
        unmount();
        expect(observed.size).toBe(0);
    });
    it('muestra la pestaña con foco sin cambiar de página ni activar el enlace', () => {
        render(<CalendarTabs />);
        const nav = screen.getByRole('navigation', { name: 'Calendarios' });
        const macro = screen.getByRole('link', { name: 'Macro y 8-K' });
        Object.defineProperty(nav, 'clientWidth', { value: 320 });
        Object.defineProperty(macro, 'offsetLeft', { value: 360 });
        Object.defineProperty(macro, 'offsetWidth', { value: 98 });
        // El foco de puntero llega antes del clic: no apartar el enlace.
        const pointer = vi.spyOn(macro, 'matches').mockReturnValue(false);
        fireEvent.focus(macro);
        expect(nav.scrollLeft).toBe(0);
        pointer.mockRestore();
        act(() => macro.focus());
        expect(macro).toHaveFocus();
        expect(nav.scrollLeft + nav.clientWidth).toBeGreaterThanOrEqual(macro.offsetLeft + macro.offsetWidth);
        const first = screen.getByRole('link', { name: 'Catalizadores' });
        expect(first).toHaveAttribute('aria-current', 'page');
        act(() => first.focus());
        expect(nav.scrollLeft).toBe(0);
    });
});

describe('EarningsDayStrip', () => {
    const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
    const plus = (n: number) => {
        const d = new Date(`${today}T00:00:00Z`);
        d.setUTCDate(d.getUTCDate() + n);
        return d.toISOString().slice(0, 10);
    };
    it('si el backend falla, no pinta nada (no rompe la home)', async () => {
        getFollowedEarnings.mockRejectedValue(new Error('down'));
        expect(await EarningsDayStrip()).toBeNull();
    });
    it('sin empresas seguidas se omite', async () => {
        getFollowedEarnings.mockResolvedValue({ followed_count: 0, days: [] });
        expect(await EarningsDayStrip()).toBeNull();
    });
    it('sin eventos en los 7 días se omite entera (no siete «Sin eventos»)', async () => {
        getFollowedEarnings.mockResolvedValue({
            followed_count: 3,
            days: [{ date: today, events: [] }, { date: plus(1), events: [] }],
        });
        expect(await EarningsDayStrip()).toBeNull();
    });
    it('pinta 7 días con Hoy/Mañana y cuenta eventos (sin «+N»: el contador dice el total una sola vez)', async () => {
        getFollowedEarnings.mockResolvedValue({
            followed_count: 3,
            days: [
                { date: today, events: [ev({ ticker: 'A' }), ev({ ticker: 'B' }), ev({ ticker: 'C' }), ev({ ticker: 'D' })] },
                { date: plus(1), events: [ev({ ticker: 'E', company: '' })] },
            ],
        });
        render(await EarningsDayStrip());
        expect(screen.getAllByRole('link', { name: /^Resultados del/ })).toHaveLength(7);
        expect(screen.getByText('Hoy')).toBeInTheDocument();
        expect(screen.getByText('Mañana')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /4 eventos$/ })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /1 evento$/ })).toBeInTheDocument();
        expect(screen.queryByText(/^\+\d+$/)).toBeNull();
        expect(screen.getAllByText('Sin eventos')).toHaveLength(5);
        expect(screen.getByRole('link', { name: 'Ver todo' })).toHaveAttribute('href', '/calendar/resultados');
    });
    it('cada tarjeta enlaza a su día en /calendar/resultados para ver todas las empresas', async () => {
        getFollowedEarnings.mockResolvedValue({
            followed_count: 3,
            days: [{ date: plus(2), events: [ev({ ticker: 'A' }), ev({ ticker: 'B' }), ev({ ticker: 'C' })] }],
        });
        render(await EarningsDayStrip());
        const card = screen.getByRole('link', { name: /3 eventos$/ });
        expect(card).toHaveAttribute('href', `/calendar/resultados#d-${plus(2)}`);
        // El ancla existe en la página de resultados: <h2 id={`d-${day.date}`}>.
        // Días sin eventos conservan el enlace (sin ancla destino, no pasa nada).
        expect(screen.getAllByRole('link', { name: /Sin eventos$/ })[0]).toHaveAttribute('href', expect.stringMatching(/^\/calendar\/resultados#d-\d{4}-\d{2}-\d{2}$/));
    });
    it('un día con 3 empresas enseña los 3 logos apilados a tamaño completo (pedido de Nico 1-nov-2026)', async () => {
        getFollowedEarnings.mockResolvedValue({
            followed_count: 3,
            days: [{ date: today, events: [ev({ ticker: 'A' }), ev({ ticker: 'B' }), ev({ ticker: 'C' })] }],
        });
        render(await EarningsDayStrip());
        // 3 eventos: los 3 logos a tamaño completo (size-9), superpuestos con
        // anillo para leerse por separado; sin «+N» (el contador ya dice 3).
        const logos = screen.getAllByTestId('logo');
        expect(logos).toHaveLength(3);
        const fila = logos[0].parentElement as HTMLElement;
        expect(fila.className).toMatch(/-space-x-/);
        for (const logo of logos) {
            expect(logo.className).toMatch(/\bsize-9\b/);
            expect(logo.className).toMatch(/\bring-2\b/);
        }
        expect(screen.queryByText(/^\+\d+$/)).toBeNull();
    });
    it('con 4+ empresas se apilan 3 logos y el contador sigue diciendo el total', async () => {
        getFollowedEarnings.mockResolvedValue({
            followed_count: 4,
            days: [{ date: today, events: [ev({ ticker: 'A' }), ev({ ticker: 'B' }), ev({ ticker: 'C' }), ev({ ticker: 'D' })] }],
        });
        render(await EarningsDayStrip());
        expect(screen.getAllByTestId('logo')).toHaveLength(3);
        expect(screen.getByRole('link', { name: /4 eventos$/ })).toBeInTheDocument();
        expect(screen.queryByText(/^\+\d+$/)).toBeNull();
    });
    it('la tira ancla el scroll a tarjetas enteras (sin descansos a media tarjeta)', async () => {
        // Captura de prod 30-oct-2026 (390 px): la primera tarjeta aparecía
        // cortada por el borde izquierdo cuando la tira quedaba a medio
        // desplazar. snap-mandatory + scroll-pl-4 fuerzan el reposo sobre una
        // tarjeta entera, respetando el sangrado px-4 del borde.
        getFollowedEarnings.mockResolvedValue({ followed_count: 1, days: [{ date: today, events: [ev()] }] });
        render(await EarningsDayStrip());
        const card = screen.getAllByRole('link', { name: /^Resultados del/ })[0];
        const scroller = card.parentElement as HTMLElement;
        expect(scroller.className).toMatch(/\bsnap-x\b/);
        expect(scroller.className).toMatch(/\bsnap-mandatory\b/);
        expect(scroller.className).toMatch(/\bscroll-pl-4\b/);
        expect(card.className).toMatch(/\bsnap-start\b/);
    });
    it('la tira horizontal contiene sus etiquetas sr-only (sin desborde de la página en móvil)', async () => {
        // Suite E2E de flujos (28-oct-2026), /inicio a 375 px: las etiquetas
        // sr-only (position:absolute) de las tarjetas no tenían un ancestro
        // posicionado dentro del carrusel, se escapaban de su overflow-x-auto
        // y ensanchaban el viewport de layout a 819 px (página desplazable en
        // horizontal). El carrusel tiene que ser su bloque contenedor.
        getFollowedEarnings.mockResolvedValue({ followed_count: 1, days: [{ date: today, events: [ev()] }] });
        render(await EarningsDayStrip());
        const card = screen.getAllByRole('link', { name: /^Resultados del/ })[0];
        const scroller = card.parentElement as HTMLElement;
        expect(scroller.className).toMatch(/\boverflow-x-auto\b/);
        expect(scroller.className).toMatch(/(^|\s)relative(\s|$)/);
        expect(card.querySelectorAll('.sr-only').length).toBeGreaterThan(0);
    });
});

describe('FollowedEarningsList helpers', () => {
    it('fiscalLabel: formato Mmm/AAAA se reescribe y traduce meses ingleses, el desconocido se muestra tal cual, null es null', () => {
        expect(fiscalLabel('Sep/2026')).toBe('Cierre Sep 2026');
        expect(fiscalLabel('Dec/2026')).toBe('Cierre Dic 2026');
        expect(fiscalLabel('Aug/2026')).toBe('Cierre Ago 2026');
        expect(fiscalLabel('Q3 FY26')).toBe('Q3 FY26');
        expect(fiscalLabel(null)).toBeNull();
        expect(fiscalLabel('')).toBeNull();
    });
    it('dayHeading distingue hoy, mañana y otro día', () => {
        expect(dayHeading('2026-10-20', '2026-10-20')).toMatch(/^Hoy, /);
        expect(dayHeading('2026-10-21', '2026-10-20')).toMatch(/^Mañana, /);
        const other = dayHeading('2026-10-23', '2026-10-20');
        expect(other).not.toMatch(/^Hoy|^Mañana/);
        expect(other).toMatch(/23/);
    });
    it('dayHeading usa el idioma del formateador recibido (sin él, español)', () => {
        // Repro: la página en inglés mostraba los títulos de día en español.
        const en = createFormatters('en');
        expect(dayHeading('2026-10-23', '2026-10-20', undefined, en)).toContain('Oct 23');
        expect(dayHeading('2026-10-23', '2026-10-20', undefined, en)).not.toContain('23 oct');
        expect(dayHeading('2026-10-23', '2026-10-20')).toContain('23 oct');
    });
});

describe('MaterialsLine', () => {
    const base = { filed_at: '2026-10-20', filing_url: null, documents: [] };
    it('sin dato o sin cobertura no pinta nada', () => {
        expect(render(<MaterialsLine materials={undefined} />).container).toBeEmptyDOMElement();
        expect(render(<MaterialsLine materials={{ ...base, status: 'sin_cobertura_sec' }} />).container).toBeEmptyDOMElement();
        expect(render(<MaterialsLine materials={{ ...base, status: 'periodo_no_coincide' }} />).container).toBeEmptyDOMElement();
    });
    it('no_disponible y sin_filing dicen lo que pasa', () => {
        render(<MaterialsLine materials={{ ...base, status: 'no_disponible' }} />);
        expect(screen.getByText('Enlace no disponible')).toBeInTheDocument();
        render(<MaterialsLine materials={{ ...base, status: 'sin_filing' }} />);
        expect(screen.getByText(/Sin 8-K de resultados/)).toBeInTheDocument();
    });
    it('ok sin documentos se trata como sin 8-K', () => {
        render(<MaterialsLine materials={{ ...base, status: 'ok' }} />);
        expect(screen.getByText(/Sin 8-K de resultados/)).toBeInTheDocument();
    });
    it('ok con documentos enlaza cada uno en pestaña nueva y muestra la fecha de la SEC', () => {
        render(<MaterialsLine materials={{ ...base, status: 'ok', documents: [{ kind: 'nota_prensa', url: 'https://sec.gov/a', label: 'Nota de resultados', exhibit: 'EX-99.1' }] }} />);
        const link = screen.getByRole('link', { name: /Nota de resultados/ });
        expect(link).toHaveAttribute('href', 'https://sec.gov/a');
        expect(link).toHaveAttribute('target', '_blank');
        expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'));
        expect(screen.getByText('SEC · 20 oct 2026')).toBeInTheDocument();
    });
    it('la fecha de la SEC sigue el idioma del formateador recibido', () => {
        // Repro: con la interfaz en inglés la fecha salía en español («20 oct 2026»).
        const en = createFormatters('en');
        render(<MaterialsLine materials={{ ...base, status: 'ok', documents: [{ kind: 'nota_prensa', url: 'https://sec.gov/a', label: 'Nota de resultados', exhibit: 'EX-99.1' }] }} f={en} />);
        expect(screen.getByText('SEC · Oct 20, 2026')).toBeInTheDocument();
        expect(screen.queryByText('SEC · 20 oct 2026')).not.toBeInTheDocument();
    });
    it('EventMaterialsLine toma solo la fila de su clave', async () => {
        const promise = Promise.resolve({ 'KO#1': { ...base, status: 'no_disponible' as const } });
        render(await EventMaterialsLine({ promise, eventKey: 'KO#1' }));
        expect(screen.getByText('Enlace no disponible')).toBeInTheDocument();
        const none = await EventMaterialsLine({ promise, eventKey: 'otra' });
        expect(render(none).container).toBeEmptyDOMElement();
    });
});

describe('IrLine', () => {
    it('ticker fuera del registro: nada', () => {
        expect(render(<IrLine ticker="ZZZZ" date="2026-10-28" />).container).toBeEmptyDOMElement();
    });
    it('fecha con página de evento: enlace al evento y sus archivos oficiales', () => {
        render(<IrLine ticker="meta" date="2026-10-21" />);
        expect(screen.getByRole('link', { name: /Evento T3 2026 en IR/ })).toHaveAttribute('href', expect.stringContaining('Q3-2026-Earnings-Call'));
        expect(screen.getByRole('link', { name: /Webcast/ })).toHaveAttribute('target', '_blank');
        expect(screen.getByRole('link', { name: /Presentación/ })).toBeInTheDocument();
    });
    it('fecha sin página: solo la sección general, y el aviso lo dice', () => {
        render(<IrLine ticker="TSLA" date="2026-10-22" />);
        const link = screen.getByRole('link', { name: /Documentos y eventos \(IR\)/ });
        expect(link).toHaveAttribute('href', 'https://ir.tesla.com/');
        expect(link.getAttribute('title')).toContain('no la página de este evento');
        expect(screen.queryByRole('link', { name: /Evento/ })).not.toBeInTheDocument();
    });
});

describe('FollowedEarningsRow', () => {
    it('muestra sesión, cierre, fuente y enlace a la ficha con el ticker codificado', () => {
        render(<ul><FollowedEarningsRow event={ev({ ticker: 'BRK.B' })} /></ul>);
        expect(screen.getByText('Antes de apertura')).toBeInTheDocument();
        expect(screen.getByText('Cierre Sep 2026')).toBeInTheDocument();
        expect(screen.queryByText('Estimada')).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Abrir el documento de la fecha de BRK.B (enlace externo)' })).toHaveAttribute('href', 'https://example.com/ko');
        expect(screen.getByRole('link', { name: 'Abrir Coca-Cola' })).toHaveAttribute('href', '/research/BRK.B');
    });
    it('sin sesión: hora por confirmar; estimada marcada; sin fuente no hay enlace de fuente; sin empresa usa el ticker', () => {
        render(<ul><FollowedEarningsRow event={ev({ session: null, confirmed: false, source_url: null, fiscal_label: null, company: '' })} materialsSlot={<span>slot</span>} /></ul>);
        expect(screen.getByText('Hora por confirmar')).toBeInTheDocument();
        expect(screen.getByText('Estimada')).toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /documento de la fecha/ })).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Abrir KO' })).toBeInTheDocument();
        expect(screen.getByText('slot')).toBeInTheDocument();
    });
    it('tras el cierre', () => {
        render(<ul><FollowedEarningsRow event={ev({ session: 'after_market', confirmed: null })} /></ul>);
        expect(screen.getByText('Tras el cierre')).toBeInTheDocument();
        expect(screen.queryByText('Estimada')).not.toBeInTheDocument();
    });
    it('sin etiquetas de fuente visibles (decisión de producto 2026-10-31)', () => {
        const { container } = render(<ul><FollowedEarningsRow event={ev()} /></ul>);
        expect(container.textContent).not.toMatch(/Fuente/);
        expect(container.querySelector('[title*="Fuente"]')).toBeNull();
    });
});

describe('FollowedEarningsRow: directo oficial el día del evento', () => {
    const metaEvent = () => ev({ ticker: 'META', company: 'Meta Platforms', date: '2026-10-21' });
    it('el día del evento con directo verificado: botón destacado y sin chip duplicado en IrLine', () => {
        render(<ul><FollowedEarningsRow event={metaEvent()} today="2026-10-21" /></ul>);
        const live = screen.getByRole('link', { name: /Ver directo oficial/ });
        expect(live).toHaveAttribute('href', 'https://events.q4inc.com/attendee/132342320');
        expect(live).toHaveAttribute('target', '_blank');
        expect(live.getAttribute('title')).toMatch(/verificado el \d{4}-\d{2}-\d{2}/);
        // IrLine sigue enlazando la página del evento y la presentación, pero no repite el webcast.
        expect(screen.getByRole('link', { name: /Evento T3 2026 en IR/ })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Presentación/ })).toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /^Webcast$/ })).not.toBeInTheDocument();
    });
    it('otro día o sin today: no hay botón destacado y el webcast queda en IrLine como siempre', () => {
        const { unmount } = render(<ul><FollowedEarningsRow event={metaEvent()} today="2026-10-22" /></ul>);
        expect(screen.queryByRole('link', { name: /Ver directo oficial/ })).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: /^Webcast$/ })).toBeInTheDocument();
        unmount();
        render(<ul><FollowedEarningsRow event={metaEvent()} /></ul>);
        expect(screen.queryByRole('link', { name: /Ver directo oficial/ })).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: /^Webcast$/ })).toBeInTheDocument();
    });
    it('el día del evento sin directo verificado en el registro: no hay botón', () => {
        render(<ul><FollowedEarningsRow event={ev()} today="2026-10-28" /></ul>);
        expect(screen.queryByRole('link', { name: /Ver directo oficial/ })).not.toBeInTheDocument();
    });
    it('emisor con webcast verificado en el registro (ASTS): el botón apunta al webcast oficial', () => {
        render(<ul><FollowedEarningsRow event={ev({ ticker: 'ASTS', company: 'AST SpaceMobile', date: '2026-11-09' })} today="2026-11-09" /></ul>);
        expect(screen.getByRole('link', { name: /Ver directo oficial/ })).toHaveAttribute('href', expect.stringContaining('choruscall.com'));
    });
});

describe('SubscribeButtons', () => {
    it('apple usa webcal://, google y outlook codifican el enlace y abren pestaña nueva', () => {
        render(<SubscribeButtons origin="https://gerarai.vercel.app" token="tok" />);
        const cta = () => screen.getByRole('link', { name: /Suscribirse con/ });
        expect(cta()).toHaveAttribute('href', 'webcal://gerarai.vercel.app/api/calendar-feed/tok.ics');
        expect(cta()).not.toHaveAttribute('target');
        expect(screen.getByLabelText('Enlace de suscripción')).toHaveValue('https://gerarai.vercel.app/api/calendar-feed/tok.ics');
        fireEvent.click(screen.getByRole('tab', { name: 'google' }));
        expect(cta().getAttribute('href')).toBe(`https://calendar.google.com/calendar/r?cid=${encodeURIComponent('webcal://gerarai.vercel.app/api/calendar-feed/tok.ics')}`);
        expect(cta()).toHaveAttribute('target', '_blank');
        fireEvent.click(screen.getByRole('tab', { name: 'outlook' }));
        expect(cta().getAttribute('href')).toContain('outlook.live.com/calendar/0/addfromweb?url=' + encodeURIComponent('https://gerarai.vercel.app/api/calendar-feed/tok.ics'));
        expect(screen.getByRole('tab', { name: 'outlook' })).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByText('Confirma «Suscribirse» en Outlook.')).toBeInTheDocument();
    });
    it('copiar escribe el https en el portapapeles y muestra Copiado un momento', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
        render(<SubscribeButtons origin="http://localhost:3000" token="t" />);
        const input = screen.getByLabelText('Enlace de suscripción');
        fireEvent.focus(input);
        fireEvent.click(screen.getByRole('button', { name: 'Copiar' }));
        await screen.findByRole('button', { name: 'Copiado' });
        expect(writeText).toHaveBeenCalledWith('http://localhost:3000/api/calendar-feed/t.ics');
        act(() => { vi.advanceTimersByTime(2100); });
        expect(screen.getByRole('button', { name: 'Copiar' })).toBeInTheDocument();
        vi.useRealTimers();
    });
});

describe('SubscriptionManager', () => {
    const inactive = { active: false, scope: null, created_at: null, last_used_at: null } as const;
    const active = { active: true, scope: 'followed', created_at: '2026-10-20T10:00:00Z', last_used_at: null } as const;
    it('por defecto el filtro es watchlist (menos expuesto) y se puede cambiar antes de crear', async () => {
        createCalendarFeed.mockResolvedValue({ token: 'abc' });
        render(<SubscriptionManager initialState={inactive} origin="https://x.test" />);
        expect(screen.getByRole('button', { name: 'Solo la watchlist' })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByText(/tu cartera no se comparte/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Cartera y watchlist' }));
        expect(screen.getByText(/posiciones de tu cartera y de tu watchlist/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Crear suscripción' }));
        await screen.findByRole('region', { name: 'Configuración' });
        expect(createCalendarFeed).toHaveBeenCalledWith('followed');
        expect(screen.getByLabelText('Enlace de suscripción')).toHaveValue('https://x.test/api/calendar-feed/abc.ics');
        expect(screen.getByRole('region', { name: 'Suscripción activa' })).toBeInTheDocument();
        expect(screen.queryByRole('region', { name: 'Filtro' })).not.toBeInTheDocument();
    });
    it('si crear falla muestra el error y no activa nada', async () => {
        createCalendarFeed.mockRejectedValue(new Error('x'));
        render(<SubscriptionManager initialState={inactive} origin="https://x.test" />);
        fireEvent.click(screen.getByRole('button', { name: 'Crear suscripción' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo crear la suscripción');
        expect(screen.getByRole('button', { name: 'Crear suscripción' })).toBeInTheDocument();
    });
    it('activa: regenerar conserva el filtro y revocar vuelve al estado inicial', async () => {
        createCalendarFeed.mockResolvedValue({ token: 'new' });
        revokeCalendarFeed.mockResolvedValue(undefined);
        render(<SubscriptionManager initialState={active} origin="https://x.test" />);
        expect(screen.getByText('Cartera y watchlist')).toBeInTheDocument();
        expect(screen.getByText(/creada el/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Regenerar enlace' }));
        // Regenerar pide confirmación: sin confirmar no se crea nada.
        expect(createCalendarFeed).not.toHaveBeenCalled();
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Regenerar enlace' }));
        await screen.findByLabelText('Enlace de suscripción');
        expect(createCalendarFeed).toHaveBeenCalledWith('followed');
        // El enlace aparece antes de que termine useTransition; espera el
        // botón operativo antes de simular el siguiente gesto del usuario.
        await waitFor(() => expect(screen.getByRole('button', { name: 'Desactivar' })).toBeEnabled());
        fireEvent.click(screen.getByRole('button', { name: 'Desactivar' }));
        expect(revokeCalendarFeed).not.toHaveBeenCalled();
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Desactivar' }));
        await screen.findByRole('button', { name: 'Crear suscripción' });
        expect(revokeCalendarFeed).toHaveBeenCalledTimes(1);
        expect(screen.queryByLabelText('Enlace de suscripción')).not.toBeInTheDocument();
    }, 10_000);

    it('si desactivar falla, sigue activa y avisa', async () => {
        revokeCalendarFeed.mockRejectedValue(new Error('x'));
        render(<SubscriptionManager initialState={active} origin="https://x.test" />);
        fireEvent.click(screen.getByRole('button', { name: 'Desactivar' }));
        expect(revokeCalendarFeed).not.toHaveBeenCalled();
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Desactivar' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo desactivar');
        expect(revokeCalendarFeed).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('region', { name: 'Suscripción activa' })).toBeInTheDocument();
    });
});
void waitFor;
