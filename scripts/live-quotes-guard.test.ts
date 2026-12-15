/**
 * Guard del panel /mercados (lib/market/live-quotes.ts):
 *  - el catalogo no tiene simbolos repetidos ni campos vacios (una fila
 *    rota pintaria una cotizacion sin nombre o duplicada);
 *  - parseYahooQuote nunca inventa el cambio: sin cierre previo del
 *    proveedor devuelve change/changePercent a null (la UI pinta N/D);
 *  - la unidad la fija el catalogo (un indice son puntos, F152).
 */
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
// node --test (--experimental-strip-types) exige la extension .ts en runtime; tsc la
// prohibe (TS5097). La directiva solo cubre la primera importacion que la sigue:
// un supresor por import.
// @ts-expect-error -- ver la nota superior
import { LIVE_QUOTE_GROUPS, formatQuoteAge, formatQuoteChangePercent, parseYahooQuote, resolveGroupRows, yahooChartRequest, type LiveQuoteSpec } from '../lib/market/live-quotes.ts';
// @ts-expect-error -- ver la nota superior
import { LIVE_QUOTE_INSTRUMENT_KEYS } from '../lib/market/live-quote-instrument-keys.generated.ts';

test('catalogo: simbolos unicos, nombre y kind/unit coherentes', () => {
    const seen = new Set<string>();
    for (const group of LIVE_QUOTE_GROUPS) {
        assert.ok(group.specs.length > 0, `grupo ${group.key} vacio`);
        for (const spec of group.specs) {
            assert.ok(spec.symbol.length > 0 && spec.nameKey.trim().length > 0, `spec incompleto: ${JSON.stringify(spec)}`);
            // El nombre visible vive en el diccionario (es/en), no en el modulo,
            // y el mapa generado apunta a SU clave (mutante swap gspc<->ixic muerto).
            assert.equal(LIVE_QUOTE_INSTRUMENT_KEYS[spec.nameKey], `markets.live.instruments.${spec.nameKey}`, `${spec.symbol}: mapa de clave desviado`);
            for (const lang of ['es', 'en']) {
                const messages = JSON.parse(readFileSync(new URL(`../lib/i18n/messages/${lang}/markets.json`, import.meta.url), 'utf8'));
                const nombre = messages.live.instruments[spec.nameKey];
                assert.ok(typeof nombre === 'string' && nombre.trim().length > 0, `${spec.symbol}: sin nombre ${lang} en markets.live.instruments.${spec.nameKey}`);
            }
            assert.equal(spec.kind, group.key, `${spec.symbol} en grupo equivocado`);
            assert.ok(!seen.has(spec.symbol), `simbolo repetido: ${spec.symbol}`);
            seen.add(spec.symbol);
            if (spec.kind === 'indice' || spec.kind === 'futuro') assert.equal(spec.unit, 'index', `${spec.symbol}: un indice/futuro son puntos`);
            // LSE en peniques (GBp), resto de acciones en EUR (pin propio abajo).
            if (spec.kind === 'accion') assert.ok(['EUR', 'GBp', 'SEK', 'DKK'].includes(spec.unit), `${spec.symbol}: acciones en EUR o GBp (LSE)`);
            if (spec.kind === 'divisa') assert.equal(spec.unit, 'cruz', `${spec.symbol}: cruz de divisas sin unidad monetaria`);
        }
    }
});

test('catalogo: las materias son USD salvo excepciones declaradas en la nota (TTF en EUR, granos/café/azúcar en centavos)', () => {
    // Si una materia cotiza en otra divisa/unidad y la nota no la nombra, la
    // fila pintaria el precio en la unidad equivocada: el TTF va en EUR/MWh y
    // los granos, el café y el azúcar en CENTAVOS de dólar (como $ serian 100x).
    const materias = LIVE_QUOTE_GROUPS.find((g) => g.key === 'materia')!.specs;
    const CENTAVOS = new Set(['ZC=F', 'ZW=F', 'ZS=F', 'KC=F', 'SB=F', 'CT=F', 'LE=F', 'HE=F', 'OJ=F', 'ZL=F', 'KE=F']);
    for (const spec of materias) {
        if (spec.symbol === 'TTF=F') assert.equal(spec.unit, 'EUR', 'TTF=F cotiza en euros (EUR/MWh)');
        else if (CENTAVOS.has(spec.symbol)) assert.equal(spec.unit, 'USC', `${spec.symbol}: Yahoo lo informa en centavos de dólar`);
        else assert.equal(spec.unit, 'USD', `${spec.symbol}: la nota del grupo dice dólares`);
    }
    const ttf = materias.some((s) => s.symbol === 'TTF=F');
    const hayCentavos = materias.some((s) => s.unit === 'USC');
    const es = JSON.parse(readFileSync(new URL('../lib/i18n/messages/es/markets.json', import.meta.url), 'utf8'));
    const en = JSON.parse(readFileSync(new URL('../lib/i18n/messages/en/markets.json', import.meta.url), 'utf8'));
    assert.equal(/TTF/.test(es.live.notes.materia), ttf, 'nota es de materias y presencia de TTF=F desincronizadas');
    assert.equal(/TTF/.test(en.live.notes.materia), ttf, 'nota en de materias y presencia de TTF=F desincronizadas');
    assert.equal(/centavos/.test(es.live.notes.materia), hayCentavos, 'nota es de materias y presencia de materias en centavos desincronizadas');
    assert.equal(/US cents/.test(en.live.notes.materia), hayCentavos, 'nota en de materias y presencia de materias en centavos desincronizadas');
});

test('catalogo: pestañas de grupo del i18n sincronizadas con los grupos del catalogo (es y en)', () => {
    // Una pestaña sin grupo pintaria un tab vacio; un grupo sin pestaña,
    // filas sin donde mostrarse. Las claves tienen que ser exactamente las
    // del catalogo en ambos idiomas.
    const catalogKeys = LIVE_QUOTE_GROUPS.map((g) => g.key).sort();
    for (const lang of ['es', 'en']) {
        const messages = JSON.parse(readFileSync(new URL(`../lib/i18n/messages/${lang}/markets.json`, import.meta.url), 'utf8'));
        const tabKeys = Object.keys(messages.live.tabs).sort();
        assert.deepEqual(tabKeys, catalogKeys, `tabs ${lang} desincronizadas con el catalogo: ${tabKeys} vs ${catalogKeys}`);
        for (const key of catalogKeys) {
            assert.ok(messages.live.tabs[key].trim().length > 0, `tab ${lang} vacia para ${key}`);
        }
    }
});

test('catalogo: el conteo por grupo esta pineado (una baja silenciosa rompe el guard)', () => {
    // Quitar un simbolo suelto del catalogo no lo detecta ningun otro guard
    // (mutante del auditor 10-dic-2026: EBRO.MC borrado, todo en verde).
    // Cualquier alta o baja legitima exige actualizar este mapa en la misma
    // PR, con su verificacion en vivo adjunta.
    const CONTEO_ESPERADO: Record<string, number> = {
        indice: 40,
        futuro: 8,
        accion: 80,
        materia: 26,
        divisa: 58,
    };
    for (const group of LIVE_QUOTE_GROUPS) {
        assert.equal(group.specs.length, CONTEO_ESPERADO[group.key], `grupo ${group.key}: ${group.specs.length} simbolos, esperados ${CONTEO_ESPERADO[group.key]}`);
    }
});

test('catalogo: no entran simbolos con verificacion fallida o feed roto (10-dic-2026)', () => {
    // Medido con la chart API en vivo: FESX=F, ^PSI20 y ^V2TX responden error
    // (sin precio utilizable); ^HSI llevaba ~16 h congelado con Hong Kong
    // abierto (re-confirmado 10-dic ~02:30 CET tras la apertura: 1041 min,
    // misma cotizacion, 0 barras); ^MERV lleva ~54 dias muerto y sin barras; ^CASE30, USDCNH=X y
    // EURCNH=X devuelven una sola barra (el cambio saldria N/D siempre).
    // ^BEL20, ^NZ50G y ^VN30.HM responden HTTP 404 sin datos (probe 10-dic
    // ~02:54 CET). ZO=F ~44 min y ZR=F ~29 min de retraso, GF=F ~7 h y
    // DC=F ~5 h (rompen la nota de ~10 min del grupo materia), RS=F sin
    // datos, MXNJPY=X ~5 min (rompe la nota de divisas) y EURRON=X llega con
    // meta.currency vacio (el guard de unidad la dejaria N/D): probes 10-dic
    // ~02:57-02:58 CET. USDIDR=X ~8 min medido a las 03:03 CET (rompe la
    // nota de divisas). EURBRL=X entro con el probe 2 (0-14 s) pero
    // remide 19-22 min a las 03:42-03:44 CET (feed fino de madrugada,
    // como USDBRL=X): sale del catalogo. TIO=F llega sin barras intradia
    // (solo diarias):
    // la fila saldria sin hora del proveedor (probe 03:12 CET).
    // 000300.SS y ^TASI.SR traen una sola barra diaria: el cambio saldria
    // N/D siempre (probe 03:15 CET). EURTHB=X y TRYJPY=X a ~4 min medido
    // a las 03:17 CET (rompen la nota de divisas, como MXNJPY=X).
    // ^QE30.QA y ^TADAWUL.SR: HTTP 404 sin datos (04:12 CET). DFMGI.AE
    // trae una sola barra diaria (cambio N/D permanente, 04:12 CET).
    // EURINR=X a ~4 min medido a las 04:12 CET (rompe la nota de divisas).
    // ^SPIPSA, ^SPCLXIPSA, ^COLCAP, ^SPBLPGPT y ^IGBVL (Chile, Colombia,
    // Peru): HTTP 404 sin datos (probe 06:12 CET); Yahoo no cubre esas
    // plazas. KRWJPY=X y SGDHKD=X a ~5 min medido a las 07:12 CET
    // (rompen la nota de divisas, como MXNJPY=X).
    // Readmitir uno exige re-verificarlo y tocar este guard.
    const all = new Set(LIVE_QUOTE_GROUPS.flatMap((g) => g.specs.map((s) => s.symbol)));
    for (const rejected of ['FESX=F', '^PSI20', '^HSI', '^V2TX', '^MERV', '^CASE30', 'USDCNH=X', 'EURCNH=X', 'NI=F', 'SR3=F', 'FGBL=F', '^GD.AT', 'LTOS.MC', '^MCX', 'USDCLP=X', 'USDBRL=X', 'MGC=F', 'ETH=F', '^OBX', '^WIG20', '^BUX', '^BET', '^BEL20', '^NZ50G', '^VN30.HM', 'ZO=F', 'ZR=F', 'GF=F', 'DC=F', 'RS=F', 'MXNJPY=X', 'EURRON=X', 'USDIDR=X', 'EURBRL=X', 'TIO=F', '000300.SS', '^TASI.SR', 'EURTHB=X', 'TRYJPY=X', '^QE30.QA', '^BSESN', 'USDINR=X', '^TADAWUL.SR', 'DFMGI.AE', 'EURINR=X', '^SPIPSA', '^SPCLXIPSA', '^COLCAP', '^SPBLPGPT', '^IGBVL', 'KRWJPY=X', 'SGDHKD=X', 'NESN.SW', 'NOVN.SW', 'UBSG.SW', 'ABBN.SW', 'ROG.SW', 'EQNR.OL', 'EDP.LS', 'GALP.LS', 'JMT.LS', 'BCP.LS', 'SON.LS']) {
        assert.ok(!all.has(rejected), `${rejected} entro sin re-verificacion`);
    }
    // MGC=F y ETH=F: decision de producto, no de verificacion (duplica al
    // oro en microcontrato / colisiona con el simbolo de Ethereum).
    // Re-medido ~02:21 CET con Asia abierta: USDCNH=X, EURCNH=X y SR3=F dan
    // barras intradia (18-241) pero el cierre diario de referencia sigue sin
    // existir (1 barra diaria => cambio N/D permanente); USDINR=X marca ~3 min
    // frente a la nota "sin retraso apreciable". Siguen fuera por evidencia.
    // Re-medido con India abierta (10-dic ~04:47 CET): USDINR=X a 0 min en
    // sesion pero 14 min pre-apertura (patron EURBRL: solo en vivo en horas
    // locales; el pin la mantiene fuera hasta que mida bien en las DOS
    // ventanas, la local y la nocturna); ^BSESN sin barras intradia con el
    // mercado abierto (precio = cierre anterior, 04:47-04:48 CET), mientras
    // ^NSEBANK, de la misma plaza, cotiza en vivo.
});

test('catalogo: el formato del simbolo corresponde a su grupo (Yahoo)', () => {
    // Un simbolo bien formado en la lista equivocada no lo detecta el chequeo
    // de unicidad: una divisa sin sufijo =X o una accion sin .MC fallaria en
    // silencio contra la chart API y pintaria una fila vacia.
    // Excepciones de indice sin ^, cada una con motivo exigido (auditor
    // 10-dic-2026): ampliar esta lista sin justificar el motivo falla.
    const EXCEPCIONES_INDICE = new Map([
        ['FTSEMIB.MI', 'Borsa Italiana no usa prefijo ^ en Yahoo'],
        ['DX-Y.NYB', 'el indice dolar usa el formato propietario DX-Y.NYB'],
        ['000001.SS', 'Shanghai Composite usa codigo numerico .SS'],
        ['399001.SZ', 'Shenzhen Component usa codigo numerico .SZ'],
        ['XU100.IS', 'Borsa Istanbul usa el formato propietario XU100.IS sin ^'],
    ]);
    const indices = LIVE_QUOTE_GROUPS.find((g) => g.key === 'indice')!.specs;
    for (const [simbolo, motivo] of EXCEPCIONES_INDICE) {
        assert.ok(motivo.trim().length > 0, `${simbolo}: excepcion sin motivo`);
        assert.ok(indices.some((s) => s.symbol === simbolo), `${simbolo}: excepcion muerta, ya no esta en el catalogo`);
    }
    for (const group of LIVE_QUOTE_GROUPS) {
        for (const spec of group.specs) {
            switch (group.key) {
                case 'divisa':
                    assert.match(spec.symbol, /^[A-Z]{6}=X$/, `${spec.symbol}: las divisas son XXXYYY=X`);
                    break;
                case 'accion':
                    // .MC (continuo espanol), .PA/.AS (Euronext), .DE
                    // (Xetra), .L (LSE, en peniques) y .MI (Borsa Italiana):
                    // las plazas que la nota nombra.
                    assert.match(spec.symbol, /^[A-Z0-9-]+\.(MC|PA|DE|AS|L|MI|HE|ST|CO)$/, `${spec.symbol}: accion fuera de las plazas declaradas en la nota`);
                    break;
                case 'materia':
                case 'futuro':
                    assert.match(spec.symbol, /=F$/, `${spec.symbol}: materias y futuros son =F`);
                    break;
                case 'indice':
                    assert.ok(spec.symbol.startsWith('^') || EXCEPCIONES_INDICE.has(spec.symbol), `${spec.symbol}: indice sin ^ ni excepcion registrada con motivo`);
                    break;
                default:
                    assert.fail(`grupo nuevo sin chequeo de formato: ${group.key}`);
            }
        }
    }
});

test('parse: sin cierre previo el cambio es null, nunca 0 inventado', () => {
    const spec = { symbol: 'X', name: 'X', kind: 'accion' as const, unit: 'EUR' as const, decimals: 2 } as unknown as LiveQuoteSpec;
    const quote = parseYahooQuote(spec, { regularMarketPrice: 10, regularMarketTime: 100 });
    assert.ok(quote);
    assert.equal(quote.change, null);
    assert.equal(quote.changePercent, null);
});

test('parse: el cierre de referencia sale de las barras diarias, no del meta', () => {
    const spec = { symbol: '^X', name: 'X', kind: 'indice' as const, unit: 'index' as const, decimals: 2 } as unknown as LiveQuoteSpec;
    const d1 = 1_700_000_000; // dia 1
    const d2 = d1 + 86_400; // dia 2 (misma zona en el test: UTC por defecto)
    const quote = parseYahooQuote(
        spec,
        { regularMarketPrice: 110, regularMarketTime: d2, exchangeTimezoneName: 'UTC' },
        { timestamps: [d1, d2], closes: [100, 110] },
    );
    assert.ok(quote);
    assert.equal(quote.change, 10);
    assert.equal(quote.changePercent, 10);
    // Sin barras no hay referencia demostrable: cambio N/D, nunca inventado.
    const sinBarras = parseYahooQuote(spec, { regularMarketPrice: 110, regularMarketTime: d2, exchangeTimezoneName: 'UTC' });
    assert.ok(sinBarras);
    assert.equal(sinBarras.change, null);
    assert.equal(sinBarras.changePercent, null);
});

test('parse: precio ausente o roto devuelve null (N/D honesto)', () => {
    const spec = { symbol: 'X', name: 'X', kind: 'materia' as const, unit: 'USD' as const, decimals: 2 } as unknown as LiveQuoteSpec;
    assert.equal(parseYahooQuote(spec, null), null);
    assert.equal(parseYahooQuote(spec, {}), null);
    assert.equal(parseYahooQuote(spec, { regularMarketPrice: 0 }), null);
    assert.equal(parseYahooQuote(spec, { regularMarketPrice: Number.NaN }), null);
});

test('request: URL con el simbolo codificado y UA de navegador', () => {
    const { url, init } = yahooChartRequest('EURUSD=X');
    assert.match(url, /finance\/chart\/EURUSD%3DX\?range=5d&interval=1d$/);
    const headers = init.headers as Record<string, string>;
    assert.match(headers['User-Agent'], /Mozilla/);
});

test('resolveGroupRows: una fila N/D conserva la identidad del instrumento', () => {
    // Yahoo fallo para todo el grupo: ni una sola fila pierde nombre/simbolo.
    const rows = resolveGroupRows('indice', [null, null]);
    const specs = LIVE_QUOTE_GROUPS.find((g) => g.key === 'indice')!.specs;
    assert.equal(rows.length, specs.length);
    assert.equal(rows[0].spec.symbol, '^GSPC');
    assert.equal(rows[0].spec.nameKey, 'gspc');
    assert.equal(rows[0].quote, null);
    assert.equal(rows[1].spec.symbol, '^IXIC');
});

test('resolveGroupRows: empareja por simbolo aunque el array llegue reordenado', () => {
    const specs = LIVE_QUOTE_GROUPS.find((g) => g.key === 'divisa')!.specs;
    const meta = { regularMarketPrice: 1.12, regularMarketTime: 1_700_000_000, instrumentType: 'CURRENCY' };
    const eurusd = parseYahooQuote(specs[0], meta)!;
    const eurgbp = parseYahooQuote(specs[1], meta)!;
    // Llegan al reves del catalogo: el emparejamiento es por simbolo.
    const rows = resolveGroupRows('divisa', [eurgbp, eurusd, null, null, null]);
    assert.equal(rows[0].quote?.symbol, 'EURUSD=X');
    assert.equal(rows[1].quote?.symbol, 'EURGBP=X');
    assert.equal(rows[2].quote, null);
    assert.equal(rows[2].spec.nameKey, 'gbpusdx');
    // Cotizacion de un simbolo que no esta en el catalogo: no cuela.
    const intruso = parseYahooQuote({ ...specs[0], symbol: 'XXXX=X' }, meta)!;
    const rows2 = resolveGroupRows('divisa', [intruso]);
    assert.ok(rows2.every((r) => r.quote?.symbol !== 'XXXX=X'));
});

test('formatQuoteChangePercent: un cambio real nunca se pinta "+0,00%"', () => {
    // Un pip de cruce (0,004%): con 2 decimales seria "+0,00%" engañoso.
    assert.equal(formatQuoteChangePercent(0.004), '+0,0040');
    assert.equal(formatQuoteChangePercent(-0.0039), '-0,0039');
    // Cero exacto: "+0,00" honesto, sin ampliar.
    assert.equal(formatQuoteChangePercent(0), '+0,00');
    // Magnitudes normales: 2 decimales como siempre.
    assert.equal(formatQuoteChangePercent(0.32), '+0,32');
    assert.equal(formatQuoteChangePercent(-1.62), '-1,62');
});

test('formatQuoteAge: explicita, sin aproximacion implicita', () => {
    // Fronteras minutos: redondeo MARCADO con ~, nunca suelo implícito.
    assert.equal(formatQuoteAge(1800), 'hace ~30 min');
    assert.equal(formatQuoteAge(3540), 'hace ~59 min');
    // 59 min 31 s redondearia a 60 min: se promociona a "hace 1 h".
    assert.equal(formatQuoteAge(3571), 'hace 1 h');
    assert.equal(formatQuoteAge(3600), 'hace 1 h');
    // 90 min y 1 h 59 min: horas+minutos exactos a suelo.
    assert.equal(formatQuoteAge(5400), 'hace 1 h 30 min');
    assert.equal(formatQuoteAge(7140), 'hace 1 h 59 min');
    // Sin "2 h 0 min" redundante; edades largas conservan minutos reales.
    assert.equal(formatQuoteAge(7200), 'hace 2 h');
    // Desde 48 h la edad va en días: «hace 4.320 h» ocultaba que un dato era
    // de otra temporada (comentario en live-quotes.ts).
    assert.equal(formatQuoteAge(180720), 'hace 2 días');
    // Segundos exactos; cero, negativos (futuro/desfase) y no finitos.
    assert.equal(formatQuoteAge(45), 'hace 45 s');
    assert.equal(formatQuoteAge(0), 'hace 0 s');
    assert.equal(formatQuoteAge(-30), 'hace 0 s');
    // No finitos: frescura desconocida como N/D, nunca como "0 s" (parecería dato nuevo).
    assert.equal(formatQuoteAge(NaN), 'N/D');
    assert.equal(formatQuoteAge(Infinity), 'N/D');
    assert.equal(formatQuoteAge(-Infinity), 'N/D');
});

test('guard de unidad en runtime: divisa declarada distinta => fila descartada (10-dic-2026)', () => {
    // Si Yahoo declara una divisa o subunidad distinta de la esperada por la
    // unidad del catalogo (p.ej. USX centavos donde el catalogo espera USD),
    // pintar la fila seria un error de 100x: se descarta entera.
    const usd = { symbol: 'X', name: 'X', kind: 'materia' as const, unit: 'USD' as const, decimals: 2 } as unknown as LiveQuoteSpec;
    assert.equal(parseYahooQuote(usd, { regularMarketPrice: 10, regularMarketTime: 100, currency: 'USX' }), null);
    assert.equal(parseYahooQuote(usd, { regularMarketPrice: 10, regularMarketTime: 100, currency: 'EUR' }), null);
    const eur = { symbol: 'X', name: 'X', kind: 'accion' as const, unit: 'EUR' as const, decimals: 2 } as unknown as LiveQuoteSpec;
    assert.equal(parseYahooQuote(eur, { regularMarketPrice: 10, regularMarketTime: 100, currency: 'USD' }), null);
    // Coincide la esperada (incluso con otro formato): la fila pasa.
    const centavos = { symbol: 'X', name: 'X', kind: 'materia' as const, unit: 'USC' as const, decimals: 2 } as unknown as LiveQuoteSpec;
    assert.ok(parseYahooQuote(centavos, { regularMarketPrice: 550, regularMarketTime: 100, currency: 'USX' }));
    assert.ok(parseYahooQuote(usd, { regularMarketPrice: 10, regularMarketTime: 100, currency: 'usd' }));
    // Unidades sin divisa fija (puntos de indice, cruz de divisas): sin chequeo.
    const idx = { symbol: 'X', name: 'X', kind: 'indice' as const, unit: 'index' as const, decimals: 2 } as unknown as LiveQuoteSpec;
    assert.ok(parseYahooQuote(idx, { regularMarketPrice: 5000, regularMarketTime: 100, currency: 'JPY' }));
    const cruz = { symbol: 'X', name: 'X', kind: 'divisa' as const, unit: 'cruz' as const, decimals: 4 } as unknown as LiveQuoteSpec;
    assert.ok(parseYahooQuote(cruz, { regularMarketPrice: 1.08, regularMarketTime: 100, currency: 'USD' }));
    // Sin divisa declarada no hay conflicto demostrable: no se descarta.
    assert.ok(parseYahooQuote(usd, { regularMarketPrice: 10, regularMarketTime: 100 }));
    assert.ok(parseYahooQuote(usd, { regularMarketPrice: 10, regularMarketTime: 100, currency: null }));
});


test('catalogo: las acciones de la LSE van en peniques (GBp), nunca en libras', () => {
    // Un Shell a "3.820,5" son peniques; pintarlo como £3.820,50 seria un
    // error de 100x (misma regla que los centavos de dólar en materias).
    // La nota del grupo tiene que declarar la excepción, como hace con TTF.
    const acciones = LIVE_QUOTE_GROUPS.find((g) => g.key === 'accion')!.specs;
    const LSE = new Set(['SHEL.L', 'HSBA.L', 'GSK.L', 'BP.L', 'DGE.L', 'RIO.L']);
    for (const spec of acciones) {
        if (LSE.has(spec.symbol)) assert.equal(spec.unit, 'GBp', `${spec.symbol}: Yahoo lo informa en peniques (GBp)`);
        else assert.notEqual(spec.unit, 'GBp', `${spec.symbol}: solo la LSE cotiza en peniques`);
    }
    for (const s of LSE) assert.ok(acciones.some((spec) => spec.symbol === s), `${s}: ausente del catalogo pero pineado en el guard`);
    const es = JSON.parse(readFileSync(new URL('../lib/i18n/messages/es/markets.json', import.meta.url), 'utf8'));
    const en = JSON.parse(readFileSync(new URL('../lib/i18n/messages/en/markets.json', import.meta.url), 'utf8'));
    assert.match(es.live.notes.accion as string, /peniques/, 'nota es de acciones sin la excepción GBp');
    assert.match(en.live.notes.accion as string, /pence/, 'nota en de acciones sin la excepción GBp');
});


test('catalogo: las acciones nordicas llevan la divisa de su plaza (SEK .ST, DKK .CO, EUR .HE)', () => {
    // Una .ST en EUR o una .CO en SEK pintaria el precio con la divisa
    // equivocada; el guard de runtime compara con lo que declara Yahoo.
    const acciones = LIVE_QUOTE_GROUPS.find((g) => g.key === 'accion')!.specs;
    for (const spec of acciones) {
        if (spec.symbol.endsWith('.ST')) assert.equal(spec.unit, 'SEK', `${spec.symbol}: Estocolmo cotiza en SEK`);
        if (spec.symbol.endsWith('.CO')) assert.equal(spec.unit, 'DKK', `${spec.symbol}: Copenhague cotiza en DKK`);
        if (spec.symbol.endsWith('.HE')) assert.equal(spec.unit, 'EUR', `${spec.symbol}: Helsinki cotiza en EUR`);
    }
    const es = JSON.parse(readFileSync(new URL('../lib/i18n/messages/es/markets.json', import.meta.url), 'utf8'));
    const en = JSON.parse(readFileSync(new URL('../lib/i18n/messages/en/markets.json', import.meta.url), 'utf8'));
    assert.match(es.live.notes.accion as string, /coronas suecas.*coronas danesas/, 'nota es sin las coronas');
    assert.match(en.live.notes.accion as string, /Swedish krona.*Danish krone/, 'nota en sin las coronas');
});
