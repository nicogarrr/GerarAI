// @vitest-environment node
import { describe, expect, it } from 'vitest';

import {
    MSFT_DEMO_10Q_FILED,
    MSFT_DEMO_10Q_URL,
    MSFT_DEMO_COMPANY,
    MSFT_DEMO_FIGURES,
    MSFT_DEMO_FILING_INDEX_URL,
    MSFT_DEMO_SHARES,
} from '@/lib/demo/msft-example';

/**
 * Contrato del ejemplo público de research: la página promete «cada cifra
 * con fuente y fecha, y lo que falta declarado». Este test es el que impide
 * que una actualización futura deje una cifra sin filing, sin fecha o con
 * un enlace que no sea SEC https.
 */
describe('ejemplo público de research (MSFT, SEC EDGAR)', () => {
    it('cada cifra lleva concepto XBRL, valor positivo, fechas ISO y filing 10-K', () => {
        const iso = /^\d{4}-\d{2}-\d{2}$/;
        expect(MSFT_DEMO_FIGURES.length).toBeGreaterThanOrEqual(6);
        for (const figure of MSFT_DEMO_FIGURES) {
            expect(figure.concept, figure.labelKey).toMatch(/^[A-Za-z]+$/);
            expect(figure.value, figure.labelKey).toBeGreaterThan(0);
            expect(figure.filed, figure.labelKey).toMatch(iso);
            expect(figure.periodEnd, figure.labelKey).toMatch(iso);
            expect(figure.form, figure.labelKey).toBe('10-K');
            expect(figure.accession, figure.labelKey).toMatch(/^\d{10}-\d{2}-\d{6}$/);
            expect(figure.sourceUrl, figure.labelKey).toMatch(/^https:\/\/(www\.)?sec\.gov\//);
            if (figure.periodKind === 'duration') {
                expect(figure.periodStart, figure.labelKey).toMatch(iso);
                expect(figure.periodStart! < figure.periodEnd, figure.labelKey).toBe(true);
            } else {
                expect(figure.periodStart, figure.labelKey).toBeNull();
            }
        }
    });

    it('los flujos del ejercicio y los saldos no mezclan periodos', () => {
        const durations = MSFT_DEMO_FIGURES.filter((f) => f.periodKind === 'duration');
        const instants = MSFT_DEMO_FIGURES.filter((f) => f.periodKind === 'instant');
        expect(durations.length).toBeGreaterThan(0);
        expect(instants.length).toBeGreaterThan(0);
        // Un mismo ejercicio fiscal para todos los flujos: nada de mezclar años.
        expect(new Set(durations.map((f) => f.periodStart)).size).toBe(1);
        expect(new Set(durations.map((f) => f.periodEnd)).size).toBe(1);
    });

    it('las acciones en circulación citan su 10-Q con fecha de corte y presentación', () => {
        expect(MSFT_DEMO_SHARES.value).toBeGreaterThan(0);
        expect(MSFT_DEMO_SHARES.form).toBe('10-Q');
        expect(MSFT_DEMO_SHARES.asOf).toMatch(/^\d{4}-\d{2}-\d{2}$/);
        expect(MSFT_DEMO_SHARES.filed).toBe(MSFT_DEMO_10Q_FILED);
        expect(MSFT_DEMO_SHARES.sourceUrl).toBe(MSFT_DEMO_10Q_URL);
        expect(MSFT_DEMO_SHARES.sourceUrl).toMatch(/^https:\/\/(www\.)?sec\.gov\//);
    });

    it('los enlaces de la sección Fuentes son https de la SEC', () => {
        for (const url of [MSFT_DEMO_FILING_INDEX_URL, MSFT_DEMO_10Q_URL, ...MSFT_DEMO_FIGURES.map((f) => f.sourceUrl)]) {
            expect(url).toMatch(/^https:\/\/(www\.)?sec\.gov\//);
        }
    });

    it('la empresa del ejemplo declara divisa USD y CIK de la SEC', () => {
        expect(MSFT_DEMO_COMPANY.currency).toBe('USD');
        expect(MSFT_DEMO_COMPANY.cik).toBe('789019');
        expect(MSFT_DEMO_COMPANY.ticker).toBe('MSFT');
    });
});
