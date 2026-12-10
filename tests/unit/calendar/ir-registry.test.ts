import { describe, expect, it } from 'vitest';

import { IR_REGISTRY, callInstantUtc, irLatestPastEventFor, irLinksFor, irLiveAssetFor, isAssetActive, isoDayOf, isRealIsoDay, type IrAsset, type IrAssetKind, type IrCall, type IrSectionLabelKey } from '@/lib/ir-registry';

const ASSET_KINDS: readonly IrAssetKind[] = ['presentacion', 'webcast', 'directo', 'grabacion', 'transcripcion'];
const SECTION_LABEL_KEYS: readonly IrSectionLabelKey[] = [
    'investorEvents',
    'quarterlyResults',
    'documentsAndEvents',
    'eventsAndPresentations',
    'resultsAndReports',
    'pressReleases',
    'investorRelations',
];
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

describe('irLiveAssetFor', () => {
    it('fecha exacta con webcast: devuelve el asset y la fecha de verificación', () => {
        const live = irLiveAssetFor('meta', '2026-10-21');
        expect(live?.asset).toEqual(expect.objectContaining({ kind: 'webcast', url: 'https://events.q4inc.com/attendee/132342320' }));
        // Se compara con el dato del registro, no con un formato: si verifiedOn se actualiza, el test sigue a la fecha real.
        expect(live?.verifiedOn).toBe(IR_REGISTRY['META'].verifiedOn);
    });
    it('evento con webcast pero sin directo: devuelve el webcast', () => {
        expect(irLiveAssetFor('ASTS', '2026-11-09')?.asset.kind).toBe('webcast');
    });
    it('sin entrada, sin evento ese día o evento sin directo: null', () => {
        expect(irLiveAssetFor('ZZZZ', '2026-10-21')).toBeNull();
        expect(irLiveAssetFor('META', '2026-10-22')).toBeNull();
        expect(irLiveAssetFor('BN', '2026-11-13')).toBeNull();
    });
});

describe('IR_REGISTRY hygiene', () => {
    it('cada entrada tiene seccion https con etiqueta y fecha de verificacion ISO', () => {
        for (const [ticker, entry] of Object.entries(IR_REGISTRY)) {
            expect(ticker, ticker).toBe(ticker.toUpperCase());
            expect(entry.name.trim(), ticker).not.toBe('');
            expect(entry.section.url, ticker).toMatch(/^https:\/\//);
            expect(SECTION_LABEL_KEYS, ticker).toContain(entry.section.labelKey);
            expect(entry.verifiedOn, ticker).toMatch(ISO_DATE);
        }
    });

    it('cada evento tiene fecha ISO, periodo, url https y assets https de tipo conocido', () => {
        for (const [ticker, entry] of Object.entries(IR_REGISTRY)) {
            for (const event of entry.events) {
                expect(event.date, `${ticker} ${event.url}`).toMatch(ISO_DATE);
                expect(event.period.trim(), `${ticker} ${event.url}`).not.toBe('');
                expect(event.url, `${ticker} ${event.date}`).toMatch(/^https:\/\//);
                for (const asset of event.assets ?? []) {
                    expect(ASSET_KINDS, `${ticker} ${asset.url}`).toContain(asset.kind);
                    expect(asset.url, `${ticker} ${asset.kind}`).toMatch(/^https:\/\//);
                    expect(asset.source, `${ticker} ${asset.kind}`).toMatch(/^https:\/\//);
                }
            }
        }
    });

    it('no hay dos eventos con la misma fecha en una entrada', () => {
        for (const [ticker, entry] of Object.entries(IR_REGISTRY)) {
            const dates = entry.events.map((e) => e.date);
            expect(new Set(dates).size, ticker).toBe(dates.length);
        }
    });
});

describe('irLinksFor', () => {
    it('devuelve null para tickers sin entrada', () => {
        expect(irLinksFor('NOEXISTE', '2026-11-08')).toBeNull();
    });

    it('cubre las posiciones y watchlist registradas el 2026-11-15', () => {
        // Guard anti-regresion: cada ticker registrado responde con su seccion oficial.
        for (const ticker of [
            'META', 'BN', 'TSLA', 'ASTS', 'ZETA', 'CGEO.L', 'KRKNF', 'BABA', 'BWMX', 'KKR', 'POOL', 'CB', 'CPT', 'UBER', 'RKLB', 'ONDS',
            'AMZN', 'SCHW', 'SPGI', 'GFL', 'REXR', 'JOE', 'CSL', 'BR', 'ALX', 'CNQ.TO', 'FFH.TO', 'AMRZ', 'FRPH', 'GCC.MX', 'WOSG.L',
            'MICC.AS', 'SFC.TO', 'ERF.PA', 'SKYH',
        ]) {
            expect(irLinksFor(ticker, '2026-11-15')?.section.url, ticker).toMatch(/^https:\/\//);
        }
    });

    it('normaliza el ticker a mayusculas', () => {
        expect(irLinksFor('meta', '2026-10-21')?.section.url).toBe(IR_REGISTRY.META.section.url);
    });

    it('solo enlaza la pagina del evento si la fecha coincide exactamente', () => {
        const exact = irLinksFor('META', '2026-10-21');
        expect(exact?.eventPage?.period).toBe('T3 2026');
        const otherDay = irLinksFor('META', '2026-10-22');
        expect(otherDay?.eventPage).toBeNull();
        expect(otherDay?.section.url).toBe(IR_REGISTRY.META.section.url);
    });

    it('enlaza el evento RKLB del 2026-11-09 solo ese dia', () => {
        const exact = irLinksFor('RKLB', '2026-11-09');
        expect(exact?.eventPage?.period).toBe('T3 2026');
        expect(irLinksFor('RKLB', '2026-11-10')?.eventPage).toBeNull();
    });

    it('enlaza el evento ONDS del 2026-11-12 solo ese dia', () => {
        const exact = irLinksFor('ONDS', '2026-11-12');
        expect(exact?.eventPage?.url).toContain('ir.ondas.com/ir-calendar/');
        expect(irLinksFor('ONDS', '2026-11-11')?.eventPage).toBeNull();
    });

    it.each([
        ['ZETA', '2026-11-09', 'zetaglobal.com'],
        ['BWMX', '2026-10-22', 'befra.com'],
        ['POOL', '2026-10-22', 'poolcorp.com'],
        ['CB', '2026-10-20', 'investors.chubb.com'],
        ['CPT', '2026-11-05', 'camdenliving.com'],
        ['BABA', '2026-11-19', 'alibabagroup.com'],
        ['UBER', '2026-11-04', 'investor.uber.com'],
    ])('el evento T3 2026 de %s enlaza solo en su dia exacto', (ticker, date, host) => {
        const exact = irLinksFor(ticker, date);
        expect(exact?.eventPage?.period).toBe('T3 2026');
        expect(exact?.eventPage?.url).toContain(host);
        expect(irLinksFor(ticker, '2026-12-31')?.eventPage).toBeNull();
    });

    it('el evento ASTS del 2026-11-09 enlaza su webcast solo ese dia', () => {
        const exact = irLinksFor('ASTS', '2026-11-09');
        expect(exact?.eventPage?.period).toBe('T3 2026');
        expect(exact?.eventPage?.assets.map((a) => a.kind)).toEqual(['webcast', 'grabacion']);
        expect(irLinksFor('ASTS', '2026-11-10')?.eventPage).toBeNull();
    });

    it('una entrada sin eventos devuelve seccion y eventPage null', () => {
        const links = irLinksFor('KRKNF', '2026-10-22');
        expect(links?.eventPage).toBeNull();
        expect(links?.section.url).toBe(IR_REGISTRY.KRKNF.section.url);
    });

    it('TSLA enlaza deck y webcast del T3 2026 solo ese dia', () => {
        const exact = irLinksFor('TSLA', '2026-10-21');
        expect(exact?.eventPage?.assets.map((a) => a.kind)).toEqual(['presentacion', 'webcast']);
        expect(irLiveAssetFor('TSLA', '2026-10-21')?.asset.url).toBe('https://ir.tesla.com/webcast-2026-10-21');
        expect(irLinksFor('TSLA', '2026-10-22')?.eventPage).toBeNull();
    });

    it('KKR enlaza la transcripcion del T3 2026 solo ese dia', () => {
        const exact = irLinksFor('KKR', '2026-11-09');
        expect(exact?.eventPage?.assets.map((a) => a.kind)).toEqual(['transcripcion']);
        expect(irLinksFor('KKR', '2026-11-10')?.eventPage).toBeNull();
    });

    it.each([
        ['AMZN', '2026-10-29', ['grabacion']],
        ['REXR', '2026-10-22', ['presentacion', 'webcast', 'grabacion']],
        ['AMRZ', '2026-10-28', ['transcripcion']],
        ['FRPH', '2026-11-04', ['webcast', 'grabacion', 'presentacion']],
        ['GCC.MX', '2026-10-27', ['presentacion', 'transcripcion']],
    ])('los materiales del T3 2026 de %s enlazan solo en su dia exacto', (ticker, date, kinds) => {
        const exact = irLinksFor(ticker, date);
        expect(exact?.eventPage?.period, ticker).toBe('T3 2026');
        expect(exact?.eventPage?.assets.map((a) => a.kind), ticker).toEqual(kinds);
        expect(irLinksFor(ticker, '2026-12-31')?.eventPage, ticker).toBeNull();
    });

    it.each([
        ['SCHW', '2026-10-15', 'aboutschwab.com'],
        ['SPGI', '2026-10-27', 'spglobal.com'],
        ['GFL', '2026-10-28', 'gflenv.com'],
        ['JOE', '2026-10-28', 'ir.joe.com'],
        ['CSL', '2026-10-28', 'carlisle.com'],
        ['BR', '2026-11-03', 'broadridge-ir.com'],
        ['ALX', '2026-11-02', 'alx-inc.com'],
        ['CNQ.TO', '2026-11-05', 'cnrl.com'],
        ['FFH.TO', '2026-11-03', 'fairfax.ca'],
        ['WOSG.L', '2026-11-10', 'thewosgroupplc.com'],
        ['MICC.AS', '2026-10-29', 'magnumicecream.com'],
        ['SFC.TO', '2026-11-11', 'sagicor.com'],
        ['ERF.PA', '2026-11-05', 'eurazeo-aws.com'],
        ['CGEO.L', '2026-10-28', 'georgiacapital.ge'],
    ])('el evento de %s enlaza solo en su dia exacto', (ticker, date, host) => {
        const exact = irLinksFor(ticker, date);
        expect(exact?.eventPage?.url, ticker).toContain(host);
        expect(irLinksFor(ticker, '2026-12-31')?.eventPage, ticker).toBeNull();
    });

    it('los assets del evento llegan con su tipo', () => {
        const links = irLinksFor('BN', '2026-08-13');
        expect(links?.eventPage?.assets.map((a) => a.kind)).toEqual(['grabacion', 'transcripcion']);
    });

    it.each([
        ['MICC.AS', '2026-10-29', ['presentacion', 'webcast', 'transcripcion']],
        ['SFC.TO', '2026-11-11', ['presentacion', 'grabacion']],
        ['WOSG.L', '2026-11-10', ['webcast']],
        ['CGEO.L', '2026-10-28', ['presentacion']],
    ])('los materiales verificados el 2026-11-18 de %s enlazan solo en su dia exacto', (ticker, date, kinds) => {
        const exact = irLinksFor(ticker, date);
        expect(exact?.eventPage?.assets.map((a) => a.kind), ticker).toEqual(kinds);
        expect(irLinksFor(ticker, '2026-12-31')?.eventPage, ticker).toBeNull();
    });

    it('cubre las posiciones y watchlist registradas el 2026-11-18', () => {
        // Guard anti-regresion: NVDA y los 4X DCA sin entrada propia (CHTR, HIMS, NAUT, NFLX, RXRX) + AMD.
        for (const ticker of ['NVDA', 'CHTR', 'HIMS', 'NAUT', 'NFLX', 'RXRX', 'AMD']) {
            expect(irLinksFor(ticker, '2026-11-18')?.section.url, ticker).toMatch(/^https:\/\//);
        }
    });

    it('BN enlaza presentacion, webcast y (con caducidad) grabacion del T3 2026 solo ese dia', () => {
        const exact = irLinksFor('BN', '2026-11-12', '2026-12-07');
        expect(exact?.eventPage?.assets.map((a) => a.kind)).toEqual(['presentacion', 'webcast', 'grabacion']);
        expect(irLinksFor('BN', '2026-11-12', '2027-02-10')?.eventPage?.assets.map((a) => a.kind)).toEqual(['presentacion', 'webcast']);
        expect(irLiveAssetFor('BN', '2026-11-12')?.asset.url).toContain('edge.media-server.com');
        expect(irLinksFor('BN', '2026-11-13')?.eventPage).toBeNull();
    });

    it('cubre los 11 tickers BME de la watchlist con seccion IR oficial', () => {
        // Guard anti-regresion: BME anadidos a la watchlist el 2026-10-28.
        for (const ticker of ['SAN.MC', 'IBE.MC', 'AENA.MC', 'ENG.MC', 'RED.MC', 'GEST.MC', 'PRM.MC', 'VIS.MC', 'VID.MC', 'EBRO.MC', 'IBG.MC']) {
            expect(irLinksFor(ticker, '2026-11-18')?.section.url, ticker).toMatch(/^https:\/\//);
        }
    });

    it('ONDS enlaza presentacion y webcast del T3 2026 solo ese dia', () => {
        const exact = irLinksFor('ONDS', '2026-11-12');
        expect(exact?.eventPage?.assets.map((a) => a.kind)).toEqual(['presentacion', 'webcast', 'grabacion']);
        expect(irLinksFor('ONDS', '2026-11-13')?.eventPage).toBeNull();
    });

    it('NVDA enlaza presentacion y webcast del T3 fiscal 2027 solo ese dia', () => {
        const exact = irLinksFor('NVDA', '2026-11-17');
        expect(exact?.eventPage?.period).toBe('T3 fiscal 2027');
        expect(exact?.eventPage?.assets.map((a) => a.kind)).toEqual(['presentacion', 'webcast', 'transcripcion']);
        expect(irLiveAssetFor('NVDA', '2026-11-17')?.asset.url).toContain('q4inc.com');
        expect(irLinksFor('NVDA', '2026-11-18')?.eventPage).toBeNull();
    });

    it('META T3 2026 y NVDA T3 FY27 enlazan transcripciones oficiales leidas el 2026-12-08', () => {
        const meta = IR_REGISTRY.META.events.find((e) => e.date === '2026-10-21');
        const transcripts = (meta?.assets ?? []).filter((a) => a.kind === 'transcripcion');
        expect(transcripts.map((a) => a.url)).toEqual([
            'https://s21.q4cdn.com/399680738/files/content_files/META-Q3-2026-Earnings-Call-Transcript.pdf',
            'https://s21.q4cdn.com/399680738/files/content_files/META-Q3-2026-Follow-Up-Call-Transcript.pdf',
        ]);
        expect(transcripts.every((a) => a.source === meta?.url)).toBe(true);
        const nvda = IR_REGISTRY.NVDA.events.find((e) => e.date === '2026-11-17');
        expect((nvda?.assets ?? []).filter((a) => a.kind === 'transcripcion').map((a) => a.url)).toEqual([
            'https://s201.q4cdn.com/141608511/files/content_files/NVDA-3Q27-Earnings-Transcript.pdf',
        ]);
    });

    it('FRPH T3 2026: grabacion citada en el aviso oficial del 22-oct, caduca el 2027-11-05 (exclusivo)', () => {
        const ev = IR_REGISTRY.FRPH.events.find((e) => e.date === '2026-11-04');
        const rec = (ev?.assets ?? []).filter((a) => a.kind === 'grabacion');
        expect(rec).toEqual([{
            kind: 'grabacion',
            url: 'https://www.webcaster5.com/Webcast/Page/3158/54642',
            source: 'https://www.accessnewswire.com/newsroom/en/real-estate/frp-holdings-inc.-announces-release-date-for-its-2026-third-quarter-earnings-and-detail-1239780',
            expires: '2027-11-05',
        }]);
        const kinds = (today: string) => irLatestPastEventFor('FRPH', today)?.event.assets?.map((a) => a.kind);
        expect(kinds('2026-12-08')).toContain('grabacion');
        expect(kinds('2027-11-04')).toContain('grabacion');
        expect(kinds('2027-11-05')).not.toContain('grabacion');
    });

    it('WOSG.L enlaza el evento oficial del 2026-12-10 solo ese dia', () => {
        expect(irLinksFor('WOSG.L', '2026-12-10')?.eventPage?.url).toContain('thewosgroupplc.com');
        expect(irLinksFor('WOSG.L', '2026-12-09')?.eventPage).toBeNull();
        expect(irLinksFor('WOSG.L', '2026-12-11')?.eventPage).toBeNull();
    });

    it('KRKNF lleva el webcast oficial anunciado para el 2026-11-24', () => {
        // Regresion 2026-11-18: posicion de cartera sin evento registrado para su T3 2026.
        const live = irLiveAssetFor('KRKNF', '2026-11-24');
        expect(live?.asset.kind).toBe('webcast');
        expect(live?.asset.url).toContain('choruscall.com');
        expect(irLiveAssetFor('KRKNF', '2026-11-25')).toBeNull();
    });

    it('SKYH enlaza su evento y webcast del T3 2026 solo ese dia', () => {
        const exact = irLinksFor('SKYH', '2026-11-10');
        expect(exact?.eventPage?.period).toBe('T3 2026');
        expect(exact?.eventPage?.assets.map((a) => a.kind)).toEqual(['webcast', 'grabacion']);
        expect(irLinksFor('SKYH', '2026-11-11')?.eventPage).toBeNull();
    });

    it('NFLX enlaza la pagina oficial del evento del T3 2026 solo ese dia', () => {
        // Regresion 2026-12-10: NFLX tenia seccion pero ningun evento fechado.
        const exact = irLinksFor('NFLX', '2026-10-20');
        expect(exact?.eventPage?.period).toBe('T3 2026');
        expect(exact?.eventPage?.url).toContain('Netflix-Third-Quarter-2026-Earnings-Interview');
        expect(irLinksFor('NFLX', '2026-10-21')?.eventPage).toBeNull();
    });

    it('UBER enlaza la pagina oficial del evento (webcast, nota, prepared remarks, transcripcion)', () => {
        const exact = irLinksFor('UBER', '2026-11-04');
        expect(exact?.eventPage?.url).toBe('https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q3-2026-Earnings-Conference-Call/default.aspx');
    });

    it('BABA lleva el directo oficial anunciado para el 2026-11-19', () => {
        // Regresion 2026-11-18: el evento existia sin assets, asi que ni el chip
        // "Ver directo oficial" ni el aviso del dia llevaban el enlace.
        const live = irLiveAssetFor('BABA', '2026-11-19');
        expect(live?.asset.kind).toBe('webcast');
        // 2026-12-10: la pagina oficial de resultados enlaza el webcast concreto del trimestre
        // (media-server); antes se enlazaba la pagina general /en/ir/earnings.
        expect(live?.asset.url).toBe('https://edge.media-server.com/mmc/p/uaadh2wu');
        expect(irLiveAssetFor('BABA', '2026-11-20')).toBeNull();
    });

    it('irLatestPastEventFor: el evento mas reciente con fecha <= hoy, el dia del evento incluido', () => {
        expect(irLatestPastEventFor('BN', '2026-12-07')?.event.date).toBe('2026-11-12');
        expect(irLatestPastEventFor('BN', '2026-11-12')?.event.date).toBe('2026-11-12');
        expect(irLatestPastEventFor('BN', '2026-11-11')?.event.date).toBe('2026-08-13');
        expect(irLatestPastEventFor('BN', '2026-08-13')?.event.date).toBe('2026-08-13');
    });

    it('irLatestPastEventFor: sin evento pasado o sin entrada es null, nunca se infiere', () => {
        expect(irLatestPastEventFor('BN', '2026-08-12')).toBeNull();
        expect(irLatestPastEventFor('NO_EXISTE', '2026-12-07')).toBeNull();
        expect(irLatestPastEventFor('bn', '2026-12-07')?.event.period).toBe(IR_REGISTRY.BN.events[0].period);
    });

    it('irLatestPastEventFor: no depende del orden del array del registro', () => {
        for (const [ticker, entry] of Object.entries(IR_REGISTRY)) {
            const dates = entry.events.map((e) => e.date);
            const max = [...dates].sort().at(-1) as string;
            expect(irLatestPastEventFor(ticker, '2099-01-01')?.event.date, ticker).toBe(max);
        }
    });
});

describe('caducidad de assets (campo expires)', () => {
    const base: IrAsset = { kind: 'grabacion', url: 'https://x.test/r', source: 'https://x.test/s' };
    it('sin expires: vigente; con expires: vigente hasta el dia anterior, caducado ese dia (exclusivo)', () => {
        expect(isAssetActive(base, '2099-01-01')).toBe(true);
        expect(isAssetActive({ ...base, expires: '2027-02-10' }, '2027-02-09')).toBe(true);
        expect(isAssetActive({ ...base, expires: '2027-02-10' }, '2027-02-10')).toBe(false);
        expect(isAssetActive({ ...base, expires: '2027-02-10' }, '2027-02-11')).toBe(false);
    });
    it('expires mal formado: caducado (fail-closed)', () => {
        for (const bad of ['', '10/02/2027', '2027-2-10', 'mañana', '2027-02-31', '2027-13-01', '2027-00-10', '2027-02-00', '2027-02-29', '2100-02-29', '2027-04-31']) {
            expect(isAssetActive({ ...base, expires: bad }, '2026-01-01'), bad).toBe(false);
        }
    });
    it('expires imposible no es vigente ni siquiera lejos de su fecha (31 feb, mes 13, 29 feb no bisiesto)', () => {
        for (const bad of ['2027-02-31', '2027-13-01', '2027-02-29']) {
            expect(isAssetActive({ ...base, expires: bad }, '2027-01-01'), bad).toBe(false);
            expect(isAssetActive({ ...base, expires: bad }, '2000-01-01'), bad).toBe(false);
        }
    });
    it('isRealIsoDay: fechas reales si, bisiestos incluidos', () => {
        for (const ok of ['2028-02-29', '2000-02-29', '2027-02-28', '2026-12-31', '2027-01-01']) expect(isRealIsoDay(ok), ok).toBe(true);
        for (const bad of ['2027-02-29', '1900-02-29', '2027-06-31', '2027-1-01', '2027-01-1', ' 2027-01-01', '2027-01-01 ', '0050-01-01']) expect(isRealIsoDay(bad), bad).toBe(false);
    });
    it('isoDayOf usa el dia local con ceros a la izquierda', () => {
        expect(isoDayOf(new Date(2027, 0, 5, 23, 59))).toBe('2027-01-05');
        expect(isoDayOf(new Date(2026, 11, 31, 0, 0))).toBe('2026-12-31');
    });
    it('BN T3 2026: la grabacion (replay del webcast, 90 dias) se muestra hasta 2027-02-09 y se retira el 2027-02-10', () => {
        const kinds = (today: string) => irLinksFor('BN', '2026-11-12', today)?.eventPage?.assets.map((a) => a.kind) ?? [];
        expect(kinds('2026-12-07')).toContain('grabacion');
        expect(kinds('2027-02-09')).toContain('grabacion');
        expect(kinds('2027-02-10')).not.toContain('grabacion');
        expect(kinds('2027-02-10')).toContain('webcast');
        const rec = irLinksFor('BN', '2026-11-12', '2026-12-07')?.eventPage?.assets.find((a) => a.kind === 'grabacion');
        expect(rec?.url).toBe(irLinksFor('BN', '2026-11-12', '2026-12-07')?.eventPage?.assets.find((a) => a.kind === 'webcast')?.url);
        expect(rec?.source).toBe('https://bn.brookfield.com/events/bn-q3-2026-conference-call-webcast');
    });
    it('irLiveAssetFor respeta la caducidad de un directo caducado', () => {
        expect(irLiveAssetFor('BN', '2026-11-12', '2026-12-07')?.asset.kind).toBe('webcast');
    });
    it('todo expires del registro es ISO y posterior a la fecha de su evento', () => {
        for (const [ticker, entry] of Object.entries(IR_REGISTRY)) {
            for (const ev of entry.events) {
                for (const a of ev.assets ?? []) {
                    if (a.expires === undefined) continue;
                    expect(a.expires, ticker).toMatch(ISO_DATE);
                    expect(a.expires > ev.date, `${ticker} ${ev.date}`).toBe(true);
                }
            }
        }
    });
});

describe('ERF.PA 9M 2026', () => {
    it('enlaza el PDF vigente del trading update del 2026-11-05 (la URL antigua dio 404) y no la antigua', () => {
        const links = irLinksFor('ERF.PA', '2026-11-05');
        expect(links?.eventPage?.url).toBe('https://media.corporate.eurazeo-aws.com/Q3_2026_eurazeo_press_release_285fd952f6.pdf');
        expect(links?.eventPage?.period).toBe('9M 2026');
        expect(JSON.stringify(IR_REGISTRY['ERF.PA'])).not.toContain('eurazeo.com/sites/default/files/2026-11');
        expect(links?.verifiedOn).toBe('2026-12-10');
        expect(irLinksFor('ERF.PA', '2026-11-06')?.eventPage).toBeNull();
    });
});

describe('call: hora de la llamada declarada por la fuente oficial', () => {
    const calls = Object.entries(IR_REGISTRY).flatMap(([ticker, entry]) =>
        entry.events.flatMap((ev) => (ev.call ? [{ ticker, event: ev.date, call: ev.call }] : [])),
    );
    const mk = (over: Partial<IrCall>): IrCall => ({ date: '2026-08-10', time: '17:00', tz: 'America/New_York', quote: 'q', source: 'https://x.test', ...over });

    it('hay 20 llamadas con hora declarada (la hora de publicacion no vale como hora de llamada)', () => {
        expect(calls).toHaveLength(20);
        expect(calls.map((c) => c.ticker).sort()).toEqual(['AMRZ', 'ASTS', 'ASTS', 'BN', 'BN', 'BR', 'BWMX', 'CB', 'CPT', 'FFH.TO', 'FRPH', 'JOE', 'KKR', 'KRKNF', 'ONDS', 'POOL', 'REXR', 'RKLB', 'SPGI', 'UBER']);
    });
    it('cada call es valida: instante resoluble, fuente https y cita que contiene la hora y el dia', () => {
        for (const { ticker, event, call } of calls) {
            const id = `${ticker} ${event}`;
            expect(callInstantUtc(call), id).not.toBeNull();
            expect(call.source, id).toMatch(/^https:\/\//);
            const quote = call.quote;
            const [hh, mm] = call.time.split(':').map(Number);
            // Cita con varias horas (p. ej. "5:00 AM (PT) / 8:00 AM (ET)"): vale la que va pegada a
            // ET/Eastern; con una sola hora, esa. La hora de call.time es siempre la de call.tz.
            const m12all = [...quote.matchAll(/(\d{1,2})(?::(\d{2}))?\s?([ap])\.?m/gi)].map((m) => ({
                h: (Number(m[1]) % 12) + (m[3].toLowerCase() === 'p' ? 12 : 0),
                m: Number(m[2] ?? 0),
                tail: quote.slice(m.index + m[0].length, m.index + m[0].length + 14),
            }));
            const et = m12all.filter((c) => /\b(ET|Eastern)\b/.test(c.tail));
            const m12 = et.length > 0 ? et[0] : m12all[0];
            const m24 = /\b([01]\d|2[0-3]):([0-5]\d)\b/.exec(quote);
            const quoted = m12
                ? { h: m12.h, m: m12.m }
                : m24 ? { h: Number(m24[1]), m: Number(m24[2]) } : null;
            expect(quoted, `${id}: hora en la cita`).toEqual({ h: hh, m: mm });
            const day = Number(call.date.slice(8));
            expect(new RegExp(`\\b0?${day}\\b`).test(quote), `${id}: dia ${day} en la cita`).toBe(true);
            expect(/\b(ET|EST|EDT|Eastern|Central|CT|CST|CDT)\b/.test(quote), `${id}: zona en la cita`).toBe(true);
            // La cita dice Central (o CT/CST/CDT): la zona es America/Chicago; si no, America/New_York.
            expect(/\b(Central|CT|CST|CDT)\b/.test(quote) ? call.tz === 'America/Chicago' : call.tz === 'America/New_York', id).toBe(true);
        }
    });
    it('cita con dos zonas (PT/ET): se lee la pata ET, que es la de call.tz', () => {
        const uber = calls.find((c) => c.ticker === 'UBER')!;
        expect(uber.call.tz).toBe('America/New_York');
        expect(uber.call.time).toBe('08:00');
        expect(uber.call.quote).toContain('5:00 AM (PT) / 8:00 AM (ET)');
        expect(callInstantUtc(uber.call)).toBe('2026-11-04T13:00:00.000Z');
    });
    it('DST: ASTS 10-ago es EDT (21:00Z) y 9-nov es EST (22:00Z); REXR 23-oct EDT; AMRZ 29-oct CDT', () => {
        const at = (t: string, d: string) => callInstantUtc(calls.find((c) => c.ticker === t && c.call.date === d)!.call);
        expect(at('ASTS', '2026-08-10')).toBe('2026-08-10T21:00:00.000Z');
        expect(at('ASTS', '2026-11-09')).toBe('2026-11-09T22:00:00.000Z');
        expect(at('REXR', '2026-10-23')).toBe('2026-10-23T15:00:00.000Z');
        expect(at('AMRZ', '2026-10-29')).toBe('2026-10-29T12:30:00.000Z');
        expect(at('FFH.TO', '2026-11-04')).toBe('2026-11-04T13:30:00.000Z');
        expect(at('FRPH', '2026-11-05')).toBe('2026-11-05T14:00:00.000Z');
    });
    it('la fecha del evento (clave de emparejamiento) no se toca: REXR 22-oct con llamada el 23, AMRZ 28 con llamada el 29, FFH.TO 3-nov con llamada el 4', () => {
        expect(irLinksFor('REXR', '2026-10-22')?.eventPage).not.toBeNull();
        expect(irLinksFor('REXR', '2026-10-23')?.eventPage).toBeNull();
        expect(calls.find((c) => c.ticker === 'AMRZ')).toMatchObject({ event: '2026-10-28', call: { date: '2026-10-29' } });
        expect(calls.find((c) => c.ticker === 'FFH.TO')).toMatchObject({ event: '2026-11-03', call: { date: '2026-11-04' } });
    });
    it('medianoche local: 00:30 en Nueva York (EDT) es 04:30Z y 00:00 en Madrid (CEST) es 22:00Z del dia anterior', () => {
        expect(callInstantUtc(mk({ time: '00:30' }))).toBe('2026-08-10T04:30:00.000Z');
        expect(callInstantUtc(mk({ time: '00:00', tz: 'Europe/Madrid' }))).toBe('2026-08-09T22:00:00.000Z');
    });
    it('fail-closed: fecha imposible, hora mal formada, zona inexistente, hora de salto de DST o ambigua', () => {
        expect(callInstantUtc(mk({ date: '2026-02-31' }))).toBeNull();
        expect(callInstantUtc(mk({ date: '2027-02-29' }))).toBeNull();
        for (const time of ['24:00', '9:30', '17:60', '1700', '']) expect(callInstantUtc(mk({ time })), time).toBeNull();
        expect(callInstantUtc(mk({ tz: 'Mars/Olympus' }))).toBeNull();
        expect(callInstantUtc(mk({ tz: 'EST5EDT-no' }))).toBeNull();
        expect(callInstantUtc(mk({ date: '2026-03-08', time: '02:30' }))).toBeNull(); // no existe (primavera EE. UU.)
        expect(callInstantUtc(mk({ date: '2026-11-01', time: '01:30' }))).toBeNull(); // ambigua (otono EE. UU.)
        expect(callInstantUtc(mk({ date: '2026-03-08', time: '03:30' }))).toBe('2026-03-08T07:30:00.000Z');
        expect(callInstantUtc(mk({ date: '2026-11-01', time: '02:30' }))).toBe('2026-11-01T07:30:00.000Z');
    });
});

describe('FRPH: comunicado 4-nov tras cierre, llamada 5-nov 9:00 ET (patron REXR)', () => {
    it('la clave del evento es la fecha del comunicado (la del calendario) y la llamada va en call', () => {
        expect(irLinksFor('FRPH', '2026-11-04')?.eventPage?.url).toBe('https://investors.frpdev.com/quarterly-reports');
        expect(irLinksFor('FRPH', '2026-11-05')?.eventPage).toBeNull();
        const ev = IR_REGISTRY.FRPH.events[0];
        expect(ev.date).toBe('2026-11-04');
        expect(ev.call).toMatchObject({ date: '2026-11-05', time: '09:00', tz: 'America/New_York' });
        expect(ev.call?.quote).toBe('The Company will host a conference call on Thursday, November 5, 2026, at 9:00 a.m. (ET).');
        expect(ev.call?.source).toBe('https://www.accessnewswire.com/newsroom/en/real-estate/frp-holdings-inc.-reports-fiscal-2026-third-quarter-results-1246557');
    });
});

describe('alias BME: el calendario trae IBE/SAN sin sufijo y el registro usa IBE.MC/SAN.MC', () => {
    it('con exchange BME resuelve la clave .MC (seccion y evento)', () => {
        for (const ticker of ['IBE', 'SAN', 'ibe', 'AENA', 'ENG', 'GEST', 'RED', 'VID', 'VIS']) {
            const links = irLinksFor(ticker, '2026-10-28', undefined, { exchange: 'BME' });
            expect(links?.section.url, ticker).toMatch(/^https:\/\//);
            expect(links?.section.url, ticker).toBe(irLinksFor(`${ticker.toUpperCase()}.MC`, '2026-10-28')?.section.url);
        }
    });
    it('acepta los nombres de bolsa que usa el resto del codigo para Madrid', () => {
        for (const exchange of ['BME', 'Bolsa de Madrid', 'BOLSA DE MADRID', 'MCE', 'XMAD']) {
            expect(irLinksFor('IBE', '2026-10-28', undefined, { exchange })?.section.url, exchange).toMatch(/^https:\/\//);
        }
    });
    it('literales de prod: SAN es BOLSA DE MADRID y el resto BME; insensible a mayusculas y a espacios', () => {
        const san = irLinksFor('SAN', '2026-10-28', undefined, { exchange: 'BOLSA DE MADRID' })?.section.url;
        expect(san).toBe(irLinksFor('SAN.MC', '2026-10-28')?.section.url);
        expect(san).toMatch(/^https:\/\//);
        for (const exchange of ['bolsa de madrid', ' Bolsa De Madrid ', 'bme', ' BME ']) {
            expect(irLinksFor('SAN', '2026-10-28', undefined, { exchange })?.section.url, exchange).toBe(san);
        }
        expect(irLinksFor('SAN', '2026-10-28', undefined, { exchange: 'BOLSA DE MADRID SA' })).toBeNull();
    });
    it('sin exchange BME NO se inventa: ni sin exchange, ni otra bolsa, ni exchange desconocido', () => {
        expect(irLinksFor('IBE', '2026-10-28')).toBeNull();
        for (const exchange of [undefined, null, '', 'NYSE', 'NASDAQ', 'LSE', 'UNKNOWN']) {
            expect(irLinksFor('IBE', '2026-10-28', undefined, { exchange }), String(exchange)).toBeNull();
            expect(irLiveAssetFor('IBE', '2026-10-28', undefined, { exchange }), String(exchange)).toBeNull();
        }
    });
    it('la clave exacta gana siempre y un ticker con sufijo no se re-sufija', () => {
        expect(irLinksFor('IBE.MC', '2026-10-28', undefined, { exchange: 'NYSE' })?.section.url).toMatch(/^https:\/\//);
        expect(irLinksFor('META', '2026-10-21', undefined, { exchange: 'BME' })?.eventPage?.url).toContain('atmeta.com');
        expect(irLinksFor('CGEO.L', '2026-10-28', undefined, { exchange: 'BME' })).not.toBeNull();
        expect(irLinksFor('ZZZZ', '2026-10-28', undefined, { exchange: 'BME' })).toBeNull();
    });
    it('solo se aliasan claves BME del registro: un ticker base cuya clave .MC no existe da null', () => {
        expect(irLinksFor('ITX', '2026-10-28', undefined, { exchange: 'BME' })).toBeNull();
    });
});
