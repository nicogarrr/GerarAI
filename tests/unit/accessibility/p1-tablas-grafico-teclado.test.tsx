import { readFileSync } from 'node:fs';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MarkdownTableRegion } from '@/components/research/MarkdownTableRegion';

const src = (p: string) => readFileSync(p, 'utf8');

// P1 accesibilidad/teclado/móvil: cierre de la clase A22. Quedaban tres
// tablas anchas (min-w 480-544 px) en un overflow-x-auto pelado y la de
// InsiderFeed (720 px) como único ui/Table sin regionLabel: con teclado el
// contenido de la derecha era inalcanzable (WCAG 2.1.1). Y en el gráfico
// técnico elegir día solo se podía con clic/toque sobre el lienzo.
const CASES: Array<[string, string]> = [
    ['components/options/PortfolioOptionsPanel.tsx', "aria-label={t('investors.portfolioOptions.tableCaption')}"],
    ['components/research/AnalystTargetsView.tsx', "aria-label={t('research.analystTargets.caption')}"],
];

describe('P1 tablas anchas: región con scroll alcanzable por teclado', () => {
    it.each(CASES)('%s anuncia su región (%s)', (file, label) => {
        const code = src(file);
        expect(code).toContain(label);
        expect(code).toContain('role="region"');
        expect(code).toContain('tabIndex={0}');
        expect(code).toContain('scroll-affordance-x');
    });

    it('InsiderFeed pasa regionLabel a ui/Table y no duplica el contenedor de scroll', () => {
        const code = src('components/insider/InsiderFeed.tsx');
        expect(code).toContain("regionLabel={t('insider.feed.operationsTitle')}");
        expect(code).not.toContain('<div className="mt-3 overflow-x-auto">');
    });

    it('la tabla markdown vive en una región enfocable con nombre', () => {
        render(
            <MarkdownTableRegion>
                <table><tbody><tr><td>1</td></tr></tbody></table>
            </MarkdownTableRegion>,
        );
        const region = screen.getByRole('region', { name: 'Tabla del documento' });
        expect(region).toHaveAttribute('tabindex', '0');
        expect(src('components/research/ThesisMarkdown.tsx')).toContain('<MarkdownTableRegion>');
    });
});

describe('P1 gráfico técnico: teclado y móvil', () => {
    const code = src('components/research/CompanyTechnicalChart.tsx');

    it('el lienzo es enfocable y las flechas eligen día', () => {
        expect(code).toContain('tabIndex={keyboardDay ? 0 : undefined}');
        expect(code).toContain("event.key === 'ArrowRight'");
        expect(code).toContain("event.key === 'ArrowLeft'");
        expect(code).toContain("event.key === 'Home'");
        expect(code).toContain("event.key === 'End'");
        expect(code).toContain('canvasKeyboardHint');
    });

    it('la etiqueta del lienzo resume la serie y el día elegido se anuncia', () => {
        expect(code).toContain('canvasAriaSummary');
        expect(code).toContain('role="status"');
    });

    it('el arrastre vertical en móvil no atrapa el scroll de la página', () => {
        expect(code).toContain('handleScroll: { vertTouchDrag: false }');
    });
});
