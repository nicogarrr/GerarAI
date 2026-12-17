// @vitest-environment node
import { describe, expect, it } from 'vitest';

import {
    MSFT_DEMO_10Q_FILED,
    MSFT_DEMO_10Q_URL,
    MSFT_DEMO_COMPANY,
    MSFT_DEMO_DERIVED,
    MSFT_DEMO_DILUTED_SHARES,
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
        expect(MSFT_DEMO_FIGURES.length).toBeGreaterThanOrEqual(7);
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
        expect(MSFT_DEMO_DERIVED.currency).toBe(MSFT_DEMO_COMPANY.currency);
        expect(MSFT_DEMO_COMPANY.cik).toBe('789019');
        expect(MSFT_DEMO_COMPANY.ticker).toBe('MSFT');
    });

    it('FCF y márgenes se calculan desde las cifras oficiales del mismo 10-K', () => {
        const byKey = (labelKey: string) => MSFT_DEMO_FIGURES.find((f) => f.labelKey === labelKey)!.value;
        // FCF = efectivo operativo − capex: 182.935 − 115.948 = 66.987 M$.
        expect(MSFT_DEMO_DERIVED.freeCashFlow).toBe(byKey('operatingCashFlow') - byKey('capex'));
        expect(MSFT_DEMO_DERIVED.freeCashFlow).toBe(66_987_000_000);
        expect(MSFT_DEMO_DERIVED.margins.gross).toBeCloseTo(byKey('grossProfit') / byKey('revenue'), 12);
        expect(MSFT_DEMO_DERIVED.margins.operating).toBeCloseTo(0.4678, 3);
        expect(MSFT_DEMO_DERIVED.margins.net).toBeCloseTo(0.4031, 3);
        expect(MSFT_DEMO_DERIVED.margins.freeCashFlow).toBeCloseTo(0.2019, 3);
        expect(MSFT_DEMO_DERIVED.periodEnd).toBe(MSFT_DEMO_FIGURES[0].periodEnd);
        expect(MSFT_DEMO_DERIVED.sourceUrl).toMatch(/^https:\/\/(www\.)?sec\.gov\//);
    });

    it('las acciones diluidas van en millones y no se confunden con las en circulación', () => {
        expect(MSFT_DEMO_DILUTED_SHARES.concept).toBe('WeightedAverageNumberOfDilutedSharesOutstanding');
        expect(MSFT_DEMO_DILUTED_SHARES.valueMillions).toBe(7_453);
        expect(MSFT_DEMO_DILUTED_SHARES.unit).toBe('millionsOfShares');
        expect(MSFT_DEMO_DILUTED_SHARES.form).toBe('10-K');
        expect(MSFT_DEMO_DILUTED_SHARES.periodStart < MSFT_DEMO_DILUTED_SHARES.periodEnd).toBe(true);
        // En circulación: unidad acciones (no millones) y concepto distinto.
        expect(MSFT_DEMO_SHARES.unit).toBe('shares');
        expect(MSFT_DEMO_SHARES.concept).not.toBe(MSFT_DEMO_DILUTED_SHARES.concept);
        expect(MSFT_DEMO_DERIVED.freeCashFlowPerDilutedShare).toBeCloseTo(8.99, 2);
    });
});
