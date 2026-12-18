import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ThesisDecisionCard, ThesisDecisionCardSkeleton } from '@/components/research/ThesisDecisionCard';

const thesis = {
    version: 3,
    status: 'published',
    created_at: '2026-12-01T10:00:00Z',
    rating: 'buy',
    expected_value: '120',
    current_price: '100',
    base_value: '110',
    margin_of_safety: '0.1667',
    decision_valuation: { expected_value: 120, currency: 'USD', share_basis: 'ordinary_share' as const, price: 100, price_currency: 'USD', price_as_of: '2026-11-30' },
    catalysts: [{ label: 'Resultados', date: '2027-01-28' }],
    invalidation_criteria: ['Margen bruto < 40 %'],
};

describe('ThesisDecisionCard', () => {
    it('resume veredicto, valor esperado, margen, catalizadores e invalidación', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).toHaveTextContent('Resumen de decisión');
        expect(card).toHaveTextContent('compra');
        expect(card).toHaveTextContent(/120,00/);
        expect(card).toHaveTextContent(/100,00/);
        expect(card).toHaveTextContent('Resultados');
        expect(card).toHaveTextContent('Margen bruto < 40 %');
        const link = screen.getByRole('link', { name: /Cómo acertamos/ });
        expect(link).toHaveAttribute('href', '/track-record');
    });

    it('el título se anuncia una sola vez: heading sin landmark region que lo repita (QA 15-dic-2026)', () => {
        // La tarjeta era <section aria-label="Resumen de decisión"> con el h3
        // homónimo dentro: el árbol de accesibilidad leía el título dos veces
        // y el QA en prod lo reportó como «Resumen de decisión repetido».
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        expect(screen.getByRole('heading', { name: 'Resumen de decisión' })).toBeInTheDocument();
        expect(screen.queryByRole('region', { name: 'Resumen de decisión' })).toBeNull();
        expect(screen.getAllByRole('heading', { name: 'Resumen de decisión' })).toHaveLength(1);
    });

    it('el aviso de investigación (no asesoramiento) va tras la (i) del título y la fecha es de generación, no de revisión', async () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent('Investigación, no asesoramiento financiero');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(await screen.findByRole('dialog')).toHaveTextContent('Investigación, no asesoramiento financiero');
        expect(card).toHaveTextContent(/Generada: /);
        expect(card).not.toHaveTextContent('Última revisión');
    });

    it('quema de caja también lleva el aviso tras la (i)', async () => {
        const row = {
            ...thesis,
            status: 'quema_de_caja',
            executive_summary: 'Quema de caja: en el último ejercicio la empresa consumió caja.',
            valuation_basis: { insufficient_signature: { reason: 'Quema de caja', engine: 'standard_dcf', method: 'standard_dcf' } },
        };
        render(<ThesisDecisionCard thesis={row} model={{ publishable: false }} currency="USD" locale="es" />);
        expect(screen.getByTestId('thesis-decision-cash-burn')).toBeInTheDocument();
        expect(screen.getByTestId('thesis-decision-cash-burn')).not.toHaveTextContent('Investigación, no asesoramiento financiero');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(await screen.findByRole('dialog')).toHaveTextContent('Investigación, no asesoramiento financiero');
    });

    it('las cifras no se solapan en tarjetas estrechas: grid auto-fit en vez de 3 columnas fijas', () => {
        // A xl la tarjeta gemela queda a ~297px y sm:grid-cols-3 daba vías de ~70px:
        // «164,69 US$» (99px, NBSP no parte) se montaba sobre la celda vecina
        // (medido en prod a 1280px, 3 dic 2026).
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        const dl = document.querySelector('#thesis-decision-card dl, [data-testid=thesis-decision-card] dl');
        expect(dl).not.toBeNull();
        expect(dl!.className).not.toContain('sm:grid-cols-3');
        // Token exacto con prefijo sm:: sin él, el mutante «quitar sm:» pasaba
        // y móvil quedaría con vías estrechas en el teléfono.
        expect(dl!.className.split(/\s+/)).toContain('sm:[grid-template-columns:repeat(auto-fit,minmax(8rem,1fr))]');
    });

    it('catalizadores e invalidación se apilan cuando la tarjeta es estrecha (grid auto-fit)', () => {
        // A xl la tarjeta queda a ~297px (xl:grid-cols-2 de la zona de tesis) y
        // md:grid-cols-2 fijo daba columnas de ~106px: cada ítem partía casi cada
        // palabra (medido en prod a 1280px, 3 dic 2026).
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        const sublists = document.querySelector('[data-testid=thesis-decision-card] .border-t.grid');
        expect(sublists).not.toBeNull();
        expect(sublists!.className).not.toContain('md:grid-cols-2');
        // Token exacto con prefijo md:: sin él, el mutante «quitar md:» pasaba
        // y entre ~480 y 767px saldrían 2 columnas de ~224px en vez de 1.
        expect(sublists!.className.split(/\s+/)).toContain('md:[grid-template-columns:repeat(auto-fit,minmax(14rem,1fr))]');
    });

    it('muestra el enlace a /track-record localizado en inglés', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="en" />);
        const link = screen.getByRole('link', { name: /How we did/ });
        expect(link).toHaveAttribute('href', '/track-record');
    });

    it('no pinta un borrador sin auditar ni una tesis sin cifras publicables', () => {
        const { container } = render(
            <ThesisDecisionCard thesis={{ ...thesis, status: 'draft' }} model={{ publishable: true }} currency="USD" />,
        );
        expect(container).toBeEmptyDOMElement();
        const { container: withheld } = render(
            <ThesisDecisionCard thesis={thesis} model={{ publishable: false }} currency="USD" />,
        );
        expect(withheld).toBeEmptyDOMElement();
    });

    it('el enlace a /track-record mide 44px en móvil (min-h-11 como token exacto)', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        const link = screen.getByRole('link', { name: /Cómo acertamos/ });
        expect(link.className.split(/\s+/)).toContain('min-h-11');
        expect(link.className.split(/\s+/)).toContain('sm:min-h-0');
    });

    describe('variante compact (primera pantalla móvil)', () => {
        const renderCompact = (ticker?: string) =>
            render(<ThesisDecisionCard compact ticker={ticker} thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);

        it('mantiene veredicto y cifras pero omite catalizadores, invalidaciones y el pie completo', () => {
            renderCompact('AAPL');
            const card = screen.getByTestId('thesis-decision-card');
            expect(card).toHaveTextContent('compra');
            expect(card).toHaveTextContent(/120,00/);
            expect(card).not.toHaveTextContent('Resultados');
            expect(card).not.toHaveTextContent('Margen bruto < 40 %');
            expect(card.querySelectorAll('ul')).toHaveLength(0);
            expect(screen.queryByRole('link', { name: /Cómo acertamos/ })).toBeNull();
            // La variante compacta no repite el disclaimer visible: va en la (i).
            expect(card).not.toHaveTextContent('Investigación, no asesoramiento financiero');
            expect(screen.getByRole('button', { name: /Más información/ })).toBeInTheDocument();
        });

        it('la tarjeta completa sigue pintando las listas (contraste con compact)', () => {
            render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
            const card = screen.getByTestId('thesis-decision-card');
            expect(card).toHaveTextContent('Resultados');
            expect(card).toHaveTextContent('Margen bruto < 40 %');
            expect(card.querySelectorAll('ul')).toHaveLength(2);
        });

        it('enlaza a #tesis-actual con el ticker codificado', () => {
            renderCompact('BRK.B/X y');
            const link = screen.getByRole('link');
            expect(link).toHaveAttribute('href', '/research/BRK.B%2FX%20y#tesis-actual');
            renderCompact('AAPL');
            expect(screen.getAllByRole('link')[1]).toHaveAttribute('href', '/research/AAPL#tesis-actual');
        });

        it('sin ticker no pinta ningún enlace', () => {
            renderCompact(undefined);
            expect(screen.getByTestId('thesis-decision-card')).toBeInTheDocument();
            expect(screen.queryByRole('link')).toBeNull();
        });

        it('el enlace mide 44px en móvil (min-h-11 y sm:min-h-0 como tokens exactos)', () => {
            renderCompact('AAPL');
            const tokens = screen.getByRole('link').className.split(/\s+/);
            expect(tokens).toContain('min-h-11');
            expect(tokens).toContain('sm:min-h-0');
        });
    });
});

describe('rating belongs to the thesis, not the current quote', () => {
    it.each([
        ['es', /Valoración de la tesis.*1 dic 2026.*compra/i],
        ['en', /Thesis rating.*Dec 1, 2026.*buy/i],
    ] as const)('attributes and dates the compact badge with no valuation evidence (%s)', (locale, badge) => {
        render(<ThesisDecisionCard compact thesis={{ ...thesis, decision_valuation: null }} model={{ publishable: true }} locale={locale} />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).toHaveTextContent(badge);
        expect(card).toHaveTextContent(locale === 'es' ? 'N/D' : 'N/A');
    });
});

describe('ThesisDecisionCard: un solo precio actual por ficha', () => {
    const msft = { ...thesis, expected_value: '500', current_price: '506.24', base_value: '480', margin_of_safety: '-0.0125', decision_valuation: { ...thesis.decision_valuation, expected_value: 500, price: 506.24 } };

    it('con cotización viva, «Precio actual» y el margen salen del precio vivo y no del de la tesis', () => {
        render(<ThesisDecisionCard thesis={msft} model={{ publishable: true }} currency="USD" locale="es" livePrice={{ price: 468.12, currency: 'USD', label: 'Precio actual' }} />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).toHaveTextContent('Precio actual');
        expect(card).toHaveTextContent(/468,12/);
        // (500 - 468,12) / 500 = 6,4 %
        expect(card).toHaveTextContent(/6,4/);
        // La cifra de la tesis solo aparece rotulada con su fecha.
        const note = screen.getByTestId('thesis-decision-snapshot-note');
        expect(note).toHaveTextContent(/506,24/);
        expect(note).toHaveTextContent(/Precio de referencia de la tesis/);
        const currentCell = screen.getByText('Precio actual').closest('div');
        expect(currentCell).toHaveTextContent(/468,12/);
        expect(currentCell).not.toHaveTextContent(/506,24/);
    });

    it('sin cotización viva, el precio y el margen se rotulan como de la tesis, nunca «Precio actual»', () => {
        render(<ThesisDecisionCard thesis={msft} model={{ publishable: true }} currency="USD" locale="es" />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent('Precio actual');
        expect(card).toHaveTextContent(/Precio al /);
        expect(card).toHaveTextContent(/Margen al /);
        expect(card).toHaveTextContent(/506,24/);
    });

    it('una cotización en otra divisa no se mezcla con las cifras de la tesis', () => {
        render(<ThesisDecisionCard thesis={msft} model={{ publishable: true }} currency="USD" locale="es" livePrice={{ price: 430, currency: 'EUR', label: 'Cotización del listado' }} />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent('Precio actual');
        expect(card).toHaveTextContent(/430,00/);
        // Sin par vivo comparable, la celda no dice N/D mientras la nota
        // calcula: muestra el margen fechado de la tesis con su rótulo.
        expect(screen.getByText(/Margen al/).closest('div')).not.toHaveTextContent('N/D');
        expect(screen.queryByTestId('thesis-decision-snapshot-note')).not.toBeInTheDocument();
    });
});

describe('coherencia precio/catalizadores (15-dic-2026)', () => {
    it('«precio incompleto» no se pinta habiendo precio fechado de la tesis', () => {
        render(<ThesisDecisionCard thesis={{ ...thesis, rating: 'incomplete_price' }} model={{ publishable: true }} currency="USD" locale="es" />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent(/precio incompleto/i);
        expect(card).toHaveTextContent(/100,00/);
    });

    it('canónico publicable pero antiguo no compite como valor actual ni da margen vivo', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es"
            livePrice={{ price: 100, currency: 'USD', label: 'Precio actual' }}
            canonicalFairValue={{ value: 999, currency: 'USD', share_basis: 'ordinary_share', label: 'tesis antigua', publishable: true, stale: true, as_of: '2025-01-01', source: 'tesis', thesis_version: 1, rule: 'tesis_antigua', reason: null }} />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent(/999/);
        expect(card).toHaveTextContent(/120,00/);
    });

    it('«precio incompleto» sin ningún precio en la tarjeta no se suprime por el valor canónico', () => {
        render(<ThesisDecisionCard thesis={{ ...thesis, rating: 'incomplete_price', decision_valuation: null }} model={{ publishable: true }} currency="USD" locale="es"
            canonicalFairValue={{ value: 120, currency: 'USD', share_basis: 'ordinary_share', label: 'motor', publishable: true, stale: false, as_of: '2026-12-01', source: 'motor', thesis_version: null, rule: 'motor_publicable', reason: null }} />);
        expect(screen.getByTestId('thesis-decision-card')).toHaveTextContent(/precio incompleto/i);
    });

    it('un rating desconocido no se pinta como código crudo en inglés', () => {
        render(<ThesisDecisionCard thesis={{ ...thesis, rating: 'strong_accumulate' }} model={{ publishable: true }} currency="USD" locale="es" />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent(/strong accumulate/i);
        expect(card).not.toHaveTextContent(/Valoración de la tesis/i);
    });

    it('un catalizador pasado no se mezcla entre los próximos', () => {
        render(<ThesisDecisionCard thesis={{ ...thesis, catalysts: [
            { label: 'Resultados antiguos', date: '2026-05-14' },
            { label: 'Resultados próximos', date: '2099-01-28' },
        ] }} model={{ publishable: true }} currency="USD" locale="es" />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent('Resultados antiguos');
        expect(card).toHaveTextContent('Resultados próximos');
    });

    it('esqueleto de carga: anuncia carga sin declarar N/D transitorio', () => {
        render(<ThesisDecisionCardSkeleton locale="es" />);
        const skeleton = screen.getByTestId('thesis-decision-card-skeleton');
        expect(skeleton).toHaveAttribute('aria-busy', 'true');
        expect(skeleton).not.toHaveTextContent('N/D');
        expect(screen.queryByTestId('thesis-decision-card')).toBeNull();
    });

    it('variante responsive: una sola tarjeta en el DOM, listas solo desde xl', () => {
        render(<ThesisDecisionCard responsive ticker="AAPL" thesis={thesis} model={{ publishable: true }} currency="USD" locale="es" />);
        // Sin gemela: un solo nodo con las cifras (antes xl:hidden +
        // hidden xl:block duplicaban cifras y enlaces en el DOM).
        expect(screen.getAllByTestId('thesis-decision-card')).toHaveLength(1);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).toHaveTextContent(/120,00/);
        const lists = card.querySelectorAll('ul');
        expect(lists).toHaveLength(2);
        expect(lists[0].parentElement?.parentElement?.className).toContain('hidden');
        expect(lists[0].parentElement?.parentElement?.className).toContain('xl:grid');
        // El aviso no va visible: solo tras la (i) del título.
        expect(card).not.toHaveTextContent('Investigación, no asesoramiento financiero');
        expect(screen.getByRole('button', { name: /Más información/ })).toBeInTheDocument();
    });
});

describe('misma corrida: margen e invalidación (re-test 18-dic-2026)', () => {
    const canonical = (over: Record<string, unknown> = {}) => ({
        value: 150, currency: 'USD', share_basis: 'ordinary_share' as const,
        label: 'motor', publishable: true, stale: false, as_of: '2026-12-10',
        source: 'motor' as const, thesis_version: null, rule: 'motor_publicable',
        reason: null, base_value: 140, expected_value: 150, ...over,
    });

    it('con margen canónico del motor no pinta la invalidación de otra corrida (la tesis)', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es"
            livePrice={{ price: 100, currency: 'USD', label: 'Precio actual' }}
            canonicalFairValue={canonical()} />);
        const card = screen.getByTestId('thesis-decision-card');
        // Margen de la corrida canónica: (150 - 100) / 150 = 33,3 %.
        expect(card).toHaveTextContent(/33,3/);
        expect(card).not.toHaveTextContent('Margen bruto < 40 %');
        // La nota fechada de la tesis calcula su margen, nunca «N/D».
        const note = screen.getByTestId('thesis-decision-snapshot-note');
        expect(note).toHaveTextContent(/16,7/);
        expect(note).not.toHaveTextContent('N/D');
    });

    it('con canónica de la misma versión de tesis sí pinta su invalidación', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es"
            livePrice={{ price: 100, currency: 'USD', label: 'Precio actual' }}
            canonicalFairValue={canonical({ source: 'tesis', thesis_version: 3, label: 'Tesis publicada v3' })} />);
        expect(screen.getByTestId('thesis-decision-card')).toHaveTextContent('Margen bruto < 40 %');
    });

    it('con canónica de otra versión de tesis no mezcla su invalidación', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es"
            livePrice={{ price: 100, currency: 'USD', label: 'Precio actual' }}
            canonicalFairValue={canonical({ source: 'tesis', thesis_version: 5, label: 'Tesis publicada v5' })} />);
        expect(screen.getByTestId('thesis-decision-card')).not.toHaveTextContent('Margen bruto < 40 %');
    });

    it('sin margen vivo comparable y con canónica, la celda N/D no se rotula con la fecha de la tesis', () => {
        render(<ThesisDecisionCard thesis={thesis} model={{ publishable: true }} currency="USD" locale="es"
            canonicalFairValue={canonical({ publishable: false })} />);
        const card = screen.getByTestId('thesis-decision-card');
        expect(card).not.toHaveTextContent(/Margen al/);
        expect(card).toHaveTextContent('N/D');
    });
});
