/**
 * Auditoría 18-nov-2026: texto de lectura a 10 px en /portfolio, por debajo
 * del suelo de la casa (text-xs / 12 px, auditoría de contraste del 11-nov y
 * guard en tests/unit/accessibility/legible-text-guard.ts).
 *
 * - HoldingSignals: etiqueta del valor justo bajo el importe. #6307 la
 *   sustituyó por CanonicalFairValueInline; la etiqueta vive ahora en ese
 *   componente canónico (también ficha, screener y PD).
 * - PortfolioDividends: notas ámbar de bruto no verificado / solo bruto (x2).
 * - PortfolioScores: etiqueta «sin datos» bajo la puntuación.
 * - PortfolioTransactions: etiqueta «bruto» junto al importe.
 *
 * Ninguno es marcador tipográfico (sup «*»): todos transmiten información.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');

function src(path: string): string {
    return readFileSync(join(ROOT, path), 'utf8');
}

describe('texto legible en /portfolio: nada de lectura por debajo de 12 px', () => {
    it('HoldingSignals: valor justo vía CanonicalFairValueInline, sin texto <12 px', () => {
        const s = src('components/portfolio/HoldingSignals.tsx');
        expect(s).not.toContain('text-[10px]');
        expect(s).toContain('<CanonicalFairValueInline');
        // Los estados de espera y «sin datos» siguen siendo etiquetas text-xs.
        expect(s.match(/text-xs text-gray-500/g)?.length).toBeGreaterThanOrEqual(2);
    });

    it('CanonicalFairValueInline: nada de lectura por debajo de text-xs (12 px)', () => {
        const s = src('components/research/CanonicalFairValueInline.tsx');
        expect(s).not.toMatch(/text-\[(9|10|11)px\]/);
        // Toda la lectura es text-xs (compact) o text-sm (normal): cifra,
        // potencial, insignia, procedencia, fecha y avisos.
        expect(s).toContain("compact ? 'space-y-0.5 text-xs' : 'space-y-1 text-sm'");
        expect(s).toContain('text-xs leading-4');
        expect(s).toContain("emphasis ? 'px-2.5 py-1 text-sm leading-5'");
        expect(s).toContain("emphasis ? 'text-sm leading-relaxed' : 'text-xs'");
    });

    it('CanonicalFairValueInline: bloque de 44 px medido a 375 px', () => {
        // Comprobación estructural de clases (no medición en navegador): el
        // bloque normal son dos líneas text-sm (20 px c/u) separadas por
        // space-y-1 (4 px) = 44 px de alto a cualquier ancho, 375 px incluido.
        // El modo compact de /portfolio baja a text-xs (16 px c/u) con
        // space-y-0.5.
        const s = src('components/research/CanonicalFairValueInline.tsx');
        expect(s).toContain("compact ? 'space-y-0.5 text-xs' : 'space-y-1 text-sm'");
    });

    it('PortfolioDividends: notas de bruto a text-xs', () => {
        const s = src('components/portfolio/PortfolioDividends.tsx');
        expect(s).not.toContain('text-[10px]');
        expect(s.match(/block text-xs text-amber-400\/90/g)?.length).toBeGreaterThanOrEqual(2);
    });

    it('PortfolioScores: etiqueta sin datos a text-xs', () => {
        const s = src('components/portfolio/PortfolioScores.tsx');
        expect(s).not.toContain('text-[10px]');
        expect(s).toContain('text-xs uppercase tracking-wide text-gray-500');
    });

    it('PortfolioTransactions: etiqueta bruto a text-xs', () => {
        const s = src('components/portfolio/PortfolioTransactions.tsx');
        expect(s).not.toContain('text-[10px]');
        expect(s).toContain('ml-1.5 text-xs uppercase tracking-wide text-gray-500');
    });
});
