import { describe, expect, it } from 'vitest';
import { plainSummary, plainSummaryPrice, plainSummaryWorthShowing } from '@/lib/research/plain-summary';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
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
        expect(summary).toEqual({ what: null, how: null, risks: null, whatSource: null });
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

    it('el extracto no trunca un token ni deja la frase colgando de una preposición', () => {
        const longToken = plainSummary({
            executive_summary: `${'x'.repeat(400)} con clientes en Europa y América y producto consolidado en su mercado principal.`,
        });
        // Sin frontera de palabra dentro del tope no se pinta medio token.
        expect(longToken.what).toBeNull();
        const summary = plainSummary({
            narrative_sections: [
                section('Qué hace', `Fabrica componentes industriales para clientes de varios países. ${'palabra '.repeat(30)}sigue el texto de la tesis con más detalle para el lector que lo lee entero.`),
            ],
        });
        expect(summary.what).toMatch(/Fabrica componentes/);
        expect(summary.what).not.toMatch(/\bpor…$/);
    });

    it('sección combinada «empresa y cómo gana»: dos párrafos, dos respuestas', () => {
        const summary = plainSummary({
            narrative_sections: [{
                titulo: 'La empresa y cómo gana dinero',
                parrafos: [
                    'Fabrica satélites de comunicaciones directos al móvil y los opera en órbita baja para dar cobertura donde no llega la red terrestre.',
                    'Cobra a las operadoras móviles por el tráfico que pasa por su constelación, con acuerdos de reparto de ingresos por país.',
                ],
            }, section('Riesgos', 'Necesita lanzar muchos satélites más y financiarlos; si el despliegue se retrasa, los ingresos llegan tarde.')],
            executive_summary: 'Hipótesis sin confirmar: el valor justo sería muy superior al precio si la constelación se completa a tiempo.',
        });
        expect(summary.what).toMatch(/satélites/);
        expect(summary.what).not.toMatch(/Hipótesis/);
        expect(summary.how).toMatch(/operadoras/);
        expect(summary.whatSource).toBe('thesis');
        expect(plainSummaryWorthShowing(summary)).toBe(true);
    });

    it('en una sección combinada no convierte la actividad en ingresos ni un veredicto en actividad', () => {
        const summary = plainSummary({
            narrative_sections: [{
                titulo: 'La empresa y cómo gana dinero',
                parrafos: [
                    'Fabrica satélites de comunicaciones directos al móvil y los opera en órbita baja para dar cobertura donde no llega la red terrestre.',
                    'Hipótesis: el precio objetivo duplica la cotización actual y la empresa opera con margen de seguridad.',
                ],
            }],
        });
        expect(summary.what).toMatch(/Fabrica satélites/);
        expect(summary.how).toBeNull();
        expect(summary.risks).toBeNull();
        expect(plainSummaryWorthShowing(summary)).toBe(false);
    });

    it('el resumen ejecutivo de veredicto no responde a «qué hace»; manda la identidad', () => {
        const summary = plainSummary({
            executive_summary: 'Hipótesis sin confirmar: está infravalorada y el precio objetivo duplica la cotización actual con margen de seguridad.',
            narrative_sections: [
                section('Modelo de negocio', 'Cobra a las operadoras por el tráfico de su constelación, con reparto de ingresos por país y contratos largos.'),
                section('Riesgos', 'Quema caja hasta desplegar la constelación y depende de financiación externa para completar los lanzamientos.'),
            ],
        }, 'AST SpaceMobile opera en Comunicaciones · Servicios de telecomunicaciones.');
        expect(summary.what).toMatch(/AST SpaceMobile opera en/);
        expect(summary.whatSource).toBe('identity');
        expect(plainSummaryWorthShowing(summary)).toBe(true);
    });

    it('sin «qué hace» no hay panel aunque haya cómo gana y riesgos', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Modelo de negocio', 'Cobra suscripciones mensuales a empresas por usuario activo, con contratos anuales renovables y pago por adelantado.'),
                section('Riesgos', 'La competencia puede bajar precios y comprimir el margen si el producto deja de diferenciarse del resto.'),
            ],
        });
        expect(summary.what).toBeNull();
        expect(plainSummaryWorthShowing(summary)).toBe(false);
    });

    it('una sección Hipótesis nunca responde a «qué hace»', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Hipótesis', 'La empresa vende conectividad satelital directa al móvil en zonas sin cobertura terrestre alguna.'),
                section('Riesgos', 'Quema caja hasta desplegar la constelación y depende de financiación externa para completar los lanzamientos.'),
            ],
        });
        expect(summary.what).toBeNull();
    });

    it('las claves del panel y del índice existen en es y en', () => {
        for (const messages of [es, en]) {
            expect(messages.fichaSecResumen).toBeTruthy();
            expect(messages.plainSummary.title).toBeTruthy();
            expect(messages.plainSummary.what).toBeTruthy();
            expect(messages.plainSummary.how).toBeTruthy();
            expect(messages.plainSummary.risks).toBeTruthy();
            expect(messages.fichaSintesis.identityWhat).toBeTruthy();
            expect(messages.fichaSintesis.techContradiction).toBeTruthy();
            expect(messages.fichaSintesis.ownershipContradiction).toBeTruthy();
            expect(messages.fichaSecIntro.resumen).toBeTruthy();
        }
    });
});

describe('precio de «En llano»: misma cotización canónica de la cabecera, fechada y sin truncar', () => {
    // Miércoles 2026-10-28 14:30 UTC = 15:30 en Madrid, sesión regular.
    const TS = Date.UTC(2026, 9, 28, 14, 30) / 1000;
    const NOW = Date.UTC(2026, 9, 28, 15, 0);
    const quote = (over: Record<string, unknown> = {}) => ({
        price: 1234.56, currency: 'USD', status: 'en_vivo', source: 'Finnhub',
        timestamp: TS, session: 'regular', price_session: 'regular', ...over,
    }) as unknown as ExtendedQuote;

    it('pinta el precio completo (sin compactar) con sesión, día y hora', () => {
        const price = plainSummaryPrice(quote(), 'es', NOW);
        expect(price?.priceText).toContain('1.234,56');
        expect(price?.observation).toContain('Mercado abierto');
        expect(price?.observation).toMatch(/28 oct/);
        expect(price?.observation).toContain('15:30');
    });

    it('una cotización de otra sesión no es el precio de hoy: no se pinta desfasada', () => {
        const old = quote({ timestamp: Date.UTC(2026, 9, 20, 14, 30) / 1000, trading_date: '2026-10-20' });
        expect(plainSummaryPrice(old, 'es', NOW)).toBeNull();
    });

    it('sin fecha de cotización no hay línea: nunca un precio sin fechar', () => {
        expect(plainSummaryPrice(quote({ timestamp: null }), 'es', NOW)).toBeNull();
        expect(plainSummaryPrice(quote({ source: null }), 'es', NOW)).toBeNull();
        expect(plainSummaryPrice(quote({ price_session: null }), 'es', NOW)).toBeNull();
    });

    it('sin cotización utilizable no inventa precio', () => {
        expect(plainSummaryPrice(null, 'es', NOW)).toBeNull();
        expect(plainSummaryPrice(quote({ status: 'unavailable' }), 'es', NOW)).toBeNull();
        expect(plainSummaryPrice(quote({ price: null }), 'es', NOW)).toBeNull();
        expect(plainSummaryPrice(quote({ currency: null }), 'es', NOW)).toBeNull();
    });
});

describe('«qué hace» nunca es la hipótesis, en cualquier empresa', () => {
    const casos = [
        {
            identidad: 'AST SpaceMobile opera en Comunicaciones · Telecomunicaciones.',
            hipotesis: 'La compañía cotiza con un descuento frente a comparables porque el mercado duda de su capacidad para desplegar la constelación sin diluir al accionista.',
        },
        {
            identidad: 'Banco Ejemplo opera en Finanzas · Banca.',
            hipotesis: 'Creemos que el mercado infravalora su franquicia de depósitos y que el potencial de revalorización es amplio si el crédito se normaliza.',
        },
        {
            identidad: 'Farma Ejemplo opera en Salud · Biotecnología.',
            hipotesis: 'Si logra la aprobación regulatoria, la empresa podría valer varias veces su capitalización actual según nuestro escenario base.',
        },
        {
            identidad: 'Retail Ejemplo opera en Consumo · Comercio minorista.',
            hipotesis: 'La tesis es que cotiza a múltiplos deprimidos frente a su historia y que el descuento se cerrará cuando vuelva el crecimiento.',
        },
    ];
    it.each(casos)('hipótesis en sección «La empresa» no responde; manda la identidad ($identidad)', ({ identidad, hipotesis }) => {
        const summary = plainSummary({
            narrative_sections: [
                section('La empresa y su momento', hipotesis),
                section('Modelo de negocio', 'Cobra a sus clientes por el servicio prestado, con contratos recurrentes y tarifas revisables cada año.'),
                section('Riesgos', 'Depende de financiación externa y de que la demanda se mantenga; si cae, la caja se tensa con rapidez.'),
            ],
        }, identidad);
        expect(summary.what).toBe(identidad);
        expect(summary.whatSource).toBe('identity');
    });

    it('negocio real en la misma sección sí responde (banco, farma, retail)', () => {
        for (const negocio of [
            'Presta dinero a familias y empresas y capta depósitos de clientes particulares en su red de oficinas.',
            'Desarrolla fármacos oncológicos y los vende a hospitales de Europa y Estados Unidos tras su aprobación.',
            'Opera una red de tiendas de alimentación y distribuye marca propia con logística centralizada.',
        ]) {
            const summary = plainSummary({
                narrative_sections: [
                    section('La empresa', negocio),
                    section('Riesgos', 'Depende de la demanda y de los costes; si ambos empeoran a la vez, el margen se comprime.'),
                ],
            }, 'Identidad de respaldo que no debe usarse aquí.');
            expect(summary.what).toBe(negocio);
            expect(summary.whatSource).toBe('thesis');
        }
    });
});

describe('«qué hace» describe el negocio real en cada tipo de empresa', () => {
    const riesgos = section('Riesgos', 'Depende de la demanda y de los costes; si ambos empeoran a la vez, el margen se comprime con rapidez.');
    const identidad = 'Empresa Ejemplo opera en Sector · Industria.';

    it('pre-revenue: rescata la frase de actividad y corta la hipótesis del mismo párrafo', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('La empresa', 'Constelación de satélites en despliegue para dar conectividad directa al móvil a clientes de operadoras, aún sin ingresos comerciales. Hipótesis sin confirmar: si completa el despliegue, el valor justo sería muy superior al precio actual.'),
                riesgos,
            ],
        }, identidad);
        expect(summary.what).toMatch(/Constelación de satélites/);
        expect(summary.what).toMatch(/sin ingresos comerciales/);
        expect(summary.what).not.toMatch(/Hipótesis|valor justo/);
        expect(summary.whatSource).toBe('thesis');
    });

    it('banco: descripción nominal con clientes y actividad responde', () => {
        const negocio = 'Banco comercial español que capta depósitos de particulares y concede préstamos a familias y pequeñas empresas.';
        const summary = plainSummary({ narrative_sections: [section('La empresa', negocio), riesgos] }, identidad);
        expect(summary.what).toBe(negocio);
    });

    it('banco: «barata frente a comparables» es veredicto aunque nombre la franquicia', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('La empresa', 'Está barata frente a comparables: su franquicia de depósitos vale más de lo que paga el mercado por ella hoy.'),
                section('Modelo de negocio', 'Cobra intereses a familias y empresas por los préstamos concedidos y comisiones por las cuentas de sus clientes.'),
                riesgos,
            ],
        }, identidad);
        expect(summary.what).toBe(identidad);
        expect(summary.whatSource).toBe('identity');
        expect(summary.how).toMatch(/intereses/);
    });

    it('farma: biotecnológica en fase clínica sin verbo de la lista antigua responde', () => {
        const negocio = 'Biotecnológica en fase clínica con un fármaco oncológico en fase III dirigido a hospitales de Europa y Estados Unidos.';
        const summary = plainSummary({ narrative_sections: [section('La empresa', negocio), riesgos] }, identidad);
        expect(summary.what).toBe(negocio);
    });

    it('retail: cadena de supermercados sin verbo de la lista antigua responde', () => {
        const negocio = 'Cadena de supermercados de proximidad con tiendas en España y marca propia de alimentación para hogares.';
        const summary = plainSummary({ narrative_sections: [section('La empresa', negocio), riesgos] }, identidad);
        expect(summary.what).toBe(negocio);
    });

    it('europea en inglés: banco minorista descrito en inglés responde', () => {
        const negocio = 'Spanish retail bank that takes deposits from households and lends to small businesses across Spain.';
        const summary = plainSummary({ narrative_sections: [section('Company overview', negocio), riesgos] }, identidad);
        expect(summary.what).toBe(negocio);
    });

    it('placeholder en la sección de negocio no responde; manda la identidad etiquetada', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Qué hace', 'Pendiente: describir la actividad, los clientes y cómo gana dinero la empresa cuando haya fuentes.'),
                section('Modelo de negocio', 'Cobra a sus clientes por el servicio prestado, con contratos recurrentes y tarifas revisables cada año.'),
                riesgos,
            ],
        }, identidad);
        expect(summary.what).toBe(identidad);
        expect(summary.whatSource).toBe('identity');
    });

    it('una identidad que es hipótesis no se pinta como negocio', () => {
        const summary = plainSummary(null, 'Hipótesis sin confirmar: está infravalorada y el precio objetivo duplica la cotización actual.');
        expect(summary.what).toBeNull();
        expect(summary.whatSource).toBeNull();
    });

    it('cómo gana tampoco arrastra la hipótesis del mismo párrafo', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Qué hace', 'Opera una red de tiendas de alimentación de proximidad en ciudades medianas, con marca propia y logística centralizada.'),
                section('Modelo de negocio', 'Cobra a los hogares por la compra en tienda y por la entrega a domicilio con cuota mensual. Nuestra tesis es que cotiza barata frente a comparables.'),
                riesgos,
            ],
        }, identidad);
        expect(summary.how).toMatch(/Cobra a los hogares/);
        expect(summary.how).not.toMatch(/tesis|barata/);
    });
    it('cómo gana por título sin cue textual sigue valiendo, sin veredicto', () => {
        const summary = plainSummary({
            narrative_sections: [
                section('Qué hace', 'Opera una red de tiendas de alimentación de proximidad en ciudades medianas, con marca propia y logística centralizada.'),
                section('Ingresos', 'El 60 % viene de España y el 40 % de Portugal, con contratos anuales renovables con distribuidores locales. Nuestra tesis es que cotiza barata frente a comparables.'),
                riesgos,
            ],
        }, identidad);
        expect(summary.how).toMatch(/60 % viene de España/);
        expect(summary.how).not.toMatch(/tesis|barata/);
    });

});
