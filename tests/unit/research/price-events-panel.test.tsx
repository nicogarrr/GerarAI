import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { PriceEventsPanel } from '@/components/research/PriceEventsPanel';
import { readFileSync } from 'node:fs';

import { EVENT_KIND_ORDER, EVENT_KINDS, type PriceEvent } from '@/lib/market/price-events';

const EVENTS: PriceEvent[] = [
    { id: 'news-1', date: '2026-11-06', kind: 'news', title: 'Titular largo de ejemplo para la lista', detail: null, source: 'Yahoo Finance', source_url: 'https://example.com/noticia' },
];

const t = ((key: string) => key) as never;

function renderPanel() {
    return render(
        <PriceEventsPanel
            events={EVENTS}
            hiddenKinds={new Set()}
            onToggleKind={() => {}}
            onFocus={() => {}}
            hourly={false}
            t={t}
            formatMarketDate={(date) => String(date)}
        />,
    );
}

describe('lista de eventos del gráfico en móvil', () => {
    it('el titular baja a su propia línea en pantallas estrechas', () => {
        renderPanel();
        const title = screen.getByText('Titular largo de ejemplo para la lista');
        // Sin basis-full el titular se quedaba con ~60 px a 390 px y salía
        // una palabra por línea; sm:basis-auto conserva la línea en escritorio.
        expect(title.className).toContain('basis-full');
        expect(title.className).toContain('sm:basis-auto');
        expect(title.className).toContain('flex-1');
    });

    it('la fuente enlaza y abre en pestaña nueva', () => {
        renderPanel();
        const source = screen.getByRole('link', { name: 'Yahoo Finance' });
        expect(source.className).toContain('min-h-11');
        expect(source.className).toContain('min-w-11');
        expect(source.getAttribute('target')).toBe('_blank');
        expect(source.getAttribute('rel')).toContain('noreferrer');
    });
});


it('shows earnings date warnings without requiring an extra click', () => {
    const events: PriceEvent[] = [{ id: 'estimate', date: '2026-11-20', kind: 'results', title: 'Results', detail: 'Date estimated by the source; it may change', source: 'Yahoo Finance' }];
    render(<PriceEventsPanel events={events} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={d => String(d)} />);
    expect(screen.getByText('Date estimated by the source; it may change')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'research.chart.detail' })).toBeNull();
});

it('supports filters, focus, and expandable source details', () => {
    const toggle = vi.fn(), focus = vi.fn();
    const event = { ...EVENTS[0], detail: 'Source detail' };
    const { rerender } = render(<PriceEventsPanel events={[event]} hiddenKinds={new Set()} onToggleKind={toggle} onFocus={focus} hourly t={t} formatMarketDate={d=>String(d)}/>);
    fireEvent.click(screen.getByRole('button', {name:'2026-11-06'}));
    expect(focus).toHaveBeenCalledWith('2026-11-06');
    fireEvent.click(screen.getByRole('button', {name:'research.chart.kindNews'}));
    expect(toggle).toHaveBeenCalledWith('news');
    fireEvent.click(screen.getByRole('button', {name:'research.chart.detail'}));
    expect(screen.getByText('Source detail')).toBeVisible();
    fireEvent.click(screen.getByRole('button', {name:'research.chart.less'}));
    expect(screen.queryByText('Source detail')).toBeNull();
    rerender(<PriceEventsPanel events={[event]} hiddenKinds={new Set(['news'])} onToggleKind={toggle} onFocus={focus} hourly t={t} formatMarketDate={d=>String(d)}/>);
    expect(screen.getByText('research.chart.eventsEmpty')).toBeVisible();
});

it('shows uncertain dividend details without a click', () => {
    const detail = 'research.chart.storedEvent.exDividendUncertain';
    render(<PriceEventsPanel events={[{ ...EVENTS[0], kind: 'ex_dividend', detail }]} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={d=>String(d)}/>);
    expect(screen.getByText(detail)).toBeVisible();
    expect(screen.queryByRole('button', {name: 'research.chart.detail'})).toBeNull();
});

// Auditoría 8, hallazgo 4: «Eventos del periodo» listaba 498 noticias con su
// botón «Detalle», una página interminable. Se pagina a 20 por página.
describe('paginación de eventos del periodo', () => {
    const many: PriceEvent[] = Array.from({ length: 25 }, (_, i) => ({
        id: `news-${i + 1}`, date: `2026-11-${String(28 - i).padStart(2, '0')}`, kind: 'news' as const,
        title: `Evento ${i + 1}`, detail: null, source: 'Fuente', source_url: null,
    }));
    const renderMany = () => render(
        <PriceEventsPanel events={many} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} />,
    );

    it('muestra 20 eventos con contador y carga el resto al pulsar', () => {
        renderMany();
        expect(screen.getByText('Evento 20')).toBeVisible();
        expect(screen.queryByText('Evento 21')).toBeNull();
        expect(screen.getByText('research.chart.eventsShowing')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'research.chart.eventsShowMore' }));
        expect(screen.getByText('Evento 21')).toBeVisible();
        expect(screen.getByText('Evento 25')).toBeVisible();
        expect(screen.queryByRole('button', { name: 'research.chart.eventsShowMore' })).toBeNull();
    });

    it('con 20 eventos o menos no hay botón de cargar más', () => {
        render(
            <PriceEventsPanel events={many.slice(0, 20)} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} />,
        );
        expect(screen.queryByRole('button', { name: 'research.chart.eventsShowMore' })).toBeNull();
    });

    it('al cambiar de rango vuelve a la primera página', () => {
        const { rerender } = renderMany();
        fireEvent.click(screen.getByRole('button', { name: 'research.chart.eventsShowMore' }));
        expect(screen.getByText('Evento 25')).toBeVisible();
        rerender(
            <PriceEventsPanel events={many.map((e) => ({ ...e, id: `other-${e.id}` }))} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} />,
        );
        expect(screen.queryByText('Evento 21')).toBeNull();
    });
});

describe('toggle de burbujas en el gráfico', () => {
    it('llama al toggle y refleja su estado', () => {
        const onToggleMarkers = vi.fn();
        const { rerender } = render(
            <PriceEventsPanel events={EVENTS} hiddenKinds={new Set()} onToggleKind={() => {}} showMarkers onToggleMarkers={onToggleMarkers} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} />,
        );
        const toggle = screen.getByRole('button', { name: 'research.chart.markersToggle' });
        expect(toggle.getAttribute('aria-pressed')).toBe('true');
        fireEvent.click(toggle);
        expect(onToggleMarkers).toHaveBeenCalledTimes(1);
        rerender(
            <PriceEventsPanel events={EVENTS} hiddenKinds={new Set()} onToggleKind={() => {}} showMarkers={false} onToggleMarkers={onToggleMarkers} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} />,
        );
        expect(screen.getByRole('button', { name: 'research.chart.markersToggle' }).getAttribute('aria-pressed')).toBe('false');
    });

    it('sin toggle no se muestra el botón', () => {
        renderPanel();
        expect(screen.queryByRole('button', { name: 'research.chart.markersToggle' })).toBeNull();
    });
});

describe('puntos clicables: leyenda, chips de día y panel del día', () => {
    const dayEvents: PriceEvent[] = [
        { id: 'n1', date: '2026-12-10', kind: 'news', title: 'Titular del día', source: 'Reuters', source_url: 'https://example.com/n' },
        { id: 'r1', date: '2026-12-10', kind: 'results', title: 'Resultados', source: 'SEC' },
    ];
    it('la leyenda explica letra, número y punto blanco', () => {
        render(<PriceEventsPanel events={dayEvents} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} onSelectDay={() => {}} />);
        expect(screen.getByTestId('chart-markers-legend')).toHaveTextContent('research.chart.markersLegend');
    });
    it('la leyenda ES/EN cubre el signo de CADA tipo y explica la agrupación', () => {
        // Cobertura: markersByDay pinta el signo solo con un evento y el
        // número cuando hay varios; la leyenda debe nombrar cada signo de
        // EVENT_KINDS (T tesis y ✓ decisión faltaban) y decir esa regla.
        const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')) as { chart: { markersLegend: string } };
        const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8')) as { chart: { markersLegend: string } };
        for (const kind of EVENT_KIND_ORDER) {
            expect(es.chart.markersLegend, `ES sin el signo de ${kind}`).toContain(EVENT_KINDS[kind].short);
            expect(en.chart.markersLegend, `EN sin el signo de ${kind}`).toContain(EVENT_KINDS[kind].short);
        }
        expect(es.chart.markersLegend).toContain('si hay varios');
        expect(en.chart.markersLegend).toContain('several');
    });
    it('el chip del día abre el panel con materiales primero y cierre del día', () => {
        const select = vi.fn();
        const { rerender } = render(<PriceEventsPanel events={dayEvents} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} onSelectDay={select} />);
        fireEvent.click(screen.getByTestId('chart-day-chips').querySelector('button')!);
        expect(select).toHaveBeenCalledWith('2026-12-10');
        rerender(<PriceEventsPanel events={dayEvents} hiddenKinds={new Set()} onToggleKind={() => {}} onFocus={() => {}} hourly={false} t={t} formatMarketDate={(d) => String(d)} onSelectDay={select} selectedDay="2026-12-10" dayPriceText="Cierre 23,91 US$ · -4,4 % en el día" />);
        const panel = screen.getByTestId('chart-day-panel');
        expect(panel).toHaveTextContent('Cierre 23,91 US$');
        const items = panel.querySelectorAll('li');
        expect(items[0]).toHaveTextContent('Resultados');
        expect(items[1]).toHaveTextContent('Titular del día');
    });
});
