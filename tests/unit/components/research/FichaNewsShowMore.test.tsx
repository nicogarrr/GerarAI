import { fireEvent, render } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';

import { FichaNewsShowMore } from '@/components/research/FichaNewsShowMore';

vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

// «Ver más» de noticias en la ficha (item 3): la sección mantiene todas las
// filas en el DOM (los anclajes de la ficha siguen yendo) y solo las oculta
// por CSS hasta pulsar el botón. jsdom no aplica CSS, así que se fija el
// cableado: clases de ocultación, data-expanded, aria y visibilidad del botón
// por ancho (follow-up del auditor: con 4-5 eventos el corte solo existe en
// móvil y el botón no debe aparecer en desktop).
describe('FichaNewsShowMore', () => {
    it('empieza colapsado con las clases de ocultación literales n+4 (móvil) y n+6 (desktop)', () => {
        const { container } = render(
            <FichaNewsShowMore hasHidden hasHiddenDesktop>
                <div>
                    <table>
                        <tbody>
                            <tr>
                                <td>fila</td>
                            </tr>
                        </tbody>
                    </table>
                </div>
            </FichaNewsShowMore>,
        );
        const section = container.querySelector('section');
        expect(section).not.toBeNull();
        // Los literales equivalen a FICHA_NEWS_SHOW_MORE_MOBILE+1 y
        // _DESKTOP+1 (Tailwind no genera clases interpoladas; los valores de
        // las constantes los fija tests/unit/ficha-news-display.test.ts).
        // El selector de móvil sin límite de ancho también ocultaba la 4.ª y la 5.ª
        // en escritorio, donde ni siquiera hay botón para recuperarlas.
        expect(section).toHaveClass('max-md:[&>div>table>tbody>tr:nth-of-type(n+4)]:hidden');
        expect(section).not.toHaveClass('[&>div>table>tbody>tr:nth-of-type(n+4)]:hidden');
        expect(section?.className).toContain('md:[&>div>table>tbody>tr:nth-of-type(n+6)]:hidden');
        expect(section).toHaveAttribute('data-expanded', 'false');
    });

    it('el botón alterna expandido/colapsado y su aria-expanded, sin quitar la sección', () => {
        const { container, getByRole } = render(
            <FichaNewsShowMore hasHidden hasHiddenDesktop>
                <div>contenido</div>
            </FichaNewsShowMore>,
        );
        const button = getByRole('button');
        expect(button).toHaveAttribute('aria-expanded', 'false');
        expect(button.textContent).toBe('research.flow.showMore');
        fireEvent.click(button);
        const section = container.querySelector('section');
        expect(section).toHaveAttribute('data-expanded', 'true');
        expect(button).toHaveAttribute('aria-expanded', 'true');
        expect(button.textContent).toBe('research.flow.showLess');
        expect(section?.className).not.toContain('nth-of-type');
        fireEvent.click(button);
        expect(section).toHaveAttribute('data-expanded', 'false');
        expect(section?.className).toContain('nth-of-type(n+4)');
    });

    it('sin filas ocultas no hay botón (hasHidden=false)', () => {
        const { queryByRole } = render(
            <FichaNewsShowMore hasHidden={false} hasHiddenDesktop={false}>
                <div>contenido</div>
            </FichaNewsShowMore>,
        );
        expect(queryByRole('button')).toBeNull();
    });

    it('con 4-5 eventos (corte solo en móvil) el botón sale pero se oculta en desktop', () => {
        // Reserva 1 del auditor sobre #6953: hasHidden antes miraba solo el
        // corte móvil (3), así que con 4-5 eventos el botón salía también en
        // desktop sin tener nada oculto allí (su corte es 5). Ahora el botón
        // se renderiza si hay ocultas en móvil y lleva md:hidden cuando en
        // desktop no hay nada oculto.
        const { getByRole } = render(
            <FichaNewsShowMore hasHidden hasHiddenDesktop={false}>
                <div>contenido</div>
            </FichaNewsShowMore>,
        );
        expect(getByRole('button').className).toContain('md:hidden');
    });

    it('colapsado, las 7 filas siguen en el DOM (solo se ocultan por CSS) y el botón mide al menos 44 px (min-h-11)', () => {
        const { container, getByRole } = render(
            <FichaNewsShowMore hasHidden hasHiddenDesktop>
                <div>
                    <table>
                        <tbody>
                            {[1, 2, 3, 4, 5, 6, 7].map((n) => (
                                <tr key={n}>
                                    <td>evento {n}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </FichaNewsShowMore>,
        );
        expect(container.querySelectorAll('tbody > tr')).toHaveLength(7);
        expect(container.querySelector('section')).toHaveAttribute('data-expanded', 'false');
        const cls = getByRole('button').className;
        expect(cls).toContain('min-h-11');
        expect(cls).toContain('min-w-11');
        fireEvent.click(getByRole('button'));
        expect(container.querySelectorAll('tbody > tr')).toHaveLength(7);
    });

    it('con 6+ eventos (corte en ambos anchos) el botón es visible también en desktop', () => {
        const { getByRole } = render(
            <FichaNewsShowMore hasHidden hasHiddenDesktop>
                <div>contenido</div>
            </FichaNewsShowMore>,
        );
        expect(getByRole('button').className).not.toContain('md:hidden');
    });
});

// Cableado en el flujo: solo la ficha (inFicha) lleva el «Ver más» y cada
// condición del botón compara con el cap de su ancho.
describe('NewsEventsFlow integra el «Ver más» solo en la ficha', () => {
    const flow = readFileSync('components/research/NewsEventsFlow.tsx', 'utf8');

    it('envuelve con FichaNewsShowMore solo cuando inFicha, con hasHidden por ancho', () => {
        expect(flow).toContain("import { FichaNewsShowMore } from '@/components/research/FichaNewsShowMore';");
        expect(flow).toContain("import { FICHA_NEWS_SHOW_MORE_DESKTOP, FICHA_NEWS_SHOW_MORE_MOBILE } from '@/lib/ficha-news-display';");
        expect(flow).toContain('return inFicha ? (');
        expect(flow).toContain(
            '<FichaNewsShowMore hasHidden={events.length > FICHA_NEWS_SHOW_MORE_MOBILE} hasHiddenDesktop={events.length > FICHA_NEWS_SHOW_MORE_DESKTOP}>{flowContent}</FichaNewsShowMore>',
        );
    });

    it('fuera de la ficha la sección se pinta en servidor como antes', () => {
        expect(flow).toContain('<section className="rounded-lg border border-gray-800 bg-surface-1 p-5">{flowContent}</section>');
    });
});

// Reserva 2 del auditor sobre #6953: la PR afirmaba que «la búsqueda en
// página no se rompe», pero Ctrl+F no encuentra filas display:none. La
// limitación queda documentada en el código para que nadie la repita (se
// evaluó hidden="until-found": medido en prod 2026-12-07, en desktop la fila
// es display:table-row, donde content-visibility no aplica y no ocultaba
// nada, y en móvil dejaba un residuo de 26 px por fila oculta).
describe('la limitación de Ctrl+F queda documentada', () => {
    it('el componente y la lib documentan que Ctrl+F no encuentra las filas ocultas', () => {
        const component = readFileSync('components/research/FichaNewsShowMore.tsx', 'utf8');
        const lib = readFileSync('lib/ficha-news-display.ts', 'utf8');
        expect(component).toContain('Ctrl+F no encuentra las filas ocultas hasta expandir');
        expect(lib).toContain('Ctrl+F no encuentra');
    });
});
