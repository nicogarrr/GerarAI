/**
 * Informe SOLO LECTURA de huecos de "material posterior" en lib/ir-registry.ts.
 *
 * Lista los eventos YA PASADOS (fecha < hoy) que tienen directo/webcast verificado
 * pero ningun enlace a grabacion ni transcripcion. Es una lista de donde tiene que
 * mirar la revision humana, no una afirmacion de que el material exista: ausencia en
 * el registro != "no publicado". No abre ninguna URL ni escribe nada.
 *
 * Uso: npm run report:ir-post-event-gaps [-- AAAA-MM-DD]
 */
import { basename } from 'node:path';

// @ts-expect-error TS5097: node --experimental-strip-types exige la extension explicita.
import { IR_REGISTRY } from '../lib/ir-registry.ts';

const LIVE = new Set(['directo', 'webcast']);
const POST = new Set(['grabacion', 'transcripcion']);

/** Fecha ISO valida AAAA-MM-DD o null (nunca se compara una cadena rara como fecha). */
function isoDay(value) {
    return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) ? value : null;
}

export function postEventGaps(registry, today) {
    const day = isoDay(today);
    if (!day) throw new Error('today debe ser AAAA-MM-DD');
    const counts = { eventos: 0, pasados: 0, futuros: 0, fecha_ilegible: 0, pasados_sin_material: 0, pasados_con_directo: 0, pasados_con_grabacion: 0, pasados_con_transcripcion: 0 };
    const huecos = [];
    for (const ticker of Object.keys(registry).sort()) {
        for (const event of registry[ticker].events) {
            counts.eventos += 1;
            const date = isoDay(event.date);
            if (!date) {
                counts.fecha_ilegible += 1;
                continue;
            }
            if (date >= day) {
                counts.futuros += 1;
                continue;
            }
            counts.pasados += 1;
            const kinds = new Set((event.assets ?? []).map((a) => a.kind));
            if (kinds.size === 0) counts.pasados_sin_material += 1;
            const live = [...kinds].some((k) => LIVE.has(k));
            const post = [...kinds].filter((k) => POST.has(k));
            if (live) counts.pasados_con_directo += 1;
            if (kinds.has('grabacion')) counts.pasados_con_grabacion += 1;
            if (kinds.has('transcripcion')) counts.pasados_con_transcripcion += 1;
            if (live && post.length === 0) huecos.push({ ticker, date, period: event.period, page: event.url });
        }
    }
    return { today: day, ...counts, huecos_directo_sin_material_posterior: huecos.length, huecos };
}

const isMain = Boolean(process.argv[1]) && import.meta.url.endsWith(basename(process.argv[1]));
if (isMain) {
    const today = process.argv[2] ?? new Date().toISOString().slice(0, 10);
    console.log(JSON.stringify(postEventGaps(IR_REGISTRY, today), null, 2));
}
