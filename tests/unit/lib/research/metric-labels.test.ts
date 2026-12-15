import { describe, expect, it } from 'vitest';
import { metricLabel } from '@/lib/research/metric-labels';

describe('metricLabel', () => {
    it('traduce las acciones en circulación (la tabla «Números» de POOL mostraba «shares outstanding»)', () => {
        expect(metricLabel('shares_outstanding')).toBe('Acciones en circulación');
        expect(metricLabel('shares outstanding')).toBe('Acciones en circulación');
        expect(metricLabel('SHARES_OUTSTANDING')).toBe('Acciones en circulación');
    });

    it('mantiene las etiquetas vecinas y el respaldo humanizado', () => {
        expect(metricLabel('shares_diluted')).toBe('Acciones diluidas (media)');
        expect(metricLabel('clave_nueva_backend')).toBe('clave nueva backend');
    });

    it('traduce las métricas que el selector del screener mostraba en inglés', () => {
        expect(metricLabel('acquisitions')).toBe('Adquisiciones');
        expect(metricLabel('backlog')).toBe('Cartera de pedidos');
        expect(metricLabel('finance income cost')).toBe('Ingresos y gastos financieros');
        expect(metricLabel('finance lease additions')).toBe('Nuevas deudas por arrendamiento financiero');
        expect(metricLabel('lease liabilities current')).toBe('Pasivos por arrendamiento corriente');
        expect(metricLabel('lease liabilities noncurrent')).toBe('Pasivos por arrendamiento no corriente');
        expect(metricLabel('net income minority')).toBe('Beneficio neto atribuible a minoritarios');
        expect(metricLabel('net income total')).toBe('Beneficio neto total');
        expect(metricLabel('shares repurchased')).toBe('Acciones recompradas');
        expect(metricLabel('short term investments')).toBe('Inversiones a corto plazo');
        expect(metricLabel('backlog conversion')).toBe('Conversión de cartera de pedidos');
        expect(metricLabel('revenue timing')).toBe('Momento de reconocimiento de ingresos');
        expect(metricLabel('operating leverage')).toBe('Apalancamiento operativo');
    });

    it('traduce las métricas del embudo que salían crudas en «Por qué este pick» y en Rebalanceo (a9-ux P5)', () => {
        expect(metricLabel('spread_cfroi_wacc')).toBe('Rentabilidad del capital menos su coste');
        expect(metricLabel('spread_cfroi_wacc', 'en')).toBe('Cash return on capital minus its cost');
        expect(metricLabel('revenue_cagr')).toBe('Crecimiento anualizado de ingresos');
        expect(metricLabel('revenue_cagr', 'en')).toBe('Annualized revenue growth');
        expect(metricLabel('quality_moat_score_v2')).toBe('Marco de calidad ampliado');
        expect(metricLabel('quality_moat_score_v2', 'en')).toBe('Extended quality framework');
    });

    it('acepta la variante snake_case de cada métrica nueva, en ambos idiomas', () => {
        expect(metricLabel('finance_income_cost')).toBe('Ingresos y gastos financieros');
        expect(metricLabel('finance_lease_additions')).toBe('Nuevas deudas por arrendamiento financiero');
        expect(metricLabel('lease_liabilities_current')).toBe('Pasivos por arrendamiento corriente');
        expect(metricLabel('lease_liabilities_noncurrent')).toBe('Pasivos por arrendamiento no corriente');
        expect(metricLabel('net_income_minority')).toBe('Beneficio neto atribuible a minoritarios');
        expect(metricLabel('net_income_total')).toBe('Beneficio neto total');
        expect(metricLabel('shares_repurchased')).toBe('Acciones recompradas');
        expect(metricLabel('short_term_investments')).toBe('Inversiones a corto plazo');
        expect(metricLabel('finance_income_cost', 'en')).toBe('Finance income and costs');
        expect(metricLabel('net_income_minority', 'en')).toBe('Net income attributable to minority interests');
        expect(metricLabel('short_term_investments', 'en')).toBe('Short-term investments');
    });

    it('etiqueta las métricas de segmento del SOTP sin exponer la clave interna', () => {
        expect(metricLabel('segment_3_operating_metric')).toBe('Métrica operativa del segmento 3');
        expect(metricLabel('segment_2_valuation_multiple')).toBe('Múltiplo de valoración del segmento 2');
        expect(metricLabel('segment_1_operating_metric', 'en')).toBe('Segment 1 operating metric');
        expect(metricLabel('segment_1_valuation_multiple', 'en')).toBe('Segment 1 valuation multiple');
    });
});
