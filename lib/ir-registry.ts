/**
 * Registro de enlaces oficiales de relacion con inversores (IR), verificado a mano contra la web
 * publica de cada empresa. Solo enlaces, nunca contenido copiado.
 *
 * - `events`: pagina concreta de un evento de resultados, con su fecha. Solo se muestra si la
 *   fecha del evento del calendario coincide EXACTAMENTE; si no coincide no se enlaza (se
 *   conserva la discrepancia en vez de adivinar).
 * - `section`: pagina oficial de eventos/resultados del emisor (enlace general, no de un evento).
 * - `verifiedOn`: dia en que se abrio y se comprobo la URL. Frescura visible en el tooltip.
 * Cobertura: solo los emisores listados; el resto no muestra enlace IR (ausencia, no "no disponible").
 * Los enlaces de directo, grabacion y transcripcion viven en esas paginas cuando la empresa los
 * publica; este registro no los extrae ni los promete.
 */

/** Tipo de material enlazado. Cuatro cosas distintas: no se mezclan ni se infieren unas de otras. */
export type IrAssetKind = 'presentacion' | 'webcast' | 'directo' | 'grabacion' | 'transcripcion';
/** Enlace directo verificado a un archivo del evento; `source` es la pagina oficial donde se anuncia. */
export type IrAsset = {
    kind: IrAssetKind;
    url: string;
    source: string;
    /** AAAA-MM-DD, EXCLUSIVO: desde ese dia el enlace deja de mostrarse. Solo para materiales que la propia
     *  fuente declara con caducidad (p. ej. replay disponible N dias). Sin campo = sin caducidad conocida. */
    expires?: string;
};

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** Dia local AAAA-MM-DD de ``now`` (los cortes de caducidad son fechas de calendario, no instantes). */
export function isoDayOf(now: Date): string {
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
}

/** AAAA-MM-DD que es un dia REAL del calendario (round-trip por UTC: rechaza 2027-02-31, 2027-13-01, 29-feb no bisiesto). */
export function isRealIsoDay(value: string): boolean {
    if (!ISO_DAY.test(value)) return false;
    const [y, m, d] = value.split('-').map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

/** Vigente: sin ``expires`` o con ``expires`` posterior a ``today``. Un ``expires`` mal formado cuenta como
 *  caducado (fail-closed: nunca se enlaza algo cuya caducidad no se puede leer). */
export function isAssetActive(asset: IrAsset, today: string): boolean {
    if (asset.expires === undefined) return true;
    if (!isRealIsoDay(asset.expires)) return false;
    return today < asset.expires;
}
/** Clave i18n de la etiqueta de la seccion (calendar.earnings.irLabels.*): el texto vive en lib/i18n/messages. */
export type IrSectionLabelKey =
    | 'investorEvents'
    | 'quarterlyResults'
    | 'documentsAndEvents'
    | 'eventsAndPresentations'
    | 'resultsAndReports'
    | 'pressReleases'
    | 'investorRelations';
/** Hora de la LLAMADA/webcast declarada por una fuente oficial, con texto verificable. Opcional: sin campo = no declarada
 *  (o no verificada). `date` es la fecha de la llamada y puede diferir de la del evento (la clave `date` del evento es la del
 *  calendario/comunicado: es por la que se empareja). `time` es hora local de pared en `tz` (IANA): el DST lo resuelve la zona. */
export type IrCall = {
    date: string;
    time: string;
    tz: string;
    /** Texto literal de la fuente donde se lee la fecha/hora/zona. */
    quote: string;
    /** Pagina oficial (https) donde esta ese texto. */
    source: string;
};
export type IrEventPage = { date: string; period: string; url: string; assets?: IrAsset[]; call?: IrCall };
/** AAAA-MM-DD que es un dia REAL del calendario (round-trip por UTC). */
function isRealDay(value: string): boolean {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const [y, m, d] = value.split('-').map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

/** Desfase (ms) de ``tz`` respecto a UTC en el instante ``utcMs``; null si la zona no existe. */
function tzOffsetMs(utcMs: number, tz: string): number | null {
    try {
        const parts = new Intl.DateTimeFormat('en-US', {
            timeZone: tz, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', second: '2-digit',
        }).formatToParts(new Date(utcMs));
        const g = (t: string) => Number(parts.find((p) => p.type === t)?.value);
        return Date.UTC(g('year'), g('month') - 1, g('day'), g('hour'), g('minute'), g('second')) - Math.floor(utcMs / 1000) * 1000;
    } catch {
        return null;
    }
}

/** Instante UTC (ISO) de una llamada, resolviendo el DST de ``tz``; null (fail-closed) si fecha, hora o zona no son validas
 *  o si la hora de pared no existe/es ambigua ese dia (salto de DST). */
export function callInstantUtc(call: IrCall): string | null {
    if (!isRealDay(call.date) || !/^([01]\d|2[0-3]):[0-5]\d$/.test(call.time)) return null;
    const [y, m, d] = call.date.split('-').map(Number);
    const [hh, mm] = call.time.split(':').map(Number);
    const wall = Date.UTC(y, m - 1, d, hh, mm);
    // Desfases posibles en la ventana de +-1 dia (cubre cualquier salto de DST): cada uno da un instante candidato, y solo vale
    // si en ese instante la zona vuelve a marcar exactamente esa hora de pared. Exactamente 1 valido: ni inexistente ni ambigua.
    const offsets = new Set<number>();
    for (const delta of [-86_400_000, 0, 86_400_000]) {
        const o = tzOffsetMs(wall + delta, call.tz);
        if (o === null) return null;
        offsets.add(o);
    }
    const valid = [...offsets].map((o) => wall - o).filter((inst) => tzOffsetMs(inst, call.tz) === wall - inst);
    return valid.length === 1 ? new Date(valid[0]).toISOString() : null;
}

export type IrEntry = {
    name: string;
    section: { url: string; labelKey: IrSectionLabelKey };
    events: IrEventPage[];
    verifiedOn: string;
};

export const IR_REGISTRY: Record<string, IrEntry> = {
    META: {
        name: 'Meta Platforms',
        section: { url: 'https://investor.atmeta.com/investor-events/', labelKey: 'investorEvents' },
        events: [
            {
                date: '2026-10-21',
                period: 'T3 2026',
                url: 'https://investor.atmeta.com/investor-events/event-details/2026/Q3-2026-Earnings-Call/default.aspx',
                assets: [
                    { kind: 'webcast', url: 'https://events.q4inc.com/attendee/132342320', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q3-2026-Earnings-Call/default.aspx' },
                    { kind: 'presentacion', url: 'https://s21.q4cdn.com/399680738/files/content_files/Earnings-Presentation-Q3-2026.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q3-2026-Earnings-Call/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s21.q4cdn.com/399680738/files/content_files/META-Q3-2026-Earnings-Call-Transcript.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q3-2026-Earnings-Call/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s21.q4cdn.com/399680738/files/content_files/META-Q3-2026-Follow-Up-Call-Transcript.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q3-2026-Earnings-Call/default.aspx' },
                ],
            },
            {
                date: '2026-07-29',
                period: 'T2 2026',
                url: 'https://investor.atmeta.com/investor-events/event-details/2026/Q2-2026-Earnings-Call/default.aspx',
                // La pagina del evento declara Presentation, Earnings Call Transcript y Follow Up
                // Call Transcript. URLs verificadas por contenido el 2026-12-10: la transcripcion
                // abre con "Second Quarter 2026 Results Conference Call July 29th, 2026", la
                // presentacion con "Meta Earnings Presentation Q2 2026" y el follow up con
                // "Second Quarter 2026 Results Follow Up Call July 29th, 2026".
                assets: [
                    { kind: 'presentacion', url: 'https://s21.q4cdn.com/399680738/files/doc_financials/2026/q2/Earnings-Presentation-Q2-2026.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q2-2026-Earnings-Call/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s21.q4cdn.com/399680738/files/doc_financials/2026/q2/META-Q2-2026-Earnings-Call-Transcript.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q2-2026-Earnings-Call/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s21.q4cdn.com/399680738/files/doc_financials/2026/q2/META-Q2-2026-Follow-Up-Call-Transcript.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q2-2026-Earnings-Call/default.aspx' },
                ],
            },
            {
                date: '2026-04-29',
                period: 'T1 2026',
                url: 'https://investor.atmeta.com/investor-events/event-details/2026/Q1-2026-Earnings-Call/default.aspx',
                assets: [
                    { kind: 'presentacion', url: 'https://s21.q4cdn.com/399680738/files/doc_financials/2026/q1/Earnings-Presentation-Q1-2026.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q1-2026-Earnings-Call/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s21.q4cdn.com/399680738/files/doc_financials/2026/q1/META-Q1-2026-Earnings-Call-Transcript.pdf', source: 'https://investor.atmeta.com/investor-events/event-details/2026/Q1-2026-Earnings-Call/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    BN: {
        name: 'Brookfield Corporation',
        section: { url: 'https://bn.brookfield.com/reports-filings/quarterly-results', labelKey: 'quarterlyResults' },
        events: [
            {
                date: '2026-11-12',
                period: 'T3 2026',
                url: 'https://bn.brookfield.com/events/bn-q3-2026-conference-call-webcast',
                call: { date: '2026-11-12', time: '10:00', tz: 'America/New_York', quote: 'Brookfield Corporation will host its third quarter 2026 conference call and webcast on Thursday, November 12, 2026, at 10:00 a.m. (ET).', source: 'https://bn.brookfield.com/events/bn-q3-2026-conference-call-webcast' },
                assets: [
                    { kind: 'presentacion', url: 'https://bn.brookfield.com/sites/brookfield-bn-v2/files/Brookfield-BN-IR-V2/2026/Q3/2026-q3-bn-supplemental.pdf', source: 'https://bn.brookfield.com/events/bn-q3-2026-conference-call-webcast' },
                    { kind: 'webcast', url: 'https://edge.media-server.com/mmc/p/a5qsvhzs', source: 'https://bn.brookfield.com/events-news/events-financial-calendar' },
                    // La pagina del evento dice: "Replay of the event is available on the above webcast link for 90 days."
                    // Leido el 2026-12-07. Caducidad = fecha del evento + 90 dias (2027-02-10, exclusivo): la pagina no
                    // dice desde cuando cuentan los 90 dias, asi que es una estimacion; se retira ese dia.
                    { kind: 'grabacion', url: 'https://edge.media-server.com/mmc/p/a5qsvhzs', source: 'https://bn.brookfield.com/events/bn-q3-2026-conference-call-webcast', expires: '2027-02-10' },
                ],
            },
            {
                date: '2026-08-13',
                period: 'T2 2026',
                url: 'https://bn.brookfield.com/events/bn-q2-2026-conference-call-webcast',
                call: { date: '2026-08-13', time: '10:00', tz: 'America/New_York', quote: 'Brookfield Corporation will host its second quarter 2026 conference call and webcast on Thursday, August 13, 2026 at 10:00am (ET).', source: 'https://bn.brookfield.com/events/bn-q2-2026-conference-call-webcast' },
                assets: [
                    { kind: 'grabacion', url: 'https://bn.brookfield.com/sites/brookfield-bn-v2/files/Brookfield-BN-IR-V2/2026/Q2/brookfield-corporation-2026-q2-conference-call-and-webcast.mp3', source: 'https://bn.brookfield.com/events/bn-q2-2026-conference-call-webcast' },
                    { kind: 'transcripcion', url: 'https://bn.brookfield.com/sites/brookfield-bn-v2/files/Brookfield-BN-IR-V2/2026/Q2/BN%20Q2-2026-transcript.pdf', source: 'https://bn.brookfield.com/events/bn-q2-2026-conference-call-webcast' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    TSLA: {
        name: 'Tesla',
        section: { url: 'https://ir.tesla.com/', labelKey: 'documentsAndEvents' },
        events: [
            // Tesla no tiene pagina por evento: la tabla de ir.tesla.com enlaza deck y webcast del trimestre.
            {
                date: '2026-10-21',
                period: 'T3 2026',
                url: 'https://ir.tesla.com/',
                assets: [
                    { kind: 'presentacion', url: 'https://assets-ir.tesla.com/tesla-contents/IR/TSLA-Q3-2026-Update.pdf', source: 'https://ir.tesla.com/' },
                    { kind: 'webcast', url: 'https://ir.tesla.com/webcast-2026-10-21', source: 'https://ir.tesla.com/' },
                ],
            },
            {
                // Verificado el 2026-12-15: deck oficial abierto (portada "Q2 2026 Update") y
                // pagina oficial del evento fechada (titulo "Tesla, Inc. Q2 2026 Financial
                // Results and Q&A Webcast"), que confirma la fecha 2026-07-22. Esa pagina ES la
                // pagina oficial del evento y se enlaza como tal. Sin chip de webcast: la
                // reproduccion del video embebido no se ha podido certificar de forma independiente.
                date: '2026-07-22',
                period: 'T2 2026',
                url: 'https://ir.tesla.com/webcast-2026-07-22',
                assets: [
                    { kind: 'presentacion', url: 'https://assets-ir.tesla.com/tesla-contents/IR/TSLA-Q2-2026-Update.pdf', source: 'https://ir.tesla.com/' },
                ],
            },
        ],
        // Pagina de webcast del T3 reverificada el 2026-12-10 por contenido renderizado
        // (curl recibe 403): titulo "Tesla, Inc. Q3 2026 Financial Results and Q&A Webcast".
        // Deck corroborado ademas por el snapshot de web.archive.org (20261128075347) del PDF
        // oficial: 6,7 MB, %PDF, portada "Q3 2026 Update".
        verifiedOn: '2026-12-10',
    },
    ASTS: {
        name: 'AST SpaceMobile',
        section: { url: 'https://investors.ast-science.com/', labelKey: 'quarterlyResults' },
        events: [
            // La web de ASTS no tiene pagina por evento: se enlaza la pagina oficial
            // de eventos, donde figura la convocatoria con su fecha y su webcast.
            {
                date: '2026-11-09',
                period: 'T3 2026',
                url: 'https://investors.ast-science.com/events',
                call: { date: '2026-11-09', time: '17:00', tz: 'America/New_York', quote: 'Third Quarter 2026 Results Mon Nov 09 17:00:00 EST 2026', source: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=QKToBNQI' },
                assets: [
                    { kind: 'webcast', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=QKToBNQI', source: 'https://investors.ast-science.com/events' },
                    // La nota oficial: "An archive of the webcast will be available shortly after the call."
                    { kind: 'grabacion', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=QKToBNQI', source: 'https://www.businesswire.com/news/home/20261109330752/en/AST-SpaceMobile-Provides-Business-Update-and-Third-Quarter-2026-Results' },
                ],
            },
            {
                date: '2026-08-10',
                period: 'T2 2026',
                url: 'https://investors.ast-science.com/events',
                call: { date: '2026-08-10', time: '17:00', tz: 'America/New_York', quote: 'Second Quarter 2026 Results Mon Aug 10 17:00:00 EDT 2026', source: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=LzBpQrob' },
                assets: [
                    { kind: 'webcast', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=LzBpQrob', source: 'https://investors.ast-science.com/events' },
                    { kind: 'presentacion', url: 'https://irp.cdn-website.com/bbb776b9/files/uploaded/AST+SpaceMobile+Q2+2026+Business+Update_vF.pdf', source: 'https://investors.ast-science.com/events' },
                    // Misma declaracion en la nota oficial del T2: "An archive of the webcast will be available shortly after the call."
                    { kind: 'grabacion', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=LzBpQrob', source: 'https://www.businesswire.com/news/home/20260810780163/en/AST-SpaceMobile-Provides-Business-Update-and-Second-Quarter-2026-Results' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    ZETA: {
        name: 'Zeta Global',
        section: { url: 'https://investors.zetaglobal.com/events-and-presentations/default.aspx', labelKey: 'eventsAndPresentations' },
        events: [
            {
                date: '2026-11-09',
                period: 'T3 2026',
                url: 'https://www.investors.zetaglobal.com/events-and-presentations/event-details/2026/Zeta-Q3-2026-Earnings-Call-2026-bhoMhuFrO0/default.aspx',
                // La pagina oficial del evento enlaza Webcast, Press Release y Presentation;
                // URLs extraidas con navegador y la presentacion verificada por contenido el
                // 2026-12-10: "Supplemental 3Q'26 Earnings Presentation November 9, 2026".
                assets: [
                    { kind: 'webcast', url: 'https://event.webcasts.com/starthere.jsp?ei=1779523&tp_key=5977256e41', source: 'https://www.investors.zetaglobal.com/events-and-presentations/event-details/2026/Zeta-Q3-2026-Earnings-Call-2026-bhoMhuFrO0/default.aspx' },
                    { kind: 'presentacion', url: 'https://s25.q4cdn.com/525061491/files/content_files/3Q-26-Earnings-Supplemental_FINAL.pdf', source: 'https://www.investors.zetaglobal.com/events-and-presentations/event-details/2026/Zeta-Q3-2026-Earnings-Call-2026-bhoMhuFrO0/default.aspx' },
                ],
            },
            {
                // Pagina oficial del evento (leida con navegador el 2026-12-15): fecha "August 4,
                // 2026", enlaza Webcast, Press Release y Presentation. Presentacion verificada por
                // contenido: "Supplemental 2Q'26 Earnings Presentation". Webcast de streaming sin
                // evidencia de reproduccion vigente: no se enlaza.
                date: '2026-08-04',
                period: 'T2 2026',
                url: 'https://www.investors.zetaglobal.com/events-and-presentations/event-details/2026/Zeta-Q2-2026-Earnings-Call/default.aspx',
                assets: [
                    { kind: 'presentacion', url: 'https://s25.q4cdn.com/525061491/files/doc_events/2026/08/1/2Q-26-Earnings-Supplemental_Final-1.pdf', source: 'https://www.investors.zetaglobal.com/events-and-presentations/event-details/2026/Zeta-Q2-2026-Earnings-Call/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    'CGEO.L': {
        name: 'Georgia Capital',
        section: { url: 'https://georgiacapital.ge/investor-relations/financial-results', labelKey: 'resultsAndReports' },
        events: [
            {
                date: '2026-10-28',
                period: 'T3 2026',
                url: 'https://georgiacapital.ge/news/company-news/1324-georgia-capital-plc-3q26-and-9m26-results',
                assets: [
                    { kind: 'presentacion', url: 'https://app.georgiacapital.ge/static/file/202610290907-georgia-capital-plc-3q26-and-9m26-results-call-presentation.pdf', source: 'https://georgiacapital.ge/investor-relations/financial-results' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    KRKNF: {
        name: 'Kraken Robotics',
        section: { url: 'https://krakenrobotics.com/investors/press-releases/', labelKey: 'pressReleases' },
        events: [
            // La empresa anuncia fecha y webcast del T3 2026 en su nota oficial del 5-nov
            // (no hay pagina de evento dedicada; la nota lleva el enlace de registro).
            {
                // La nota de resultados del 24-nov confirma la llamada y declara la grabacion:
                // "A recording will also be made available following the call" (en el mismo enlace de webcast).
                date: '2026-11-24',
                period: 'T3 2026',
                url: 'https://www.krakenrobotics.com/news-releases/kraken-robotics-reports-first-combined-quarter-strong-order-activity-and-demand-across-defence-and-offshore-energy/',
                call: { date: '2026-11-24', time: '08:30', tz: 'America/New_York', quote: 'Kraken will release its third quarter 2026 financial results prior to the opening of markets on Tuesday, November 24, 2026. Kraken’s management will hold a conference call at 8:30 a.m. ET the same day', source: 'https://www.krakenrobotics.com/news-releases/kraken-robotics-announces-102-million-in-new-orders/' },
                assets: [
                    { kind: 'webcast', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=BIq8txT9', source: 'https://www.krakenrobotics.com/news-releases/kraken-robotics-announces-102-million-in-new-orders/' },
                    { kind: 'grabacion', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=BIq8txT9', source: 'https://www.krakenrobotics.com/news-releases/kraken-robotics-reports-first-combined-quarter-strong-order-activity-and-demand-across-defence-and-offshore-energy/' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    BABA: {
        name: 'Alibaba Group',
        section: { url: 'https://www.alibabagroup.com/en-US/ir-financial-reports-quarterly-results', labelKey: 'quarterlyResults' },
        events: [
            // Anuncio oficial de la fecha (19 nov 2026, trimestre de septiembre).
            {
                date: '2026-11-19',
                period: 'T3 2026',
                url: 'https://home.alibabagroup.com/en-US/document-2054756418245885952',
                assets: [
                    // El webcast es el enlace de la fila del trimestre de septiembre en la pagina
                    // oficial de resultados (alibabagroup.com/en/ir/earnings); no es una URL inferida.
                    // La misma pagina enlaza por trimestre presentacion y transcripcion;
                    // verificados por contenido el 2026-12-10:
                    // la presentacion abre con "September Quarter 2026 Results, November 19, 2026" y la
                    // transcripcion con "September Quarter 2026 Results Conference Call Transcript, Thursday, 19 November 2026".
                    { kind: 'webcast', url: 'https://edge.media-server.com/mmc/p/uaadh2wu', source: 'https://www.alibabagroup.com/en/ir/earnings' },
                    { kind: 'presentacion', url: 'https://data.alibabagroup.com/ecms-files/1567773279/72cd036e-23ef-47fe-a49a-12053cfb7ec1/September%20Quarter%202026%20Results.pdf', source: 'https://www.alibabagroup.com/en/ir/earnings' },
                    { kind: 'transcripcion', url: 'https://data.alibabagroup.com/ecms-files/1508695866/87d58f6a-5e0e-4114-a706-92716642156a/EN%20Sep%202026%20Q%20-%20Alibaba%20Earnings%20Call.pdf', source: 'https://www.alibabagroup.com/en/ir/earnings' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    BWMX: {
        name: 'Betterware de México',
        section: { url: 'https://www.befra.com/financials/quarterly-results', labelKey: 'quarterlyResults' },
        events: [
            {
                date: '2026-10-22',
                period: 'T3 2026',
                url: 'https://www.befra.com/news-events/press-releases/detail/108/befra-reports-third-quarter-2026-results',
                call: { date: '2026-10-22', time: '17:30', tz: 'America/New_York', quote: 'Management will hold a conference call with investors on October 22, 2026, at 3:30 pm Mexico City Time / 5:30 pm Eastern Time (ET)', source: 'https://www.befra.com/news-events/press-releases/detail/108/befra-reports-third-quarter-2026-results' },
                assets: [
                    // Webcast declarado en la nota oficial ("Webcast Link:"); verificado el
                    // 2026-12-10: resuelve 200. El replay es solo telefonico, sin URL.
                    { kind: 'webcast', url: 'https://viavid.webcasts.com/starthere.jsp?ei=1777966&tp_key=38b58322dd', source: 'https://www.befra.com/news-events/press-releases/detail/108/befra-reports-third-quarter-2026-results' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    KKR: {
        name: 'KKR & Co.',
        section: { url: 'https://ir.kkr.com/', labelKey: 'eventsAndPresentations' },
        events: [
            {
                date: '2026-11-09',
                period: 'T3 2026',
                url: 'https://ir.kkr.com/media/document/39297093-8255-4c8f-aae0-597950d1d2e8/assets/KKR_Q326_Earnings_Release.pdf?disposition=inline',
                call: { date: '2026-11-09', time: '10:00', tz: 'America/New_York', quote: 'A conference call to discuss KKR\'s financial results will be held on November 9, 2026 at 10:00 a.m. ET.', source: 'https://ir.kkr.com/media/document/39297093-8255-4c8f-aae0-597950d1d2e8/assets/KKR_Q326_Earnings_Release.pdf?disposition=inline' },
                assets: [
                    { kind: 'transcripcion', url: 'https://ir.kkr.com/media/document/a67ddf30-f2ff-44ff-be19-b57a090a95bb/assets/KKR_Q326_Earnings_Transcript.pdf?disposition=inline', source: 'https://ir.kkr.com/events-presentations' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    POOL: {
        name: 'Pool Corporation',
        section: { url: 'https://ir.poolcorp.com/', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-10-22', period: 'T3 2026', url: 'https://ir.poolcorp.com/pool-corporation-reports-third-quarter-results-confirms-annual-earnings-guidance-range/',
                call: { date: '2026-10-22', time: '10:00', tz: 'America/Chicago', quote: 'results before the market opens on October 22, 2026, and will hold a conference call to discuss the results at 10:00 a.m. Central Time', source: 'https://ir.poolcorp.com/pool-corporation-announces-third-quarter-2026-earnings-release-date-and-conference-call/' },
                assets: [
                    { kind: 'webcast', url: 'https://viavid.webcasts.com/starthere.jsp?ei=1752203&tp_key=8a609f81af', source: 'https://ir.poolcorp.com/presentations/' },
                    // El anuncio del 8-oct: "a live webcast and replay of the conference call will be available on the Company's website".
                    { kind: 'grabacion', url: 'https://viavid.webcasts.com/starthere.jsp?ei=1752203&tp_key=8a609f81af', source: 'https://ir.poolcorp.com/pool-corporation-announces-third-quarter-2026-earnings-release-date-and-conference-call/' },
                    { kind: 'presentacion', url: 'https://d2ghdaxqb194v2.cloudfront.net/603/202063.pdf', source: 'https://ir.poolcorp.com/presentations/' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    CB: {
        name: 'Chubb',
        section: { url: 'https://investors.chubb.com/', labelKey: 'investorRelations' },
        events: [
            // Resultados publicados el 2026-10-20 (nota oficial); la llamada fue el 21.
            {
                // Patron FRPH: la clave es la fecha del comunicado (20-oct); la llamada fue el 21-oct.
                date: '2026-10-20',
                period: 'T3 2026',
                url: 'https://investors.chubb.com/News--Events/news/news-details/2026/Chubb-Reports-Third-Quarter-Per-Share-Net-Income-and-Record-Core-Operating-Income-of-7-30-and-7-66-Respectively-Up-4-4-and-0-8-Consolidated-Net-Premiums-Written-of-15-1-Billion-Up-1-9-with-PC-and-Life-Insurance-Up-1-9-and-1-4-PC-Combined-Ratio-of-84-/default.aspx',
                call: { date: '2026-10-21', time: '08:30', tz: 'America/New_York', quote: 'Chubb Limited will hold its third quarter earnings conference call on Wednesday, October 21, 2026, at 8:30 a.m. Eastern.', source: 'https://investors.chubb.com/News--Events/news/news-details/2026/Chubb-Reports-Third-Quarter-Per-Share-Net-Income-and-Record-Core-Operating-Income-of-7-30-and-7-66-Respectively-Up-4-4-and-0-8-Consolidated-Net-Premiums-Written-of-15-1-Billion-Up-1-9-and-1-4-PC-Combined-Ratio-of-84-/default.aspx' },
                // Enlaces declarados en la pagina oficial de eventos (3Q 2026 Chubb Earnings
                // Conference Call); transcripcion verificada por contenido el 2026-12-10
                // ("Formatted Report 21-Oct-2026").
                assets: [
                    { kind: 'webcast', url: 'https://events.q4inc.com/attendee/223782092', source: 'https://investors.chubb.com/News--Events/news-presentations/default.aspx' },
                    // La nota oficial: "A replay will be available after the call at the same
                    // location" (la pagina de eventos enlaza el webcast q4inc).
                    { kind: 'grabacion', url: 'https://events.q4inc.com/attendee/223782092', source: 'https://investors.chubb.com/News--Events/news/news-details/2026/Chubb-Reports-Third-Quarter-Per-Share-Net-Income-and-Record-Core-Operating-Income-of-7-30-and-7-66-Respectively-Up-4-4-and-0-8-Consolidated-Net-Premiums-Written-of-15-1-Billion-Up-1-9-and-1-4-PC-Combined-Ratio-of-84-/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s201.q4cdn.com/471466897/files/content_files/Chubb-3Q26-Transcript-October-21-2026.pdf', source: 'https://investors.chubb.com/News--Events/news-presentations/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    CPT: {
        name: 'Camden Property Trust',
        section: { url: 'https://investors.camdenliving.com/', labelKey: 'investorRelations' },
        events: [
            {
                // Patron FRPH: la clave es la fecha del comunicado; la llamada va en call.
                date: '2026-11-05',
                period: 'T3 2026',
                url: 'https://investors.camdenliving.com/investors/news-events-presentations/news/news-details/2026/Camden-Property-Trust-Announces-Third-Quarter-2026-Operating-Results/default.aspx',
                call: { date: '2026-11-06', time: '10:00', tz: 'America/Chicago', quote: 'Conference Call Friday, November 6, 2026 at 10:00 AM CT', source: 'https://investors.camdenliving.com/investors/news-events-presentations/news/news-details/2026/Camden-Property-Trust-Announces-Third-Quarter-2026-Operating-Results/default.aspx' },
                assets: [
                    // El anuncio oficial del 7-oct declara literalmente: "Webcast Replay: https://investors.camdenliving.com"
                    // (la propia pagina IR es la ubicacion anunciada; sin caducidad declarada. El replay telefonico
                    // caduco el 20-nov-2026 y no se enlaza). Pin del auditor: solo la ubicacion oficial anunciada.
                    { kind: 'grabacion', url: 'https://investors.camdenliving.com/', source: 'https://investors.camdenliving.com/investors/news-events-presentations/news/news-details/2026/Camden-Property-Trust-Announces-Third-Quarter-2026-Earnings-Release-and-Conference-Call-Dates/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    UBER: {
        name: 'Uber Technologies',
        section: { url: 'https://investor.uber.com/news-events/', labelKey: 'eventsAndPresentations' },
        events: [
            {
                // Pagina oficial del evento: enlaza Webcast, Press Release, Supplemental
                // Information, Prepared Remarks y Transcript. URLs extraidas de la propia pagina
                // con navegador y verificadas por contenido el 2026-12-10: la transcripcion abre
                // con "Corrected Transcript 04-Nov-2026" y el supplemental con "Q3 2026 Earnings
                // Supplemental Data". Los "Prepared Remarks" ("Q3 2026 Prepared Remarks
                // November 4, 2026") NO son una transcripcion (la pagina los lista aparte):
                // se quitan del registro (pin del auditor) hasta tener un tipo propio.
                // Fecha y hora de la llamada corroboradas por DOS comunicados oficiales legibles
                // sin bloqueo anti-bot: el anuncio de fecha (2026-10-05, "Wednesday, November 4th
                // at 5:00 a.m. Pacific Time (8:00 a.m. Eastern Time)", investor.uber.com
                // /news-events/news/press-release-details/2026/Uber-Announces-Date-of-Third-Quarter-2026-Results-Conference-Call/default.aspx)
                // y la nota de resultados (2026-11-04, cita textual en call.quote).
                date: '2026-11-04',
                period: 'T3 2026',
                url: 'https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q3-2026-Earnings-Conference-Call/default.aspx',
                call: { date: '2026-11-04', time: '08:00', tz: 'America/New_York', quote: 'A live audio webcast of our third quarter ended September 30, 2026 earnings release call will be available at https://investor.uber.com/, along with the earnings press release and slide presentation. The call begins on November 4, 2026 at 5:00 AM (PT) / 8:00 AM (ET).', source: 'https://investor.uber.com/news-events/news/press-release-details/2026/Uber-Announces-Results-for-Third-Quarter-2026/default.aspx' },
                assets: [
                    { kind: 'webcast', url: 'https://events.q4inc.com/attendee/801602670', source: 'https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q3-2026-Earnings-Conference-Call/default.aspx' },
                    // El anuncio oficial de fecha: "A replay of the conference call will be
                    // accessible for at least 90 days" (mismo enlace q4inc del webcast).
                    // Caducidad = fecha del evento + 90 dias (2027-02-02, exclusivo): el anuncio no
                    // dice desde cuando cuentan los 90 dias, asi que es una estimacion; se retira ese dia.
                    { kind: 'grabacion', url: 'https://events.q4inc.com/attendee/801602670', source: 'https://investor.uber.com/news-events/news/press-release-details/2026/Uber-Announces-Date-of-Third-Quarter-2026-Results-Conference-Call/default.aspx', expires: '2027-02-02' },
                    { kind: 'presentacion', url: 'https://s23.q4cdn.com/407969754/files/doc_earnings/2026/q3/supplemental-info/Uber-Q3-26-Earnings-Supplemental-Data.pdf', source: 'https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q3-2026-Earnings-Conference-Call/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s23.q4cdn.com/407969754/files/doc_events/2026/Nov/04/Uber-Q3-Earnings-Call-Transcript.pdf', source: 'https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q3-2026-Earnings-Conference-Call/default.aspx' },
                ],
            },
            {
                // Pagina oficial del evento (leida con navegador el 2026-12-15): enlaza Webcast,
                // Press Release, Supplemental Information, Prepared Remarks y Transcript, con fecha
                // "August 5, 2026 05:00 AM PT". Transcripcion abierta: "Corrected Transcript
                // 05-Aug-2026" (FactSet); supplemental: "Q2 2026 Earnings Supplemental Data".
                // Misma curaduria que T3: nota y Prepared Remarks fuera (sin tipo propio).
                // El anuncio oficial de fecha declara "replay accessible for at least 90 days":
                // esa ventana (2026-08-05 + 90 d) ya paso y el enlace q4inc solo sirve la carcasa
                // HTML de registro (sin evidencia de reproduccion vigente): webcast/grabacion NO se
                // enlazan. Quedan pagina del evento y PDFs oficiales.
                date: '2026-08-05',
                period: 'T2 2026',
                url: 'https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q2-2026-Earnings-Conference-Call/default.aspx',
                assets: [
                    { kind: 'presentacion', url: 'https://s23.q4cdn.com/407969754/files/doc_earnings/2026/q2/supplemental-info/Uber-Q2-26-Earnings-Supplemental-Data.pdf', source: 'https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q2-2026-Earnings-Conference-Call/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s23.q4cdn.com/407969754/files/doc_events/2026/Aug/05/Uber-Q2-26-Earnings-Call-Transcript.pdf', source: 'https://investor.uber.com/news-events/events-and-presentations/event-details/2026/Uber-Q2-2026-Earnings-Conference-Call/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    RKLB: {
        name: 'Rocket Lab',
        section: { url: 'https://investors.rocketlabcorp.com/events-presentations/events', labelKey: 'eventsAndPresentations' },
        events: [
            {
                date: '2026-11-09',
                period: 'T3 2026',
                url: 'https://investors.rocketlabcorp.com/events/event-details/third-quarter-2026-financial-results-update-and-conference-call',
                // La pagina oficial del evento declara "Click here for webcast" con este enlace
                // (verificado el 2026-12-10: resuelve 200).
                assets: [
                    { kind: 'webcast', url: 'https://edge.media-server.com/mmc/p/8ejctso4', source: 'https://investors.rocketlabcorp.com/events/event-details/third-quarter-2026-financial-results-update-and-conference-call' },
                    // La pagina oficial del evento declara "SUPPORTING MATERIALS: Presentation PDF".
                    // Portada verificada (render): "Q3 2026 INVESTOR UPDATE, November 9, 2026".
                    { kind: 'presentacion', url: 'https://investors.rocketlabcorp.com/static-files/211ee3e7-2c43-4f30-bca9-f7b8969a8ff3', source: 'https://investors.rocketlabcorp.com/events/event-details/third-quarter-2026-financial-results-update-and-conference-call' },
                ],
                call: { date: '2026-11-09', time: '17:00', tz: 'America/New_York', quote: 'Third Quarter 2026 Financial Results Update and Conference Call November 9, 2026 5:00 PM EST', source: 'https://investors.rocketlabcorp.com/events/event-details/third-quarter-2026-financial-results-update-and-conference-call' } },
            {
                // Verificado el 2026-12-15 en la pagina oficial del evento: fecha "August 10, 2026"
                // y "SUPPORTING MATERIALS: Presentation PDF" (portada "Q2 2026 INVESTOR UPDATE").
                // El webcast (media-server, replay de ventana limitada ya pasada) no se enlaza.
                date: '2026-08-10',
                period: 'T2 2026',
                url: 'https://investors.rocketlabcorp.com/events/event-details/second-quarter-2026-financial-results-update-and-conference-call',
                assets: [
                    { kind: 'presentacion', url: 'https://investors.rocketlabcorp.com/static-files/3dde8e68-7ce6-4685-8c0b-17afc94dbb86', source: 'https://investors.rocketlabcorp.com/events/event-details/second-quarter-2026-financial-results-update-and-conference-call' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    ONDS: {
        name: 'Ondas',
        section: { url: 'https://ir.ondas.com/financial-results', labelKey: 'quarterlyResults' },
        events: [
            {
                date: '2026-11-12',
                period: 'T3 2026',
                url: 'https://ir.ondas.com/ir-calendar/detail/4846/third-quarter-2026-earnings-conference-call',
                call: { date: '2026-11-12', time: '08:30', tz: 'America/New_York', quote: 'Third Quarter 2026 Earnings Conference Call Nov 12, 2026 • 8:30 am EST', source: 'https://ir.ondas.com/ir-calendar/detail/4846/third-quarter-2026-earnings-conference-call' },
                assets: [
                    { kind: 'presentacion', url: 'https://d1io3yog0oux5.cloudfront.net/_bfade721c20366831ed364c6d248d42e/ondas/db/603/4845/conference_call_presentation/Q3_2026_ER_Presentation_ONDS.pdf', source: 'https://ir.ondas.com/ir-calendar/detail/4846/third-quarter-2026-earnings-conference-call' },
                    { kind: 'webcast', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=p2HHvXFF', source: 'https://ir.ondas.com/ir-calendar/detail/4846/third-quarter-2026-earnings-conference-call' },
                    // La nota oficial: "The conference call will also be broadcast live and available for replay here..."
                    { kind: 'grabacion', url: 'https://event.choruscall.com/mediaframe/webcast.html?webcastid=p2HHvXFF', source: 'https://ir.ondas.com/press-releases/detail/341/ondas-posts-record-q3-2026-revenue-of-167-5-million-on' },
                ],
            },
            {
                // Pagina oficial del evento (leida con navegador el 2026-12-15): nota fechada el
                // 2026-08-13 y "Conference Call Presentation" (portada "Second Quarter 2026").
                // El webcast choruscall no tiene reproduccion demostrable ya: no se enlaza.
                date: '2026-08-13',
                period: 'T2 2026',
                url: 'https://ir.ondas.com/ir-calendar/detail/4834/second-quarter-2026-earnings-conference-call',
                assets: [
                    { kind: 'presentacion', url: 'https://d1io3yog0oux5.cloudfront.net/_56b650216d0b56d088724b60b908c537/ondas/db/603/4833/conference_call_presentation/Q2+2026+ER+Presentation+ONDS.pdf', source: 'https://ir.ondas.com/ir-calendar/detail/4834/second-quarter-2026-earnings-conference-call' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    NVDA: {
        name: 'NVIDIA',
        section: { url: 'https://investor.nvidia.com/financial-info/quarterly-results/', labelKey: 'quarterlyResults' },
        events: [
            // NVIDIA cierra su ejercicio fiscal en enero: es el T3 del ejercicio 2027.
            {
                date: '2026-11-17',
                period: 'T3 fiscal 2027',
                url: 'https://investor.nvidia.com/events-and-presentations/events-and-presentations/event-details/2026/NVIDIA-3rd-Quarter-FY27-Financial-Results/default.aspx',
                assets: [
                    { kind: 'presentacion', url: 'https://s201.q4cdn.com/141608511/files/doc_financials/2027/Q327/NVDA-F3Q27-Quarterly-Presentation.pdf', source: 'https://investor.nvidia.com/financial-info/quarterly-results/default.aspx' },
                    { kind: 'webcast', url: 'https://events.q4inc.com/attendee/902213296', source: 'https://investor.nvidia.com/events-and-presentations/events-and-presentations/event-details/2026/NVIDIA-3rd-Quarter-FY27-Financial-Results/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s201.q4cdn.com/141608511/files/content_files/NVDA-3Q27-Earnings-Transcript.pdf', source: 'https://investor.nvidia.com/financial-info/quarterly-results/' },
                ],
            },
            {
                // Verificado el 2026-12-15: evento en el listado oficial y transcripcion abierta
                // ("Corrected Transcript 26-Aug-2026, Q2 2027 Earnings Call", FactSet). La pagina de
                // resultados trimestrales no publica deck del T2 (solo comentario del CFO, otro tipo)
                // y el webcast q4inc del 2026-08-26 ya no tiene evidencia de reproduccion vigente:
                // solo se enlaza la transcripcion oficial.
                date: '2026-08-26',
                period: 'T2 fiscal 2027',
                url: 'https://investor.nvidia.com/events-and-presentations/events-and-presentations/event-details/2026/NVIDIA-2nd-Quarter-FY27-Financial-Results/default.aspx',
                assets: [
                    { kind: 'transcripcion', url: 'https://s201.q4cdn.com/141608511/files/content_files/TRANSCRIPT_-NVIDIA-Corp-NVDA-US-Q2-2027-Earnings-Call-26-August-2026-5_00-PM-ET.pdf', source: 'https://investor.nvidia.com/financial-info/quarterly-results/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    CHTR: {
        name: 'Charter Communications',
        section: { url: 'https://ir.charter.com/', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    HIMS: {
        name: 'Hims & Hers Health',
        section: { url: 'https://investors.hims.com/', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    NAUT: {
        name: 'Nautilus Biotechnology',
        section: { url: 'https://investors.nautilus.bio/investor-relations/', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    NFLX: {
        name: 'Netflix',
        section: { url: 'https://ir.netflix.net/investor-news-and-events/financial-releases/2026/default.aspx', labelKey: 'quarterlyResults' },
        events: [
            // Pagina oficial del evento: enlaza Video Interview (YouTube), Letter to
            // Shareholders (PDF), Financial Statements (XLSX) y Transcript (PDF). URLs extraidas
            // de la propia pagina con navegador el 2026-12-10; la transcripcion verificada por
            // contenido: "FQ3 2026 Earnings Call Transcripts Tuesday, October 20, 2026".
            // La carta a accionistas sale ademas como documento SEC via la capa de materiales.
            // La fecha 2026-10-20 esta corroborada por el snapshot de web.archive.org
            // (20261203220619) de esta misma pagina oficial: "Third Quarter 2026 Earnings
            // Interview - October 20, 2026". La pagina devuelve 403 a curl (q4cdn).
            {
                date: '2026-10-20',
                period: 'T3 2026',
                url: 'https://ir.netflix.net/investor-news-and-events/investor-events/event-details/2026/Netflix-Third-Quarter-2026-Earnings-Interview-2026-XLx2EEzwii/default.aspx',
                assets: [
                    { kind: 'webcast', url: 'https://www.youtube.com/live/KdTsDbysC_k', source: 'https://ir.netflix.net/investor-news-and-events/investor-events/event-details/2026/Netflix-Third-Quarter-2026-Earnings-Interview-2026-XLx2EEzwii/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s22.q4cdn.com/959853165/files/content_files/Netflix-Inc-_Earnings-Call_2026-10-20_English.pdf', source: 'https://ir.netflix.net/investor-news-and-events/investor-events/event-details/2026/Netflix-Third-Quarter-2026-Earnings-Interview-2026-XLx2EEzwii/default.aspx' },
                ],
            },
            {
                // Pagina oficial del evento (leida con navegador el 2026-12-15): enlaza Video
                // Interview (YouTube, publicada 2026-07-16), Letter to Shareholders (PDF),
                // Financial Statements (XLSX) y Transcript (PDF). Fecha en la propia pagina:
                // July 16, 2026. Transcripcion abierta: "FQ2 2026 Earnings Call Transcript".
                // Misma curaduria que T3: solo video y transcripcion.
                date: '2026-07-16',
                period: 'T2 2026',
                url: 'https://ir.netflix.net/investor-news-and-events/investor-events/event-details/2026/Netflix-Second-Quarter-2026-Earnings-Interview-2026-YudK6GN8y2/default.aspx',
                assets: [
                    { kind: 'webcast', url: 'https://www.youtube.com/embed/qqGCRlldcXY?si=xbzfqyBkPV1oHnY5', source: 'https://ir.netflix.net/investor-news-and-events/investor-events/event-details/2026/Netflix-Second-Quarter-2026-Earnings-Interview-2026-YudK6GN8y2/default.aspx' },
                    { kind: 'transcripcion', url: 'https://s22.q4cdn.com/959853165/files/doc_financials/2026/q2/Netflix-Inc-_Earnings-Call_2026-07-16T00_00_00_English-1.pdf', source: 'https://ir.netflix.net/investor-news-and-events/investor-events/event-details/2026/Netflix-Second-Quarter-2026-Earnings-Interview-2026-YudK6GN8y2/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    RXRX: {
        name: 'Recursion Pharmaceuticals',
        section: { url: 'https://ir.recursion.com/', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    AMD: {
        name: 'Advanced Micro Devices',
        section: { url: 'https://ir.amd.com/', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'SAN.MC': {
        name: 'Banco Santander',
        section: { url: 'https://www.santander.com/en/shareholders-and-investors/financial-and-economic-information/quarterly-results', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'IBE.MC': {
        name: 'Iberdrola',
        section: { url: 'https://www.iberdrola.com/accionistas-inversores/informacion-operativa-financiera/resultados', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'AENA.MC': {
        name: 'Aena',
        section: { url: 'https://www.aena.es/es/accionistas-e-inversores/informacion-economico-financiera/publicaciones-financieras-y-operativas.html', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'ENG.MC': {
        name: 'Enag\u00e1s',
        section: { url: 'https://www.enagas.es/es/accionistas-inversores/', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'RED.MC': {
        name: 'Redeia',
        section: { url: 'https://www.redeia.com/es/accionistas-e-inversores/informacion-financiera', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'GEST.MC': {
        name: 'Gestamp',
        section: { url: 'https://www.gestamp.com/Accionistas-e-Inversores/Informacion-Economico-Financiera', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'PRM.MC': {
        name: 'Prosegur',
        section: { url: 'https://www.prosegur.com/accionistas-inversores', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'VIS.MC': {
        name: 'Viscofan',
        section: { url: 'https://www.viscofan.com/es/relacion-con-inversores/informacion-financiera-e-informe-anual', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'VID.MC': {
        name: 'Vidrala',
        section: { url: 'https://www.vidrala.com/en/investors/results-centre/', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'EBRO.MC': {
        name: 'Ebro Foods',
        section: { url: 'https://www.ebrofoods.es/informacion-para-accionistas-e-inversores/informacion-economico-financiera/informacion-publica-periodica/', labelKey: 'quarterlyResults' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    'IBG.MC': {
        name: 'Iberpapel',
        section: { url: 'https://www.iberpapel.es/accionistas-e-inversores/', labelKey: 'investorRelations' },
        events: [],
        verifiedOn: '2026-12-10',
    },
    AMZN: {
        name: 'Amazon.com',
        section: { url: 'https://ir.aboutamazon.com/quarterly-results/default.aspx', labelKey: 'quarterlyResults' },
        events: [
            {
                date: '2026-10-29',
                period: 'T3 2026',
                url: 'https://ir.aboutamazon.com/news-release/news-release-details/2026/Amazon-com-Announces-Third-Quarter-Results/default.aspx',
                assets: [
                    { kind: 'grabacion', url: 'https://ir.aboutamazon.com/files/doc_earnings/2026/q3/Q3-2026-Amazon-Earnings-Conference-Call.mp3', source: 'https://ir.aboutamazon.com/events/event-details/2026/Q3-2026-Amazoncom-Inc-Earnings-Conference-Call/default.aspx' },
                ],
            },
            {
                // Nota oficial de resultados (leida el 2026-12-15): "July 30, 2026". La pagina
                // oficial del evento enlaza "Click here for webcast" (mp3 de la llamada completa),
                // earnings release (PDF) y webcast slides (PDF). Misma curaduria que T3: solo el audio.
                date: '2026-07-30',
                period: 'T2 2026',
                url: 'https://ir.aboutamazon.com/news-release/news-release-details/2026/Amazon-com-Announces-Second-Quarter-Results/default.aspx',
                assets: [
                    { kind: 'grabacion', url: 'https://ir.aboutamazon.com/files/doc_earnings/2026/q2/Amazon-Quarterly-Earnings-Report-Q2-2026-Full-Call-v1.mp3', source: 'https://ir.aboutamazon.com/events/event-details/2026/Q2-2026-Amazoncom-Inc-Earnings-Conference-Call/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    SCHW: {
        name: 'Charles Schwab',
        section: { url: 'https://www.aboutschwab.com/investor-relations', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-10-15',
                period: 'T3 2026',
                url: 'https://pressroom.aboutschwab.com/press-releases/press-release/2026/Schwab-Delivers-Record-Net-New-Assets--Earnings/default.aspx',
                // Schwab combina resultados y Fall Business Update el mismo dia: la pagina oficial
                // de IR declara la presentacion y el webcast (on24, verificado 200 el 2026-12-10;
                // portada del PDF: "Fall Business Update").
                assets: [
                    { kind: 'webcast', url: 'https://event.on24.com/wcc/r/5164246/0D6AA32088888E5FD34FC931C531A782', source: 'https://www.aboutschwab.com/investor-relations' },
                    { kind: 'presentacion', url: 'https://content.schwab.com/web/retail/public/about-schwab/schwab_fall_business_update_101526.pdf', source: 'https://www.aboutschwab.com/investor-relations' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    SPGI: {
        name: 'S&P Global',
        section: { url: 'https://investor.spglobal.com/', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-10-27',
                period: 'T3 2026',
                url: 'https://investor.spglobal.com/news-releases/news-details/2026/SP-Global-Reports-Third-Quarter-Results-Announces-Strategic-Review-for-Capital-IQ-and-Associated-Data-Businesses/default.aspx',
                call: { date: '2026-10-27', time: '08:30', tz: 'America/New_York', quote: 'on a conference call scheduled for today, October 27, at 8:30 a.m. EDT', source: 'https://investor.spglobal.com/news-releases/news-details/2026/SP-Global-Reports-Third-Quarter-Results-Announces-Strategic-Review-for-Capital-IQ-and-Associated-Data-Businesses/default.aspx' },
                assets: [
                    // La nota oficial: "The Webcast will be available live and in replay at
                    // http://investor.spglobal.com/Quarterly-Earnings" (ubicacion declarada;
                    // los ficheros concretos son q4cdn, no legibles desde fuera).
                    { kind: 'webcast', url: 'https://investor.spglobal.com/Quarterly-Earnings', source: 'https://investor.spglobal.com/news-releases/news-details/2026/SP-Global-Reports-Third-Quarter-Results-Announces-Strategic-Review-for-Capital-IQ-and-Associated-Data-Businesses/default.aspx' },
                    { kind: 'grabacion', url: 'https://investor.spglobal.com/Quarterly-Earnings', source: 'https://investor.spglobal.com/news-releases/news-details/2026/SP-Global-Reports-Third-Quarter-Results-Announces-Strategic-Review-for-Capital-IQ-and-Associated-Data-Businesses/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    GFL: {
        name: 'GFL Environmental',
        section: { url: 'https://investors.gflenv.com/', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-10-28',
                period: 'T3 2026',
                url: 'https://investors.gflenv.com/English/news/news-details/2026/GFL-Environmental-Reports-Third-Quarter-2026-Results-and-Raises-Full-Year-2026-Guidance/default.aspx',
                assets: [
                    // La nota oficial: "an audio replay of the call will be available by using
                    // the following link: https://events.q4inc.com/attendee/356828588".
                    { kind: 'grabacion', url: 'https://events.q4inc.com/attendee/356828588', source: 'https://investors.gflenv.com/English/news/news-details/2026/GFL-Environmental-Reports-Third-Quarter-2026-Results-and-Raises-Full-Year-2026-Guidance/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    REXR: {
        name: 'Rexford Industrial',
        section: { url: 'https://ir.rexfordindustrial.com/', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-10-22',
                period: 'T3 2026',
                url: 'https://ir.rexfordindustrial.com/news-events/press-releases/detail/381/rexford-industrial-announces-third-quarter-2026-financial-results',
                call: { date: '2026-10-23', time: '11:00', tz: 'America/New_York', quote: 'A conference call with executive management will be held on Friday, October 23, 2026, at 11:00 a.m. Eastern Time.', source: 'https://ir.rexfordindustrial.com/news-events/press-releases/detail/381/rexford-industrial-announces-third-quarter-2026-financial-results' },
                assets: [
                    { kind: 'presentacion', url: 'https://d1io3yog0oux5.cloudfront.net/_aedb72fc8626441a86045b167edcc762/rexfordindustrial/db/944/9733/earnings_presentation/Earnings+Deck+Q3+2026+vF.pdf', source: 'https://ir.rexfordindustrial.com/news-events/events-webcasts/detail/20261023-third-quarter-2026-earnings-conference-call' },
                    { kind: 'webcast', url: 'https://events.q4inc.com/attendee/238759897/guest', source: 'https://ir.rexfordindustrial.com/news-events/events-webcasts/detail/20261023-third-quarter-2026-earnings-conference-call' },
                    // La nota oficial: "A live webcast and replay of the conference call will also be available at ir.rexfordindustrial.com."
                    { kind: 'grabacion', url: 'https://events.q4inc.com/attendee/238759897/guest', source: 'https://ir.rexfordindustrial.com/news-events/press-releases/detail/381/rexford-industrial-announces-third-quarter-2026-financial-results' },
                ],
            },
            {
                // Nota oficial "Rexford Industrial Announces Second Quarter 2026 Financial Results"
                // (pagina verificada con navegador el 2026-12-15, fecha "July 23, 2026"): enlaza el
                // "Earnings Presentation PDF". Webcast/replay q4inc sin evidencia de reproduccion
                // vigente: no se enlaza.
                date: '2026-07-23',
                period: 'T2 2026',
                url: 'https://ir.rexfordindustrial.com/news-events/press-releases/detail/376/rexford-industrial-announces-second-quarter-2026-financial-results',
                assets: [
                    { kind: 'presentacion', url: 'https://d1io3yog0oux5.cloudfront.net/_2e60b8f9a5b854d8357d75bccf0b72c6/rexfordindustrial/db/944/9725/earnings_presentation/Earnings+Deck+Q2+2026+vF.pdf', source: 'https://ir.rexfordindustrial.com/news-events/press-releases/detail/376/rexford-industrial-announces-second-quarter-2026-financial-results' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    JOE: {
        name: 'St. Joe',
        section: { url: 'https://www.joe.com/investor-relations', labelKey: 'investorRelations' },
        events: [
            {
                // Patron FRPH: la clave es la fecha del comunicado; la llamada va en call.
                date: '2026-10-28',
                period: 'T3 2026',
                url: 'https://ir.joe.com/news-releases/news-release-details/st-joe-company-reports-third-quarter-and-first-nine-months-2026/',
                call: { date: '2026-10-29', time: '09:00', tz: 'America/Chicago', quote: 'The Company will conduct an earnings call on October 29, 2026 9:00 a.m. Central Time', source: 'https://ir.joe.com/news-releases/news-release-details/st-joe-company-reports-third-quarter-and-first-nine-months-2026/' },
            },
        ],
        verifiedOn: '2026-12-10',
    },
    CSL: {
        name: 'Carlisle',
        section: { url: 'https://www.carlisle.com/investors', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-10-28',
                period: 'T3 2026',
                url: 'https://www.carlisle.com/investors/news/press-release-details/2026/Carlisle-Companies-Reports-Third-Quarter-Results/default.aspx',
                assets: [
                    // La nota oficial: "via the public webcast link below:" seguido de esta URL
                    // en texto plano; tambien enlazada como "Webcast" en la pagina oficial del evento.
                    { kind: 'webcast', url: 'https://events.q4inc.com/attendee/173987325', source: 'https://www.carlisle.com/investors/events-and-presentations/event-details/2026/Carlisle-Companies-3Q26-Earnings-Conference-Call/default.aspx' },
                    // El anuncio oficial del 14-oct: "An audio replay will be available on the Company's website
                    // shortly after the completion of the call." Mismo enlace validado en la pagina del evento.
                    { kind: 'grabacion', url: 'https://events.q4inc.com/attendee/173987325', source: 'https://www.carlisle.com/investors/news/press-release-details/2026/Carlisle-Companies-to-Announce-Third-Quarter-2026-Results-on-October-28-2026/default.aspx' },
                    // Portada verificada: "Third Quarter 2026 Earnings Call - October 28, 2026".
                    { kind: 'presentacion', url: 'https://s22.q4cdn.com/386734942/files/content_files/Q3-2026-Earnings-Presentation.pdf', source: 'https://www.carlisle.com/investors/events-and-presentations/event-details/2026/Carlisle-Companies-3Q26-Earnings-Conference-Call/default.aspx' },
                    // Portada verificada: "Corrected Transcript - 28-Oct-2026 - Carlisle Cos., Inc. (CSL) - Q3 2026 Earnings Call".
                    { kind: 'transcripcion', url: 'https://s22.q4cdn.com/386734942/files/content_files/CORRECTED-TRANSCRIPT_-Carlisle-Cos-_-Inc-_CSL-US__-Q3-2026-Earnings-Call_-28-October-2026-5_00-PM-ET.pdf', source: 'https://www.carlisle.com/investors/events-and-presentations/event-details/2026/Carlisle-Companies-3Q26-Earnings-Conference-Call/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    BR: {
        name: 'Broadridge',
        section: { url: 'https://www.broadridge-ir.com/', labelKey: 'investorRelations' },
        events: [
            // Broadridge cierra su ejercicio fiscal en junio: es el T1 del ejercicio 2027.
            {
                date: '2026-11-03', period: 'T1 fiscal 2027', url: 'https://www.broadridge-ir.com/news/news-details/2026/Broadridge-Reports-First-Quarter-Fiscal-2027-Results/default.aspx',
                call: { date: '2026-11-03', time: '08:30', tz: 'America/New_York', quote: 'An analyst conference call will be held today, November 3, 2026, at 8:30 a.m. ET.', source: 'https://www.broadridge-ir.com/news/news-details/2026/Broadridge-Reports-First-Quarter-Fiscal-2027-Results/default.aspx' },
                assets: [
                    { kind: 'webcast', url: 'https://edge.media-server.com/mmc/p/xvbm2uv3', source: 'https://www.broadridge-ir.com/events/events-presentations/default.aspx' },
                    // El comunicado: "A replay of the webcast will be available and can be accessed in the same manner as the live webcast at the Broadridge Investor Relations site."
                    { kind: 'grabacion', url: 'https://edge.media-server.com/mmc/p/xvbm2uv3', source: 'https://www.broadridge-ir.com/news/news-details/2026/Broadridge-Reports-First-Quarter-Fiscal-2027-Results/default.aspx' },
                    { kind: 'presentacion', url: 'https://s203.q4cdn.com/209299927/files/content_files/Broadridge-Fiscal-First-Quarter-2027-Earnings-Presentation.pdf', source: 'https://www.broadridge-ir.com/events/events-presentations/default.aspx' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    ALX: {
        name: "Alexander's",
        section: { url: 'https://alx-inc.com/press-release/', labelKey: 'pressReleases' },
        events: [
            { date: '2026-11-02', period: 'T3 2026', url: 'https://alx-inc.com/press-release/news-details/2026/Alexanders-AnnouncesThird-Quarter-Financial-Results/default.aspx' },
        ],
        verifiedOn: '2026-12-10',
    },
    'CNQ.TO': {
        name: 'Canadian Natural Resources',
        section: { url: 'https://www.cnrl.com/investors', labelKey: 'investorRelations' },
        events: [
            { date: '2026-11-05', period: 'T3 2026', url: 'https://www.cnrl.com/news-releases/canadian-natural-announces-2026-third-quarter-results/' },
        ],
        verifiedOn: '2026-12-10',
    },
    'FFH.TO': {
        name: 'Fairfax Financial',
        section: { url: 'https://www.fairfax.ca/category/press-releases/', labelKey: 'pressReleases' },
        events: [
            { date: '2026-11-03', period: 'T3 2026', url: 'https://www.fairfax.ca/press-releases/fairfax-financial-holdings-limited-financial-results-for-the-third-quarter/', call: { date: '2026-11-04', time: '08:30', tz: 'America/New_York', quote: 'Fairfax will hold a conference call to discuss its third quarter 2026 results at 8:30 a.m. Eastern time on Wednesday November 4, 2026.', source: 'https://www.fairfax.ca/press-releases/fairfax-financial-holdings-limited-financial-results-for-the-third-quarter/' } },
        ],
        verifiedOn: '2026-12-10',
    },
    AMRZ: {
        name: 'Amrize',
        section: { url: 'https://investors.amrize.com/', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-10-28',
                period: 'T3 2026',
                url: 'https://investors.amrize.com/news/detail/141/amrize-reports-third-quarter-2026-results',
                call: { date: '2026-10-29', time: '07:30', tz: 'America/Chicago', quote: 'Amrize will host a live webcast to discuss the company’s financial results at 7:30 am Central Time on Thursday, October 29, 2026.', source: 'https://investors.amrize.com/news/detail/141/amrize-reports-third-quarter-2026-results' },
                assets: [
                    { kind: 'transcripcion', url: 'https://investors.amrize.com/_assets/_72932955d4a0fda3f58c771077dfbe6d/amrize/db/938/9666/webcast_transcript/Amrize_Q3_2026_Earnings_Call_Transcript.pdf', source: 'https://investors.amrize.com/news/detail/141/amrize-reports-third-quarter-2026-results' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    FRPH: {
        // FRP Holdings cotiza como FRPH; su web IR es la de FRP Development.
        name: 'FRP Development (FRPH)',
        section: { url: 'https://investors.frpdev.com/quarterly-reports', labelKey: 'quarterlyResults' },
        events: [
            {
                // Comunicado y 8-K (item 2.02) del 4-nov tras el cierre (nota 16:05 ET); llamada el 5-nov. Aviso: el Exhibit 99.1
                // lleva un dateline 'November 5' que no coincide con el 8-K ni con la nota (no verificado por mi, lo senala el piloto).
                // Ademas el comunicado enlaza el webcast .../54289 y la web IR .../54642: se mantiene el de la web IR.
                date: '2026-11-04',
                period: 'T3 2026',
                url: 'https://investors.frpdev.com/quarterly-reports',
                call: { date: '2026-11-05', time: '09:00', tz: 'America/New_York', quote: 'The Company will host a conference call on Thursday, November 5, 2026, at 9:00 a.m. (ET).', source: 'https://www.accessnewswire.com/newsroom/en/real-estate/frp-holdings-inc.-reports-fiscal-2026-third-quarter-results-1246557' },
                assets: [
                    { kind: 'webcast', url: 'https://www.webcaster5.com/Webcast/Page/3158/54642', source: 'https://investors.frpdev.com/quarterly-reports' },
                    // Replay: el aviso oficial del 22-oct dice 'Webcast replay will be available until November 5, 2027' y su enlace de replay
                    // (pr.report/ski6) redirige a esta misma pagina (leido por el exec de fuentes el 2026-12-08). La pagina PIDE REGISTRO: el enlace
                    // lleva al formulario, no al audio abierto. 'expires' es exclusivo: se deja de mostrar el propio 2027-11-05 (conservador).
                    { kind: 'grabacion', url: 'https://www.webcaster5.com/Webcast/Page/3158/54642', source: 'https://www.accessnewswire.com/newsroom/en/real-estate/frp-holdings-inc.-announces-release-date-for-its-2026-third-quarter-earnings-and-detail-1239780', expires: '2027-11-05' },
                    { kind: 'presentacion', url: 'https://irp.cdn-website.com/fa80a5ca/files/uploaded/FRPH+Earnings+Deck+Q3-26+v1+BW.pdf', source: 'https://investors.frpdev.com/quarterly-reports' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    'GCC.MX': {
        name: 'GCC',
        section: { url: 'https://ir.gcc.com/en/financiera/overview', labelKey: 'quarterlyResults' },
        events: [
            // Sin pagina por evento: la pagina trimestral lista la presentacion y la transcripcion del 3T26.
            {
                date: '2026-10-27',
                period: 'T3 2026',
                url: 'https://www.gcc.investorcloud.net/en/financiera/overview/trimestrales',
                assets: [
                    { kind: 'presentacion', url: 'https://cdn.investorcloud.net/gcc/InformacionFinanciera/Presentaciones/GCC-Q3-2026-Conference-Call.pdf', source: 'https://www.gcc.investorcloud.net/en/financiera/overview/trimestrales' },
                    { kind: 'transcripcion', url: 'https://cdn.investorcloud.net/gcc/InformacionFinanciera/InformacionTrimestral/ConferenceCall/GCC-Q3-2026-Call-Transcript-.pdf', source: 'https://www.gcc.investorcloud.net/en/financiera/overview/trimestrales' },
                ],
            },
            {
                // Misma pagina trimestral oficial: la presentacion del 2T26 abre con "JULY 29,
                // 2026" y la transcripcion es la oficial de la llamada (contenido verificado el
                // 2026-12-15).
                date: '2026-07-29',
                period: 'T2 2026',
                url: 'https://www.gcc.investorcloud.net/en/financiera/overview/trimestrales',
                assets: [
                    { kind: 'presentacion', url: 'https://cdn.investorcloud.net/gcc/InformacionFinanciera/Presentaciones/GCC-Q2-2026-Conference-Call.pdf', source: 'https://www.gcc.investorcloud.net/en/financiera/overview/trimestrales' },
                    { kind: 'transcripcion', url: 'https://cdn.investorcloud.net/gcc/InformacionFinanciera/InformacionTrimestral/ConferenceCall/GCC-Q2-2026-Call-Transcript-.pdf', source: 'https://www.gcc.investorcloud.net/en/financiera/overview/trimestrales' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    'WOSG.L': {
        name: 'Watches of Switzerland',
        section: { url: 'https://www.thewosgroupplc.com/news-media/', labelKey: 'pressReleases' },
        events: [
            // Su ejercicio fiscal cierra en abril: esto es el trading update del primer semestre FY27.
            {
                date: '2026-11-10',
                period: 'S1 F2027',
                url: 'https://www.thewosgroupplc.com/media/fvknqdcx/h1-fy27-trading-update.pdf',
                assets: [
                    // Enlace "Webcast" del results centre oficial (replay del directo del trading update).
                    { kind: 'webcast', url: 'https://stream.brrmedia.co.uk/broadcast/6ad77ddbe50bec7a2a7d1d40', source: 'https://www.thewosgroupplc.com/investors/results-centre/' },
                ],
            },
            // Fecha oficial del calendario financiero: resultados del primer semestre FY27.
            {
                date: '2026-12-10',
                period: 'S1 F2027',
                url: 'https://www.thewosgroupplc.com/media/dkdjnsup/wosg-h1-fy27.pdf',
                assets: [
                    // El comunicado declara: "A webcast conference call for analysts and investors will be held
                    // at 9.00am (UK time) today. [...] Register at: https://brrmedia.news/WOSG_H1_FY27".
                    // Sin frase de replay; la llamada (9:00 UK) no entra en `call`: la higiene solo admite citas ET/CT.
                    { kind: 'webcast', url: 'https://brrmedia.news/WOSG_H1_FY27', source: 'https://www.thewosgroupplc.com/media/dkdjnsup/wosg-h1-fy27.pdf' },
                ],
            },
            {
                // Results centre oficial (leido el 2026-12-15): resultados del ejercicio FY26
                // (53 semanas hasta el 3 may 2026), statement fechado el 14 jul 2026. Presentacion
                // y transcripcion verificadas por contenido (portada y "FY26 Results, 14th July 2026").
                date: '2026-07-14',
                period: 'F2026',
                url: 'https://www.thewosgroupplc.com/media/spwhxg4u/wosg-fy26-results-statement-final.pdf',
                assets: [
                    { kind: 'presentacion', url: 'https://www.thewosgroupplc.com/media/k0hmplfu/wosg-fy26-results-final.pdf', source: 'https://www.thewosgroupplc.com/investors/results-centre/' },
                    { kind: 'transcripcion', url: 'https://www.thewosgroupplc.com/media/g2pn4fbb/wosg-fy26-results-transcript.pdf', source: 'https://www.thewosgroupplc.com/investors/results-centre/' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    'MICC.AS': {
        name: 'The Magnum Ice Cream Company',
        section: { url: 'https://corporate.magnumicecream.com/en/investors/results-and-presentations.html', labelKey: 'resultsAndReports' },
        events: [
            {
                date: '2026-10-29',
                period: 'T3 2026',
                url: 'https://news.magnumicecream.com/q3-2026-trading-update/',
                assets: [
                    { kind: 'presentacion', url: 'https://assets.unileversolutions.com/v1/150971866.pdf?disposition=inline', source: 'https://corporate.magnumicecream.com/en/investors/results-and-presentations.html' },
                    // La empresa enlaza su propio webcast alojado en su canal oficial de YouTube.
                    { kind: 'webcast', url: 'https://youtu.be/qyBdgRb1iik', source: 'https://corporate.magnumicecream.com/en/investors/results-and-presentations.html' },
                    { kind: 'transcripcion', url: 'https://assets.unileversolutions.com/v1/151013876.pdf?disposition=inline', source: 'https://corporate.magnumicecream.com/en/investors/results-and-presentations.html' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    'SFC.TO': {
        name: 'Sagicor Financial',
        section: { url: 'https://investors.sagicor.com/', labelKey: 'investorRelations' },
        events: [
            {
                date: '2026-11-11',
                period: 'T3 2026',
                url: 'https://investors.sagicor.com/2026-11-11-Sagicor-Financial-Reports-Third-Quarter-2026-Results',
                assets: [
                    { kind: 'presentacion', url: 'https://investors.sagicor.com/image/SFC+Results+Presentation+Q3+2026.pdf', source: 'https://investors.sagicor.com/' },
                    // La portada IR enlaza "Q3 2026 Earnings Webcast" a este mp3 (grabacion de la llamada).
                    { kind: 'grabacion', url: 'https://investors.sagicor.com/image/61971-261112163046.mp3', source: 'https://investors.sagicor.com/' },
                ],
            },
            {
                // Nota oficial "Sagicor Financial Reports Second Quarter 2026 Results" (12 ago
                // 2026, pagina verificada el 2026-12-15) y presentacion "Results Presentation Q2
                // 2026" verificada por contenido.
                date: '2026-08-12',
                period: 'T2 2026',
                url: 'https://investors.sagicor.com/2026-08-12-Sagicor-Financial-Reports-Second-Quarter-2026-Results',
                assets: [
                    { kind: 'presentacion', url: 'https://investors.sagicor.com/image/SFC+Results+Presentation+Q2+2026.pdf', source: 'https://investors.sagicor.com/2026-08-12-Sagicor-Financial-Reports-Second-Quarter-2026-Results' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
    'ERF.PA': {
        name: 'Eurazeo',
        section: { url: 'https://www.eurazeo.com/en/shareholders/results-center', labelKey: 'resultsAndReports' },
        events: [
            // Trading update 9M (Eurazeo no publica resultados trimestrales completos).
            // La URL anterior (/sites/default/files/2026-11/...) dio 404 el 2026-12-07. Esta es la que enlaza el centro de
            // resultados (https://www.eurazeo.com/en/shareholders/results-center); el PDF dice "Paris, November 5, 2026" y
            // "Trading Update 9M 2026" (200, application/pdf, leido el 2026-12-07).
            { date: '2026-11-05', period: '9M 2026', url: 'https://media.corporate.eurazeo-aws.com/Q3_2026_eurazeo_press_release_285fd952f6.pdf' },
        ],
        verifiedOn: '2026-12-10',
    },
    SKYH: {
        name: 'Sky Harbour',
        section: { url: 'https://ir.skyharbour.group/events-and-presentations/events/default.aspx', labelKey: 'eventsAndPresentations' },
        events: [
            {
                date: '2026-11-10',
                period: 'T3 2026',
                url: 'https://ir.skyharbour.group/events-and-presentations/events/event-details/2026/Sky-Harbour-2026-Third-Quarter-Earnings-Call-and-Webinar/default.aspx',
                assets: [
                    { kind: 'webcast', url: 'https://events.q4inc.com/attendee/316822008', source: 'https://ir.skyharbour.group/events-and-presentations/events/default.aspx' },
                    // El anuncio oficial: "A replay of the webcast will be available on the
                    // Company's website following the event." (mismo enlace q4inc del webcast).
                    { kind: 'grabacion', url: 'https://events.q4inc.com/attendee/316822008', source: 'https://www.businesswire.com/news/home/20261102283073/en/Sky-Harbour-to-Report-Third-Quarter-2026-Financial-Results-and-Host-Webcast-Investor-Call-on-November-10-2026' },
                ],
            },
        ],
        verifiedOn: '2026-12-10',
    },
};

export type IrLinks = {
    eventPage: { url: string; period: string; assets: IrAsset[] } | null;
    section: { url: string; labelKey: IrSectionLabelKey };
    verifiedOn: string;
};

export type IrLookupOptions = { exchange?: string | null };

/** Nombres de bolsa que el resto del codigo usa para Madrid (BME). Sin importar de ``@/lib``: los scripts de node cargan este fichero. */
const MADRID_EXCHANGE = /^(BME|BOLSA DE MADRID|MCE|XMAD)$/i;

/** Clave del registro para un ticker. El calendario trae los BME sin sufijo (``IBE``) y el registro los guarda como
 *  ``IBE.MC``: se prueba la clave exacta primero y, SOLO si la bolsa del evento es BME, ``<ticker>.MC`` y solo si esa clave
 *  existe. Sin bolsa BME no se aliasa (``RED``/``ENG`` pueden ser otra empresa): sin enlace antes que enlace equivocado. */
export function irRegistryKey(ticker: string, options?: IrLookupOptions): string | null {
    const upper = ticker.trim().toUpperCase();
    if (IR_REGISTRY[upper]) return upper;
    if (upper === '' || upper.includes('.')) return null;
    const exchange = options?.exchange?.trim();
    if (!exchange) return null;
    const isMadrid = MADRID_EXCHANGE.test(exchange);
    const aliased = `${upper}.MC`;
    return isMadrid && IR_REGISTRY[aliased] ? aliased : null;
}

export function irLinksFor(ticker: string, eventDate: string, today: string = isoDayOf(new Date()), options?: IrLookupOptions): IrLinks | null {
    const key = irRegistryKey(ticker, options);
    const entry = key ? IR_REGISTRY[key] : undefined;
    if (!entry) return null;
    const page = entry.events.find((e) => e.date === eventDate);
    return {
        eventPage: page ? { url: page.url, period: page.period, assets: (page.assets ?? []).filter((a) => isAssetActive(a, today)) } : null,
        section: entry.section,
        verifiedOn: entry.verifiedOn,
    };
}

/** Directo oficial verificado del evento: kind 'directo' o, en su defecto, 'webcast'.
 *  Misma regla que el registro: fecha exacta o nada; sin entrada verificada no hay enlace. */
export function irLiveAssetFor(
    ticker: string,
    eventDate: string,
    today: string = isoDayOf(new Date()),
    options?: IrLookupOptions,
): { asset: IrAsset; verifiedOn: string } | null {
    const links = irLinksFor(ticker, eventDate, today, options);
    if (!links) return null;
    const assets = links.eventPage?.assets ?? [];
    const asset = assets.find((a) => a.kind === 'directo') ?? assets.find((a) => a.kind === 'webcast');
    return asset ? { asset, verifiedOn: links.verifiedOn } : null;
}

/** Ultimo evento ya celebrado del registro (fecha <= hoy, el mas reciente). Sin entrada o sin evento pasado: null,
 *  nunca se infiere uno. `today` es AAAA-MM-DD en la zona del llamador. */
export function irLatestPastEventFor(
    ticker: string,
    today: string,
): { event: IrEventPage; section: IrEntry['section']; verifiedOn: string } | null {
    const results = irPastResultsFor(ticker, today);
    return results ? { event: results.event, section: results.section, verifiedOn: results.verifiedOn } : null;
}

/** Último evento sin cambios y anteriores solo si aportan material vigente de otro periodo declarado. */
export function irPastResultsFor(ticker: string, today: string) {
    const entry = IR_REGISTRY[ticker.toUpperCase()];
    if (!entry) return null;
    const [latest, ...older] = entry.events.filter((e) => e.date <= today).sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
    if (!latest) return null;
    const event = { ...latest, assets: (latest.assets ?? []).filter((a) => isAssetActive(a, today)) };
    const periodKey = (period: string) => period.trim().toLowerCase();
    const periods = new Set([periodKey(event.period)]);
    const previous: IrEventPage[] = [];
    for (const earlier of older) {
        // Dos anuncios o webcasts con la misma etiqueta no son dos periodos.
        const period = periodKey(earlier.period);
        if (!period || periods.has(period)) continue;
        const assets = (earlier.assets ?? []).filter((a) => a.kind !== 'directo' && isAssetActive(a, today));
        if (!assets.length) continue;
        periods.add(period);
        previous.push({ ...earlier, assets });
    }
    return { event, previous, section: entry.section, verifiedOn: entry.verifiedOn };
}
