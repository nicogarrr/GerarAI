import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { DataSourcesHealthView } from '@/components/settings/DataSourcesHealthPanel';
import { createTranslator } from '@/lib/i18n/translate';
import { parseDataSourcesHealth } from '@/lib/system/data-sources-health';

const payload = {
    overall_status: 'degraded',
    checked_at: '2026-12-14T11:00:00Z',
    sources: [
        { name: 'SEC EDGAR', status: 'healthy', last_checked_at: '2026-12-14T10:00:00Z', consecutive_failures: 0 },
        { name: 'Yahoo Finance', status: 'failing', last_checked_at: '2026-12-14T10:30:00Z', consecutive_failures: 4 },
        { name: 'Bank Rate del Reino Unido (Bank of England IUDBEDR)', status: 'unknown', last_checked_at: null, consecutive_failures: 0 },
        { name: 'Rendimiento del Bund a 10 años (Bundesbank BBSIS)', status: 'unknown', last_checked_at: null, consecutive_failures: 0 },
        { name: 'Rota', status: 'inventado' },
        null,
    ],
    provider_brakes: [{ provider: 'gdelt', key: 'gdelt:circuit:open', ttl_seconds: 900 }],
};

describe('parseDataSourcesHealth (P11)', () => {
    it('resume por estado, nombra problemas y frenos, y no finge salud', () => {
        const health = parseDataSourcesHealth(payload)!;
        expect(health.overall).toBe('degraded');
        expect(health.counts).toEqual({ healthy: 1, degraded: 0, failing: 1, unknown: 2 });
        expect(health.problems.map((s) => s.name)).toEqual(['Yahoo Finance']);
        expect(health.unchecked).toHaveLength(2);
        expect(health.brakes).toEqual([{ provider: 'gdelt', minutesLeft: 15 }]);
    });

    it('sin comprobar no es «Todo en orden» aunque el agregado diga healthy', () => {
        // El overall_status del motor solo mira los carriles de precios:
        // con 53 sin comprobar el titular decía «Todo en orden».
        const unchecked = Array.from({ length: 53 }, (_, i) => ({
            name: `Fuente ${i}`, status: 'unknown', last_checked_at: null, consecutive_failures: 0,
        }));
        const health = parseDataSourcesHealth({
            overall_status: 'healthy',
            sources: [
                { name: 'SEC EDGAR', status: 'healthy', last_checked_at: null, consecutive_failures: 0 },
                ...unchecked,
            ],
        })!;
        expect(health.overall).toBe('unknown');
        expect(health.counts).toEqual({ healthy: 1, degraded: 0, failing: 0, unknown: 53 });
        render(<DataSourcesHealthView health={health} t={createTranslator('es')} formatDate={() => ''} />);
        expect(screen.getByText(/Quedan 53 fuentes sin comprobar/)).toBeVisible();
        expect(screen.queryByText(/Todo en orden/)).toBeNull();
    });

    it('«Todo en orden» solo cuando todas constan sanas', () => {
        const health = parseDataSourcesHealth({
            overall_status: 'unknown',
            sources: [
                { name: 'SEC EDGAR', status: 'healthy', last_checked_at: null, consecutive_failures: 0 },
            ],
        })!;
        expect(health.overall).toBe('healthy');
    });

    it('duplicadas se funden con el peor estado y un freno agotado no se anuncia', () => {
        const health = parseDataSourcesHealth({
            sources: [
                { name: 'Yahoo', status: 'healthy', last_checked_at: null, consecutive_failures: 0 },
                { name: 'Yahoo', status: 'failing', last_checked_at: null, consecutive_failures: -2 },
                { name: ' ', status: 'healthy', last_checked_at: null, consecutive_failures: 0 },
            ],
            provider_brakes: [
                { provider: 'gdelt', ttl_seconds: 0 },
                { provider: 'finnhub', ttl_seconds: -30 },
                { provider: 'fmp', ttl_seconds: 120 },
                { provider: 'fmp', ttl_seconds: 600 },
            ],
        })!;
        expect(health.counts).toEqual({ healthy: 0, degraded: 0, failing: 1, unknown: 0 });
        expect(health.problems).toHaveLength(1);
        expect(health.brakes).toEqual([{ provider: 'fmp', minutesLeft: 10 }]);
    });

    it.each([[null], [{}], [{ sources: [] }], [{ sources: 'no' }], ['x']])(
        'payload %j -> null', (p) => expect(parseDataSourcesHealth(p)).toBeNull());
});

describe('DataSourcesHealthView (P11)', () => {
    it('pinta resumen, la fuente que falla, el freno y las sin comprobar plegadas', () => {
        const health = parseDataSourcesHealth(payload)!;
        render(<DataSourcesHealthView health={health} t={createTranslator('es')} formatDate={() => '14 dic, 11:30'} />);
        expect(screen.getByText(/Hay fuentes con problemas/)).toBeVisible();
        expect(screen.getByText(/1 sanas · 1 con problemas · 2 sin comprobar/)).toBeVisible();
        expect(screen.getByText(/Yahoo Finance: fallando \(4 fallos seguidos\)/)).toBeVisible();
        expect(screen.getByText(/gdelt: en pausa por límite del proveedor, unos 15 min/)).toBeVisible();
        expect(screen.getByText(/Sin comprobar todavía \(2\)/)).toBeVisible();
        expect(screen.getByText(/Bank of England IUDBEDR/)).toBeInTheDocument();
        // Las sanas se cuentan, no se listan.
        expect(screen.queryByText(/SEC EDGAR/)).toBeNull();
    });
});
