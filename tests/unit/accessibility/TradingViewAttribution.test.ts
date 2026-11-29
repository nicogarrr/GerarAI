import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const src = (path: string) => readFileSync(path, 'utf8');

// Auditoría móvil 375px en prod (29-nov-2026, cuenta Instinct Audit): el logo
// de atribución de lightweight-charts medía 35×19 px y su popup («User
// Guide», «Manual (PDF)») 14 px. El logo se desactiva y la atribución la da
// el enlace propio «TradingView» bajo el gráfico, a 44×44.
describe('atribución TradingView de la ficha', () => {
    it('el logo de la librería (35×19) está desactivado', () => {
        const s = src('components/research/CompanyTechnicalChart.tsx');
        expect(s).toContain('attributionLogo: false');
        expect(s).not.toContain('attributionLogo: true');
    });

    it('la atribución visible es el enlace propio a 44×44', () => {
        const s = src('components/research/CompanyTechnicalChart.tsx');
        expect(s).toContain('className="inline-flex min-h-11 min-w-11 items-center text-xs text-gray-500 underline">TradingView</a>');
    });
});
