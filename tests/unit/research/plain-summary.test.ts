import { describe, expect, it } from 'vitest';
import { plainSummary, plainSummaryWorthShowing } from '@/lib/research/plain-summary';
import es from '@/lib/i18n/messages/es/research.json';
import en from '@/lib/i18n/messages/en/research.json';

const section = (titulo: string, parrafo: string) => ({ titulo, parrafos: [parrafo] });

describe('resumen llano de la ficha (qué hace / cómo gana / riesgos)', () => {
    it('responde las tres preguntas desde las secciones de la tesis', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Qué hace la empresa', 'Fabrica satélites de comunicaciones directos al móvil y los opera en órbita baja para dar cobertura donde no llega la red terrestre.'),
                section('Modelo de negocio', 'Cobra a las operadoras móviles por el tráfico que pasa por su constelación, con acuerdos de reparto de ingresos por país.'),
                section('Riesgos', 'Necesita lanzar muchos satélites más y financiarlos; si el despliegue se retrasa, los ingresos llegan tarde y la caja se tensa.'),
            ],
        });
        expect(summary.what).toMatch(/satélites/);
        expect(summary.how).toMatch(/operadoras/);
        expect(summary.risks).toMatch(/financiarlos/);
        expect(plainSummaryWorthShowing(summary)).toBe(true);
    });

    it('«modelo de negocio» es cómo gana, no qué hace', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Modelo de negocio', 'Vende suscripciones mensuales de software a empresas y cobra por usuario activo cada mes, con contratos anuales renovables.'),
            ],
            executive_summary: 'Compañía de software en la nube para equipos de ventas, con clientes en Europa y América y producto consolidado.',
        });
        expect(summary.how).toMatch(/suscripciones/);
        expect(summary.what).toMatch(/software en la nube/);
    });

    it('sin texto de tesis no inventa respuestas ni merece panel', () => {
        const summary = plainSummary(null);
        expect(summary).toEqual({ what: null, how: null, risks: null });
        expect(plainSummaryWorthShowing(summary)).toBe(false);
        const onlySummary = plainSummary({ executive_summary: 'Resumen ejecutivo único que ya pinta la tarjeta de última tesis justo debajo de este panel.' });
        expect(plainSummaryWorthShowing(onlySummary)).toBe(false);
    });

    it('riesgos puede salir de los criterios de invalidación', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Qué hace', 'Opera una red de tiendas de alimentación de proximidad en ciudades medianas, con marca propia y logística centralizada.'),
            ],
            invalidation_criteria: ['Si el margen bruto cae dos trimestres seguidos por la guerra de precios, la tesis deja de sostenerse.'],
        });
        expect(summary.risks).toMatch(/margen bruto/);
        expect(plainSummaryWorthShowing(summary)).toBe(true);
    });

    it('las claves del panel y del índice existen en es y en', () => {
        for (const messages of [es, en]) {
            expect(messages.fichaSecResumen).toBeTruthy();
            expect(messages.plainSummary.title).toBeTruthy();
            expect(messages.plainSummary.what).toBeTruthy();
            expect(messages.plainSummary.how).toBeTruthy();
            expect(messages.plainSummary.risks).toBeTruthy();
            expect(messages.fichaSecIntro.resumen).toBeTruthy();
        }
    });
});
