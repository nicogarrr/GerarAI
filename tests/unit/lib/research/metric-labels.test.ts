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
    });
});
