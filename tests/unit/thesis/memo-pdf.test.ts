// @vitest-environment node
import path from 'node:path';
import { readFileSync } from 'node:fs';
import { inflateSync } from 'node:zlib';

import { describe, expect, it } from 'vitest';

import {
    buildMemoPdf,
    extractPdfMetadata,
    parseMemoChart,
    FOOTER_TEXT,
    HEADING_MIN_ROOM,
    headingNeedsNewPage,
    LEGACY_LAYOUT,
    READABLE_LAYOUT,
    evaluatePdfReadability,
    splitReadableParagraph,
} from '@/lib/thesis/memo-pdf';

/** Páginas reales: objetos `/Type /Page` (no `/Pages`) del PDF generado. */
/** Streams FlateDecode del PDF ya inflados (para inspeccionar CMaps y contenido). */
function inflatedStreams(pdf: Buffer): string {
    const raw = pdf.toString('latin1');
    const parts: string[] = [];
    const re = /stream\r?\n([\s\S]*?)endstream/g;
    for (const match of raw.matchAll(re)) {
        try {
            parts.push(inflateSync(Buffer.from(match[1], 'latin1')).toString('latin1'));
        } catch {
            // Stream no flate (imagen, metadatos): no aplica a esta inspección.
        }
    }
    return parts.join('\n');
}


const pageCount = (pdf: Buffer) => (pdf.toString('latin1').match(/\/Type \/Page(?!s)\b/g) ?? []).length;

describe('buildMemoPdf', () => {
    it('genera un PDF válido de una página para un memo corto', async () => {
        const pdf = await buildMemoPdf('# Tesis ASTS\n\nTexto **claro** y _breve_.');
        expect(pdf.subarray(0, 5).toString('latin1')).toBe('%PDF-');
        expect(pdf.toString('latin1')).toContain('%%EOF');
        expect(pageCount(pdf)).toBe(1);
    });

    it('escribe el título del documento en el Info dict', async () => {
        const pdf = await buildMemoPdf('# Tesis META\n\ncuerpo');
        const raw = pdf.toString('latin1');
        expect(raw).toContain('/Title');
    });

    it('un memo largo pagina: más texto, más páginas (no se recorta)', async () => {
        const para = 'Los datos de la compañía muestran crecimiento sostenido de ingresos y márgenes. '.repeat(8);
        const short = await buildMemoPdf(`# T\n\n${para}`);
        const long = await buildMemoPdf(`# T\n\n${Array.from({ length: 60 }, () => para).join('\n\n')}`);
        expect(pageCount(short)).toBe(1);
        expect(pageCount(long)).toBeGreaterThan(2);
    });

    it('cubre todos los bloques: títulos, listas, citas, reglas, inline y enlaces', async () => {
        const md = [
            '# Título', '## Sección', '### Sub', '- punto con **negrita** y _cursiva_',
            '- enlace [fuente](https://sec.gov/x) y `código`', '> aviso importante', '---', 'párrafo normal', '',
        ].join('\n');
        const pdf = await buildMemoPdf(md);
        expect(pdf.length).toBeGreaterThan(1500);
        expect(pageCount(pdf)).toBe(1);
    });

    it('renderiza tablas GFM con cabecera y sin ella, sin lanzar', async () => {
        const withHeader = '| Métrica | Valor |\n|---|---|\n| Ingresos | 10 |\n| Margen | 20 % |';
        const noHeader = '| a | b |\n| c | d |';
        const bigTable = ['| k | v |', '|---|---|', ...Array.from({ length: 120 }, (_, i) => `| fila ${i} | ${'x'.repeat(40)} |`)].join('\n');
        expect((await buildMemoPdf(withHeader)).length).toBeGreaterThan(1000);
        expect((await buildMemoPdf(noHeader)).length).toBeGreaterThan(1000);
        // Una tabla que no cabe salta de página en vez de cortarse.
        expect(pageCount(await buildMemoPdf(bigTable))).toBeGreaterThan(1);
    });

    it('un memo vacío sigue siendo un PDF válido de una página', async () => {
        const pdf = await buildMemoPdf('');
        expect(pdf.subarray(0, 5).toString('latin1')).toBe('%PDF-');
        expect(pageCount(pdf)).toBe(1);
    });

    it('el pie y los títulos no ligan «fi»: copiar del PDF no suelta letras', async () => {
        // Regresión: la tipografía de marca (Instrument Serif) fundía «fi» en
        // un solo glifo y varios visores lo perdían al copiar («financiero»
        // -> «fnanciero» en el pie). Sin la ligadura no hay glifo fusionado
        // que incrustar, así que el mapa ToUnicode no puede llevar una
        // entrada que expanda un glifo a «fi»/«Fi».
        const pdf = await buildMemoPdf('# Memo de tesis — FIS (Fiserv)\n\nCifras de confianza.');
        const text = inflatedStreams(pdf);
        // Control positivo: la inspección sí encontró mapas ToUnicode (si no,
        // el test pasaría en vacío aunque la ligadura siguiera ahí).
        expect(text).toContain('beginbfrange');
        expect(text).not.toContain('<0066 0069>');
        expect(text).not.toContain('<0046 0069>');
        expect(pageCount(pdf)).toBe(1);
    });

    it('maqueta el caso release de borrador sparse sin añadir valoración', async () => {
        const markdown = readFileSync(
            path.join(process.cwd(), 'data-engine/tests/release_thesis_matrix/fixtures/pdf_sparse_draft.md'),
            'utf8',
        );
        expect(markdown).toContain('BORRADOR sin publicar');
        for (const forbidden of ['999', '888', '40 %', '$', 'Valoración y escenarios', 'Margen de seguridad']) {
            expect(markdown).not.toContain(forbidden);
        }
        const pdf = await buildMemoPdf(markdown);
        expect(pdf.subarray(0, 5).toString('latin1')).toBe('%PDF-');
        expect(pageCount(pdf)).toBe(1);
    });

    describe('título de sección huérfano', () => {
        /** Operadores de texto de la página 1 (cada línea pintada es uno). */
        const page1TextOps = (pdf: Buffer) => {
            const raw = pdf.toString('latin1');
            for (const match of raw.matchAll(/stream\r?\n([\s\S]*?)endstream/g)) {
                try {
                    const text = inflateSync(Buffer.from(match[1], 'latin1')).toString('latin1');
                    if (text.includes(' Tf')) return (text.match(/\bT[jJ]\b/g) ?? []).length;
                } catch {
                    // no flate
                }
            }
            return -1;
        };
        const lines = (k: number) => Array.from({ length: k }, (_, i) => `LINEA ${i}`).join('\n\n');

        it('el umbral es exacto: justo en el límite cabe, un punto más salta de página', () => {
            expect(HEADING_MIN_ROOM).toBe(90);
            const bottom = 842 - 56;
            expect(headingNeedsNewPage(bottom - HEADING_MIN_ROOM, 842, 56)).toBe(false);
            expect(headingNeedsNewPage(bottom - HEADING_MIN_ROOM + 1, 842, 56)).toBe(true);
            expect(headingNeedsNewPage(100, 842, 56)).toBe(false);
        });

        it('un «##» que quedaría al pie pasa a la página siguiente con su contenido', async () => {
            let guarded = 0;
            for (let k = 20; k <= 80; k += 1) {
                const base = await buildMemoPdf(`# T\n\n${lines(k)}`);
                const withHeading = await buildMemoPdf(`# T\n\n${lines(k)}\n\n## Sección\n\nFIN`);
                if (pageCount(base) === 1 && pageCount(withHeading) === 2) {
                    guarded += 1;
                    // La página 1 no gana ni un operador de texto: el título no se quedó abajo.
                    expect(page1TextOps(base)).toBeGreaterThan(0);
                    expect(page1TextOps(withHeading)).toBe(page1TextOps(base));
                }
            }
            // Control positivo: el barrido sí cruzó el caso (si no, el test pasaría en vacío).
            expect(guarded).toBeGreaterThan(0);
        });
    });

    describe('informe completo: portada, indice, enlaces y marcadores', () => {
        const metadata = {
            ticker: 'ITX.MC', name: 'Inditex', currency: 'EUR', version: 3,
            status: 'publicada', rating: 'mantener', draft: false,
            generated_at: '2026-12-12T09:00:00Z', updated_at: '2026-12-12T09:00:00Z',
            price: 58.64, price_as_of: '2026-12-11', bear: 43.91, base: 53.89,
            bull: 63.87, expected: 53.89, margin_of_safety: -0.0881,
            probabilities: { bear: 0.25, base: 0.5, bull: 0.25 },
            scores: { data_confidence: 90, source_coverage: 85, red_team: 70, valuation_risk: 65 },
            fingerprint: 'huella-1',
        };
        const memo = [
            '# Memo de tesis — ITX.MC (Inditex)', '',
            `<!-- gerarai-pdf:${JSON.stringify(metadata)} -->`, '',
            'Versión 3 · estado publicada', '',
            '## Hipótesis', 'Texto de la hipótesis.', '',
            '## Valoración y escenarios',
            '| Escenario | Valor | Probabilidad |', '|---|---|---|',
            '| Bajista | 43,91 EUR | 25 % |', '| Base | 53,89 EUR | 50 % |', '',
            '## Fuentes', '- [primaria] Ventas — [fuente](https://example.com/resultados)', '',
            '## Metodología y límites', 'Not financial advice.', '',
        ].join('\n');

        const coverText = async (locale: 'es' | 'en', status: string) => {
            const draft = { ...metadata, draft: true, status, rating: null, price: null, bear: null,
                base: null, bull: null, expected: null, margin_of_safety: null };
            const pdf = await buildMemoPdf(`# PDFT\n\n<!-- gerarai-pdf:${JSON.stringify(draft)} -->\n\nFixture`, {
                cover: true, locale,
            });
            // Los chips están en Helvetica/WinAnsi. Reúne los tramos hex de cada
            // operador de texto para no depender del kerning del literal.
            return [...inflatedStreams(pdf).matchAll(/^\[(.*?)\] TJ$/gm)].map(([, op]) =>
                [...op.matchAll(/<([\da-f]+)>/gi)].map(([, hex]) => Buffer.from(hex, 'hex').toString('latin1')).join(''),
            );
        };

        it.each([['es', 'Borrador'], ['en', 'Draft']] as const)(
            'pinta un solo chip de borrador aun con estado equivalente (%s)', async (locale, label) => {
                const lines = await coverText(locale, label.toLowerCase());
                expect(lines.filter((line) => line.toLowerCase() === label.toLowerCase())).toEqual([label]);
            },
        );

        it('mantiene el estado cuando no significa lo mismo que borrador', async () => {
            const lines = await coverText('es', 'datos insuficientes');
            expect(lines).toContain('Borrador');
            expect(lines).toContain('datos insuficientes');
        });

        it('extrae los metadatos y los retira del cuerpo', () => {
            const { metadata: parsed, markdown } = extractPdfMetadata(memo);
            expect(parsed?.ticker).toBe('ITX.MC');
            expect(parsed?.expected).toBe(53.89);
            expect(markdown).not.toContain('gerarai-pdf');
            expect(extractPdfMetadata('# Sin metadatos').metadata).toBeNull();
            expect(extractPdfMetadata('<!-- gerarai-pdf:no-json -->').metadata).toBeNull();
        });

        it('con portada e indice: mas paginas, enlaces clicables y marcadores', async () => {
            const plain = await buildMemoPdf(memo);
            const full = await buildMemoPdf(memo, { cover: true, toc: true });
            // Portada + indice + cuerpo frente al flujo directo de 1 pagina.
            expect(pageCount(plain)).toBe(1);
            expect(pageCount(full)).toBe(3);
            const raw = full.toString('latin1');
            expect(raw).toContain('/Subtype /Link');
            expect(raw).toContain('https://example.com/resultados');
            expect(raw).toContain('/Outlines');
            // El comentario de metadatos nunca se pinta en el cuerpo.
            expect(inflatedStreams(full)).not.toContain('gerarai-pdf');
            expect(raw).toContain('/Author');
        });

        it('la cabecera de una tabla larga se repite al partirse', async () => {
            const rows = Array.from({ length: 90 }, (_, i) => `| fila ${i} | ${i},5 EUR |`);
            const md = ['# T', '', '| ColumnaUnica | Valor |', '|---|---|', ...rows].join('\n');
            const pdf = await buildMemoPdf(md);
            expect(pageCount(pdf)).toBeGreaterThan(1);
            // El texto va como glifos; la banda de cabecera (relleno acento
            // #0f766e) aparece una vez por pagina que la tabla ocupa.
            const headerBands =
                inflatedStreams(pdf).split('0.4627450980392157 0.43137254901960786 scn').length - 1;
            expect(headerBands).toBeGreaterThanOrEqual(2);
        });

        it('listas numeradas/anidadas, codigo y #### no rompen la maqueta', async () => {
            const md = [
                '# T', '', '#### Detalle', '1. primero', '2. segundo', '  - anidado',
                '', '```', 'codigo <sin> ejecutar', '```', '', '> aviso **importante**', '',
            ].join('\n');
            const pdf = await buildMemoPdf(md);
            expect(pdf.subarray(0, 5).toString('latin1')).toBe('%PDF-');
            expect(pageCount(pdf)).toBe(1);
        });
    });


    describe('v2: portada con veredicto/rango y gráficos gerarai-chart', () => {
        const metadata = {
            ticker: 'ITX.MC', name: 'Inditex', currency: 'EUR', version: 3,
            status: 'publicada', rating: 'mantener', draft: false,
            generated_at: '2026-12-12T09:00:00Z', updated_at: '2026-12-12T09:00:00Z',
            price: 58.64, price_as_of: '2026-12-11', bear: 43.91, base: 53.89,
            bull: 63.87, expected: 53.89, margin_of_safety: -0.0881,
            probabilities: { bear: 0.25, base: 0.5, bull: 0.25 },
            scores: { data_confidence: 90, source_coverage: 85, red_team: 70, valuation_risk: 65 },
            fingerprint: 'huella-v2',
        };
        const chart = {
            type: 'bar', title: 'Ventas y beneficio neto',
            labels: ['FY2021', 'FY2022', 'FY2023'],
            series: [
                { name: 'Ventas', values: [27716, 32569, 35947] },
                { name: 'Beneficio neto', values: [3243, 4130, 5381] },
            ],
            unit: 'M€',
        };

        it('parseMemoChart acepta válido y rechaza inválido sin lanzar', () => {
            expect(parseMemoChart(JSON.stringify(chart))?.series).toHaveLength(2);
            expect(parseMemoChart('no-json')).toBeNull();
            expect(parseMemoChart(JSON.stringify({ ...chart, type: 'pie' }))).toBeNull();
            expect(parseMemoChart(JSON.stringify({
                ...chart, series: [{ name: 'x', values: [1, 2] }],
            }))).toBeNull();
            expect(parseMemoChart(JSON.stringify({
                ...chart, series: [{ name: 'x', values: [1, 'a', 3] }],
            }))).toBeNull();
            expect(parseMemoChart(JSON.stringify({ ...chart, labels: [] }))).toBeNull();
        });

        it('null en una serie es hueco (no cero); vacío/booleano invalida; todo null se omite', async () => {
            const withGap = {
                type: 'bar', title: 'Ventas', labels: ['FY2021', 'FY2022', 'FY2023'],
                series: [{ name: 'Ventas', values: [100, null, 300] }], unit: 'M€',
            };
            expect(parseMemoChart(JSON.stringify(withGap))?.series[0].values).toEqual([100, null, 300]);
            // Number('') y Number(true) daban 0/1: no son datos, invalidan el bloque.
            expect(parseMemoChart(JSON.stringify({
                ...withGap, series: [{ name: 'x', values: [100, '', 300] }],
            }))).toBeNull();
            expect(parseMemoChart(JSON.stringify({
                ...withGap, series: [{ name: 'x', values: [100, true, 300] }],
            }))).toBeNull();
            expect(parseMemoChart(JSON.stringify({
                ...withGap, series: [{ name: 'x', values: [null, null, null] }],
            }))).toBeNull();
            // El hueco se declara «N/D» en el PDF en vez de pintar una barra a
            // cero (el texto va codificado por glifos: se verifica que el
            // gráfico con hueco se pinta y ocupa más que el texto plano).
            const memo = ['# T', '', '```gerarai-chart', JSON.stringify(withGap), '```', '', 'Texto.'].join('\n');
            const pdf = await buildMemoPdf(memo);
            expect(pageCount(pdf)).toBe(1);
            expect(pdf.length).toBeGreaterThan((await buildMemoPdf('# T\n\nTexto.')).length);
            const lineGap = { ...withGap, type: 'line' };
            const linePdf = await buildMemoPdf(['# T', '', '```gerarai-chart', JSON.stringify(lineGap), '```'].join('\n'));
            expect(pageCount(linePdf)).toBe(1);
        });

        it('gráfico válido se pinta; inválido se omite y no rompe', async () => {
            const withChart = ['# T', '', '```gerarai-chart', JSON.stringify(chart), '```', '', 'Texto.'].join('\n');
            const lineChart = {
                type: 'line', title: 'Márgenes', labels: ['FY2021', 'FY2022'],
                series: [{ name: 'Margen bruto', values: [57.1, 57.0] }], unit: '%',
            };
            const withLine = ['# T', '', '```gerarai-chart', JSON.stringify(lineChart), '```'].join('\n');
            const invalid = ['# T', '', '```gerarai-chart', '{roto', '```', '', 'Texto.'].join('\n');
            const plain = await buildMemoPdf('# T\n\nTexto.');
            const chartPdf = await buildMemoPdf(withChart);
            const linePdf = await buildMemoPdf(withLine);
            const invalidPdf = await buildMemoPdf(invalid);
            expect(pageCount(chartPdf)).toBe(1);
            expect(pageCount(linePdf)).toBe(1);
            expect(pageCount(invalidPdf)).toBe(1);
            // El gráfico aporta operadores de dibujo: el PDF crece frente al plano
            // y frente al bloque inválido omitido.
            expect(chartPdf.length).toBeGreaterThan(plain.length);
            expect(chartPdf.length).toBeGreaterThan(invalidPdf.length);
            expect(inflatedStreams(invalidPdf)).not.toContain('gerarai-chart');
        });

        it('portada v2 con veredicto y rango; borrador sin cifras no rompe', async () => {
            const memo = [
                '# Memo de tesis — ITX.MC (Inditex)', '',
                `<!-- gerarai-pdf:${JSON.stringify(metadata)} -->`, '',
                '## Hipótesis', 'Texto.', '', '## Fuentes', '1. [primaria] Nota.', '',
                '## Metodología y límites', 'Not financial advice.', '',
            ].join('\n');
            const full = await buildMemoPdf(memo, { cover: true, toc: true });
            expect(pageCount(full)).toBe(3);
            const draftMeta = {
                ...metadata, draft: true, rating: null, price: null, bear: null,
                base: null, bull: null, expected: null, margin_of_safety: null,
            };
            const draftMemo = memo.replace(JSON.stringify(metadata), JSON.stringify(draftMeta));
            const draftPdf = await buildMemoPdf(draftMemo, { cover: true, toc: true });
            expect(pageCount(draftPdf)).toBe(3);
            expect(draftPdf.subarray(0, 5).toString('latin1')).toBe('%PDF-');
        });
    });

    describe('puerta de completitud en portada', () => {
        const base = {
            ticker: 'ITX.MC', name: 'Inditex', currency: 'EUR', version: 3,
            status: 'publicada', rating: 'mantener', draft: false,
            generated_at: '2026-12-12T09:00:00Z', updated_at: '2026-12-12T09:00:00Z',
            price: 58.64, price_as_of: '2026-12-11', bear: 43.91, base: 53.89,
            bull: 63.87, expected: 53.89, margin_of_safety: -0.0881,
            probabilities: { bear: 0.25, base: 0.5, bull: 0.25 },
            scores: { data_confidence: 90, source_coverage: 85, red_team: 70, valuation_risk: 65 },
            fingerprint: 'huella-completitud',
        };
        const memoWith = (meta: object) => [
            '# Memo de tesis — ITX.MC (Inditex)', '',
            `<!-- gerarai-pdf:${JSON.stringify(meta)} -->`, '',
            '## Hipótesis', 'Texto.', '',
            '## Metodología y límites', 'Not financial advice.', '',
        ].join('\n');

        // PDFKit divide el texto de Helvetica en fragmentos TJ para el kerning.
        const renderedText = (pdf: Buffer) => Array.from(
            inflatedStreams(pdf).matchAll(/<([0-9a-f]+)>/gi),
            ([, encoded]) => Buffer.from(encoded, 'hex').toString('latin1'),
        ).join('').replace(/\xa0/g, ' ');

        it.each(['es', 'en'] as const)('no avala una valoración histórica sin cuadre (%s)', async (locale) => {
            const en = locale === 'en';
            const hidden = { bear: null, base: null, bull: null };
            for (const [changes, reason] of [
                [{ probabilities: hidden, valuation_review: 'missing_weights' }, en ? 'Missing weights' : 'Faltan pesos'],
                [{ probabilities: hidden, valuation_review: 'unreconciled' }, en ? 'do not reconcile' : 'no cuadran'],
                // Backends anteriores: sin causa explícita; pesos ocultos o de otro modelo.
                [{ probabilities: hidden }, en ? 'cannot be verified' : 'no se pueden verificar'],
                [{
                    bear: 150, base: 220, bull: 300, expected: 235,
                    probabilities: { bear: 0.2, base: 0.55, bull: 0.25 }, // 226, no 235
                }, en ? 'do not reconcile' : 'no cuadran'],
                [{ probabilities: { bear: 0.25, base: 0.49, bull: 0.25 } }, en ? 'do not reconcile' : 'no cuadran'],
                [{ bear: base.bull, bull: base.bear }, en ? 'do not reconcile' : 'no cuadran'],
            ] as const) {
                const meta = { ...base, ...changes };
                const pdf = await buildMemoPdf(memoWith(meta), { cover: true, locale });
                const text = renderedText(pdf);
                expect(text).toContain(en ? 'Valuation under review' : 'Valoración en revisión');
                expect(text).toContain(reason);
                expect(text).toContain(en ? 'Historical expected value' : 'Valor esperado histórico');
                expect(text).toContain(meta.expected.toFixed(2).replace('.', en ? '.' : ','));
                expect(text).not.toMatch(/VEREDICTO|VERDICT|mantener|ponderado por probabilidad|probability-weighted/);
                expect(text).toContain('huella-completitud');
            }
        });

        it.each(['es', 'en'] as const)('mantiene veredicto y 19,5 + 61 + 19,5 sin redondear a 101 (%s)', async (locale) => {
            const meta = { ...base, probabilities: { bear: 0.195, base: 0.61, bull: 0.195 } };
            const text = renderedText(await buildMemoPdf(memoWith(meta), { cover: true, locale }));
            expect(text).toContain(locale === 'en' ? 'VERDICT' : 'VEREDICTO');
            expect(text).toContain(locale === 'en' ? 'probability-weighted' : 'ponderado por probabilidad');
            expect(text.match(/19[.,]5 ?%/g)).toHaveLength(2);
            expect(text).toMatch(/61 ?%/);
            expect(text).not.toMatch(/under review|en revisión/);
        });

        it('mantiene el aviso legal en portada aun con muchos controles pendientes', async () => {
            const meta = {
                ...base,
                name: 'Multiple Company Names Holdings and International Consolidated Capital Markets, Inc.',
                completeness: {
                    complete: false,
                    missing: Array.from({ length: 25 }, (_, i) => 'quality_product_customers_competition_' + i),
                },
            };
            const pdf = await buildMemoPdf(memoWith(meta), { cover: true, readable: true });
            const full = await buildMemoPdf(memoWith(base), { cover: true, readable: true });
            expect(pageCount(pdf)).toBe(pageCount(full));
            expect(renderedText(pdf)).toContain('No es asesoramiento financiero');
            expect(renderedText(pdf)).not.toContain('quality_product_customers_competition_');
        });

        it('incompleto: metadatos parsean y la portada gana chip y aviso', async () => {
            const incomplete = {
                ...base,
                completeness: {
                    complete: false,
                    missing: ['finances', 'sources'],
                    blocks: { finances: 'missing', sources: 'missing', position: 'present' },
                },
            };
            const { metadata: parsed } = extractPdfMetadata(memoWith(incomplete));
            expect(parsed?.completeness?.complete).toBe(false);
            expect(parsed?.completeness?.missing).toEqual(['finances', 'sources']);
            const labelled = await buildMemoPdf(memoWith(incomplete), { cover: true, toc: true });
            const complete = await buildMemoPdf(
                memoWith({ ...base, completeness: { complete: true, missing: [], blocks: {} } }),
                { cover: true, toc: true },
            );
            const legacy = await buildMemoPdf(memoWith(base), { cover: true, toc: true });
            expect(pageCount(labelled)).toBe(pageCount(complete));
            // Chip + aviso de faltantes: la portada incompleta pinta más texto.
            expect(labelled.length).toBeGreaterThan(complete.length);
            expect(legacy.subarray(0, 5).toString('latin1')).toBe('%PDF-');
            expect(inflatedStreams(labelled)).not.toContain('gerarai-pdf');
        });
    });

    describe('idioma del pie', () => {
        const streams = async (locale?: 'es' | 'en') => inflatedStreams(await buildMemoPdf('# T\n\ncuerpo', locale ? { locale } : {}));
        it('por defecto el pie es el castellano de siempre (las tesis no cambian)', async () => {
            expect(await streams()).toBe(await streams('es'));
            expect(FOOTER_TEXT.es).toBe('GerarAI — documento informativo, no es asesoramiento financiero');
        });
        it('en inglés el pie cambia', async () => {
            expect(await streams('en')).not.toBe(await streams('es'));
            expect(FOOTER_TEXT.en).toBe('GerarAI — informational document, not financial advice');
        });
    });

    describe('legibilidad (tras flag): maqueta amplia y puerta', () => {
        const sentence =
            'La empresa vende aceleradores de computación y el mercado valora su ' +
            'crecimiento, pero la concentración de clientes condiciona el margen. ';
        const memo = [
            '# Memo de tesis — NVDA (NVIDIA)', '',
            ...Array.from({ length: 6 }, (_, i) => [
                `## Sección ${i}`, '', `### Detalle ${i}`, '',
                sentence.repeat(6), '',
                '| Métrica | Valor |', '|---|---|', '| Ingresos | 10 |', '',
                '- punto uno con contexto suficiente para leerlo sin prisa', '',
            ]).flat(),
        ].join('\n');

        it('la especificación cumple el suelo: cuerpo, tablas, línea, densidad', () => {
            expect(READABLE_LAYOUT.bodyPt).toBeGreaterThanOrEqual(11);
            expect(READABLE_LAYOUT.tablePt).toBeGreaterThanOrEqual(9.5);
            expect(READABLE_LAYOUT.leadingRatio).toBeGreaterThanOrEqual(1.45);
            expect(READABLE_LAYOUT.h2Pt).toBeGreaterThan(READABLE_LAYOUT.h3Pt);
            expect(READABLE_LAYOUT.h3Pt).toBeGreaterThan(READABLE_LAYOUT.bodyPt);
            const report = evaluatePdfReadability(memo);
            expect(report.ok).toBe(true);
            expect(report.metrics.lineChars).toBeGreaterThanOrEqual(65);
            expect(report.metrics.lineChars).toBeLessThanOrEqual(75);
            expect(report.metrics.charsPerPage).toBeLessThanOrEqual(3200);
        });

        it('la puerta rechaza la maqueta heredada densa y pequeña', () => {
            const report = evaluatePdfReadability(memo, LEGACY_LAYOUT);
            expect(report.ok).toBe(false);
            const joined = report.issues.join(' ');
            expect(joined).toContain('cuerpo');
            expect(joined).toContain('línea');
            expect(joined).toContain('densidad');
        });

        it('la puerta rechaza sin jerarquía y con párrafo-muro sin corte', () => {
            expect(evaluatePdfReadability('# T\n\nTexto breve.').ok).toBe(false);
            const wall = ['## A', '### a', '## B', '### b', '## C', '### c', '', 'palabra '.repeat(200)].join('\n');
            const report = evaluatePdfReadability(wall);
            expect(report.ok).toBe(false);
            expect(report.issues.join(' ')).toContain('párrafo');
        });

        it('parte el párrafo-muro por frases sin perder palabras', () => {
            const text = sentence.repeat(12);
            const parts = splitReadableParagraph(text);
            expect(parts.length).toBeGreaterThan(1);
            expect(parts.every((part) => part.length <= 700)).toBe(true);
            expect(parts.join(' ').split(/\s+/)).toEqual(text.trim().split(/\s+/));
            expect(splitReadableParagraph('Corto.')).toEqual(['Corto.']);
        });

        it('legible pagina más que heredado con el mismo contenido', async () => {
            const legacy = await buildMemoPdf(memo);
            const readable = await buildMemoPdf(memo, { readable: true });
            expect(pageCount(readable)).toBeGreaterThan(pageCount(legacy));
        });

        it('el flag viaja en los metadatos; sin él, maqueta heredada', async () => {
            const meta = {
                ticker: 'NVDA', name: 'NVIDIA', currency: 'USD', version: 2,
                status: 'publicada', rating: 'mantener', draft: false,
                generated_at: '2026-12-12T09:00:00Z', updated_at: '2026-12-12T09:00:00Z',
                price: 100, price_as_of: '2026-12-11', bear: 80, base: 110,
                bull: 140, expected: 110, margin_of_safety: 0.09,
                probabilities: { bear: 0.25, base: 0.5, bull: 0.25 },
                scores: { data_confidence: 90, source_coverage: 85, red_team: 70, valuation_risk: 65 },
                fingerprint: 'huella-legible',
            };
            const withFlag = memo.replace(
                '# Memo de tesis — NVDA (NVIDIA)',
                `# Memo de tesis — NVDA (NVIDIA)\n\n<!-- gerarai-pdf:${JSON.stringify({ ...meta, readability: { enabled: true } })} -->`,
            );
            const { metadata: parsed } = extractPdfMetadata(withFlag);
            expect(parsed?.readability?.enabled).toBe(true);
            const viaMeta = await buildMemoPdf(withFlag, { cover: true, toc: true });
            const legacy = await buildMemoPdf(memo, { cover: true, toc: true });
            expect(pageCount(viaMeta)).toBeGreaterThan(pageCount(legacy));
        });

        it('si la puerta no cumple, la portada lo rotula (es/en)', async () => {
            const meta = {
                ticker: 'NVDA', name: 'NVIDIA', currency: 'USD', version: 2,
                status: 'publicada', rating: 'mantener', draft: false,
                generated_at: '2026-12-12T09:00:00Z', updated_at: '2026-12-12T09:00:00Z',
                price: 100, price_as_of: '2026-12-11', bear: 80, base: 110,
                bull: 140, expected: 110, margin_of_safety: 0.09,
                probabilities: { bear: 0.25, base: 0.5, bull: 0.25 },
                scores: { data_confidence: 90, source_coverage: 85, red_team: 70, valuation_risk: 65 },
                fingerprint: 'huella-muro',
                readability: { enabled: true },
            };
            const wallMemo = [
                '# Memo de tesis — NVDA (NVIDIA)', '',
                `<!-- gerarai-pdf:${JSON.stringify(meta)} -->`, '',
                '## Única sección', '', 'palabra '.repeat(200), '',
            ].join('\n');
            const labelled = await buildMemoPdf(wallMemo, { cover: true });
            const labelledEn = await buildMemoPdf(wallMemo, { cover: true, locale: 'en' });
            // Chip + aviso: más texto pintado que la misma portada sin rotular
            // (sin flag no hay puerta ni aviso).
            const unlabelled = await buildMemoPdf(
                wallMemo.replace('"readability":{"enabled":true}', '"readability":{"enabled":false}'),
                { cover: true },
            );
            expect(labelled.length).toBeGreaterThan(unlabelled.length);
            expect(labelledEn.subarray(0, 5).toString('latin1')).toBe('%PDF-');
            expect(inflatedStreams(labelled)).not.toContain('gerarai-pdf');
        });
    });
});
