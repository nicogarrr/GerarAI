import type { TaxAssistant as TaxAssistantData } from '@/lib/actions/taxes.actions';
import { ExternalLink } from 'lucide-react';
import { InfoTip } from '@/components/ui/info-tip';

import { isValidDateOnly, type Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';

type T = TranslateFn;

const STATUSES = ['ok', 'atencion', 'bloqueado', 'desconocido', 'pendiente'] as const;
const STEP_IDS = [
    'datos', 'informe_actualizado', 'tipos_de_cambio', 'casillas',
    'revision_manual', 'tme_borrador', 'modelo_720',
] as const;

const TONE: Record<(typeof STATUSES)[number], string> = {
    ok: 'border-emerald-500/40 text-emerald-300',
    atencion: 'border-gray-600/40 text-gray-400',
    bloqueado: 'border-red-500/40 text-red-300',
    desconocido: 'border-gray-600 text-gray-300',
    pendiente: 'border-sky-500/40 text-sky-300',
};

const AEAT_INFO = 'https://sede.agenciatributaria.gob.es/Sede/todas-gestiones/impuestos-tasas/declaraciones-informativas/';
const FORM_720 = AEAT_INFO + 'modelo-720-decla_____sobre-bienes-derechos-extranjero_/';

// La guía puede cambiar el orden o incluir más fuentes: no asignarles un
// modelo por su posición. Se conserva el enlace completo que entrega la API.
function guideSourceLabel(url: string, index: number, t: T) {
    switch (url.split(/[?#]/, 1)[0]) {
        case FORM_720 + 'plazos-presentacion.html':
            return t('taxes.assistant.guide720.deadlines720');
        case FORM_720 + 'preguntas-frecuentes/frecuencia-presentacion-declaracion.html':
            return t('taxes.assistant.guide720.frequency720');
        case AEAT_INFO + 'modelo-721-decla-sobre-monedas-extranjero/preguntas-frecuentes-sobre-modelo-721/plazo-presentacion-modelo-721.html':
            return t('taxes.assistant.guide720.deadline721');
        default:
            return t('taxes.assistant.guide720.otherSource', { number: index + 1 });
    }
}

/** Etiquetas con claves literales: así check-i18n ve que se usan. */
function labels(t: T) {
    return {
        overall: {
            ok: t('taxes.assistant.overall.ok'),
            atencion: t('taxes.assistant.overall.atencion'),
            bloqueado: t('taxes.assistant.overall.bloqueado'),
            desconocido: t('taxes.assistant.overall.desconocido'),
            pendiente: t('taxes.assistant.overall.pendiente'),
        },
        status: {
            ok: t('taxes.assistant.status.ok'),
            atencion: t('taxes.assistant.status.atencion'),
            bloqueado: t('taxes.assistant.status.bloqueado'),
            desconocido: t('taxes.assistant.status.desconocido'),
            pendiente: t('taxes.assistant.status.pendiente'),
        },
        queueSources: {
            ventas: t('taxes.assistant.queue.sources.ventas'),
            tipos_de_cambio: t('taxes.assistant.queue.sources.tipos_de_cambio'),
            caja: t('taxes.assistant.queue.sources.caja'),
            compras: t('taxes.assistant.queue.sources.compras'),
            doble_imposicion: t('taxes.assistant.queue.sources.doble_imposicion'),
            intereses: t('taxes.assistant.queue.sources.intereses'),
            duplicados: t('taxes.assistant.queue.sources.duplicados'),
            sin_clasificar: t('taxes.assistant.queue.sources.sin_clasificar'),
        } as Record<string, string>,
        details: {
            datos_ok: t('taxes.assistant.detail.datos_ok'),
            datos_pendiente: t('taxes.assistant.detail.datos_pendiente'),
            datos_desconocido: t('taxes.assistant.detail.datos_desconocido'),
            informe_actualizado_atencion: t('taxes.assistant.detail.informe_actualizado_atencion'),
            informe_actualizado_pendiente: t('taxes.assistant.detail.informe_actualizado_pendiente'),
            informe_actualizado_ok: t('taxes.assistant.detail.informe_actualizado_ok'),
            informe_actualizado_desconocido: t('taxes.assistant.detail.informe_actualizado_desconocido'),
            tipos_de_cambio_atencion: t('taxes.assistant.detail.tipos_de_cambio_atencion'),
            tipos_de_cambio_ok: t('taxes.assistant.detail.tipos_de_cambio_ok'),
            tipos_de_cambio_desconocido: t('taxes.assistant.detail.tipos_de_cambio_desconocido'),
            casillas_ok: t('taxes.assistant.detail.casillas_ok'),
            revision_manual_atencion: t('taxes.assistant.detail.revision_manual_atencion'),
            revision_manual_ok: t('taxes.assistant.detail.revision_manual_ok'),
            revision_manual_desconocido: t('taxes.assistant.detail.revision_manual_desconocido'),
            tme_borrador_pendiente: t('taxes.assistant.detail.tme_borrador_pendiente'),
            tme_borrador_ok: t('taxes.assistant.detail.tme_borrador_ok'),
            modelo_720_atencion: t('taxes.assistant.detail.modelo_720_atencion'),
            modelo_720_desconocido: t('taxes.assistant.detail.modelo_720_desconocido'),
            modelo_720_ok: t('taxes.assistant.detail.modelo_720_ok'),
            sin_operaciones: t('taxes.assistant.detail.sin_operaciones'),
        } as Record<string, string>,
        queueReasons: {
            over_sell: t('taxes.assistant.queue.reasons.over_sell'),
            cost_unknown: t('taxes.assistant.queue.reasons.cost_unknown'),
            cancelled_lot: t('taxes.assistant.queue.reasons.cancelled_lot'),
            missing_fx: t('taxes.assistant.queue.reasons.missing_fx'),
            ambiguous_cash: t('taxes.assistant.queue.reasons.ambiguous_cash'),
            zero_cost_buys: t('taxes.assistant.queue.reasons.zero_cost_buys'),
            pending_split: t('taxes.assistant.queue.reasons.pending_split'),
            mixed_currency: t('taxes.assistant.queue.reasons.mixed_currency'),
            duplicate_movements: t('taxes.assistant.queue.reasons.duplicate_movements'),
            unclassified_rows: t('taxes.assistant.queue.reasons.unclassified_rows'),
        } as Record<string, string>,
        queueTitle: t('taxes.assistant.queue.title'),
        queueEmpty: t('taxes.assistant.queue.empty'),
        guideTitle: t('taxes.assistant.guide720.title'),
        guideUnknown: t('taxes.assistant.guide720.unknown'),
        guideOver: t('taxes.assistant.guide720.over'),
        guideSources: t('taxes.assistant.guide720.sources'),
        guidePoints: {
            threshold_per_category: t('taxes.assistant.guide720.p_threshold_per_category'),
            custody_declared_by_user: t('taxes.assistant.guide720.p_custody_declared_by_user'),
            deadline: t('taxes.assistant.guide720.p_deadline'),
            repeat_20k: t('taxes.assistant.guide720.p_repeat_20k'),
            modelo_721_not_evaluated: t('taxes.assistant.guide720.p_modelo_721_not_evaluated'),
        } as Record<string, string>,
        guideCategories: {
            valores: t('taxes.assistant.guide720.c_valores'),
            cuentas: t('taxes.assistant.guide720.c_cuentas'),
            inmuebles: t('taxes.assistant.guide720.c_inmuebles'),
        } as Record<string, string>,
        queueNotEvaluated: t('taxes.assistant.queue.notEvaluated'),
        calendarTitle: t('taxes.assistant.calendar.title'),
        calendarDisclaimer: t('taxes.assistant.calendar.disclaimer'),
        calendarMilestones: {
            cierre_ejercicio: t('taxes.assistant.calendar.milestones.cierre_ejercicio'),
            modelo_720: t('taxes.assistant.calendar.milestones.modelo_720'),
            campana_renta: t('taxes.assistant.calendar.milestones.campana_renta'),
        } as Record<string, string>,
        calendarStatus: {
            pasado: t('taxes.assistant.calendar.status.pasado'),
            en_curso: t('taxes.assistant.calendar.status.en_curso'),
            proximo: t('taxes.assistant.calendar.status.proximo'),
            sin_fecha_oficial: t('taxes.assistant.calendar.status.sin_fecha_oficial'),
        } as Record<string, string>,
        calendarChecklist: {
            revisar_cosecha: t('taxes.assistant.calendar.checklist.revisar_cosecha'),
            no_recomprar_2_meses: t('taxes.assistant.calendar.checklist.no_recomprar_2_meses'),
            arrastres_que_caducan: t('taxes.assistant.calendar.checklist.arrastres_que_caducan'),
            guardar_extracto_cierre: t('taxes.assistant.calendar.checklist.guardar_extracto_cierre'),
            revisar_modelo_720: t('taxes.assistant.calendar.checklist.revisar_modelo_720'),
            contrastar_borrador_aeat: t('taxes.assistant.calendar.checklist.contrastar_borrador_aeat'),
            domiciliacion_a_ingresar: t('taxes.assistant.calendar.checklist.domiciliacion_a_ingresar'),
        } as Record<string, string>,
        steps: {
            datos: t('taxes.assistant.steps.datos'),
            informe_actualizado: t('taxes.assistant.steps.informe_actualizado'),
            tipos_de_cambio: t('taxes.assistant.steps.tipos_de_cambio'),
            casillas: t('taxes.assistant.steps.casillas'),
            revision_manual: t('taxes.assistant.steps.revision_manual'),
            tme_borrador: t('taxes.assistant.steps.tme_borrador'),
            modelo_720: t('taxes.assistant.steps.modelo_720'),
        } as Record<(typeof STEP_IDS)[number], string>,
    };
}

const isStatus = (value: unknown): value is (typeof STATUSES)[number] =>
    typeof value === 'string' && (STATUSES as readonly string[]).includes(value);

/**
 * Pasos del asistente de la renta. Presentacional: no calcula nada. Un estado
 * o paso desconocido para esta versión se muestra como «sin datos», nunca
 * como correcto. `assistant = null` es «no disponible», no «todo en orden».
 */
export default function TaxAssistant({ assistant, t, formatUserDate }: {
    assistant: TaxAssistantData | null;
    t: T;
    formatUserDate: Formatters['formatUserDate'];
}) {
    // Los plazos y las fechas del libro son días civiles, no instantes.
    const dateLabel = (value: unknown) => isValidDateOnly(value) ? formatUserDate(value) : '';
    const L = labels(t);
    const header = (
        <>
            <h2 className="text-lg font-semibold tracking-tight text-gray-100">{t('taxes.assistant.title')}</h2>
            <p className="mt-1 text-sm text-gray-400">{t('taxes.assistant.description')}</p>
        </>
    );
    if (!assistant || !Array.isArray(assistant.steps)) {
        return (
            <section data-testid="tax-assistant" className="rounded-lg border border-gray-800 bg-surface-1 p-4">
                {header}
                <p role="status" className="mt-3 text-sm text-gray-300">{t('taxes.assistant.unavailable')}</p>
            </section>
        );
    }
    const queueIsList = Array.isArray(assistant.review_queue);
    const queue = queueIsList ? assistant.review_queue ?? [] : [];
    const reviewOk = (assistant.steps ?? []).some((s) => s.id === 'revision_manual' && s.status === 'ok');
    const guide = assistant.guide_720 && typeof assistant.guide_720 === 'object'
        && (assistant.guide_720.status === 'atencion' || assistant.guide_720.status === 'desconocido')
        ? assistant.guide_720 : null;
    const guideCategories = Array.isArray(guide?.categories) ? guide.categories.filter((c) => typeof c === 'string') : [];
    const guideList = guideCategories.map((c) => L.guideCategories[c] ?? c).join(', ');
    const guidePoints = (Array.isArray(guide?.points) ? guide.points : []).filter((c) => typeof c === 'string' && c in L.guidePoints);
    const guideSources = (Array.isArray(guide?.sources) ? guide.sources : []).filter(
        (u) => typeof u === 'string' && u.startsWith('https://sede.agenciatributaria.gob.es/'),
    );
    const win = guide?.filing_window;
    const guideFrom = dateLabel(win?.from);
    const guideTo = dateLabel(win?.to);
    const guideWindow = guideFrom && guideTo ? { from: guideFrom, to: guideTo } : null;
    const overall = isStatus(assistant.overall) ? assistant.overall : 'desconocido';
    const calendar = assistant.calendar && Array.isArray(assistant.calendar.milestones)
        ? assistant.calendar : null;
    const calendarAlerts = new Set(Array.isArray(calendar?.alerts) ? calendar.alerts : []);
    return (
        <section data-testid="tax-assistant" className="rounded-lg border border-gray-800 bg-surface-1 p-4">
            {header}
            <p className={`mt-3 inline-block rounded-full border px-3 py-1 text-xs font-semibold ${TONE[overall]}`}>
                {L.overall[overall]}
            </p>
            <ol className="mt-3 flex flex-col gap-2">
                {assistant.steps.map((step) => {
                    const known = (STEP_IDS as readonly string[]).includes(step.id);
                    const status = isStatus(step.status) ? step.status : 'desconocido';
                    return (
                        <li key={step.id} data-step={step.id} data-status={status}
                            className={status === 'bloqueado'
                                ? 'flex items-center justify-between gap-2 rounded-md border border-red-500/30 px-3 py-1.5'
                                : 'flex flex-col gap-1 rounded-md border border-gray-800 px-3 py-2 sm:flex-row sm:items-start sm:justify-between'}>
                            <div className="min-w-0">
                                <p className="text-sm font-medium text-gray-100">
                                    {known ? L.steps[step.id as (typeof STEP_IDS)[number]] : step.id}
                                    {typeof step.count === 'number' ? ` (${step.count})` : ''}
                                    {status === 'bloqueado' ? (
                                        <>{' · '}<span className="text-xs font-normal text-gray-400">{L.details[(step.code ?? '').replace('.', '_')] ?? step.detail}</span></>
                                    ) : null}
                                </p>
                                {status !== 'bloqueado' ? (
                                    <p className="text-xs text-gray-400">{L.details[(step.code ?? '').replace('.', '_')] ?? step.detail}</p>
                                ) : null}
                            </div>
                            <span className={`shrink-0 rounded-full border px-2 py-0.5 text-xs ${TONE[status]}`}>
                                {L.status[status]}
                            </span>
                        </li>
                    );
                })}
            </ol>
            {guide ? (
                <div data-testid="guide-720" data-status={guide.status} className="mt-4 rounded-md border border-gray-800 px-3 py-2">
                    <h3 className="text-sm font-semibold text-gray-100">{L.guideTitle}</h3>
                    <p className="mt-1 text-xs text-gray-300">{guide.status === 'atencion' ? L.guideOver : L.guideUnknown}</p>
                    {guideCategories.length > 0 ? (
                        <p className="mt-1 text-xs text-gray-400">
                            {guide.status === 'atencion'
                                ? t('taxes.assistant.guide720.categories', { list: guideList })
                                : t('taxes.assistant.guide720.categories_unknown', { list: guideList })}
                        </p>
                    ) : null}
                    {guideWindow ? (
                        <p className="mt-1 text-xs text-gray-400">{t('taxes.assistant.guide720.window', guideWindow)}</p>
                    ) : null}
                    <ul className="mt-2 flex list-disc flex-col gap-1 pl-4 text-xs text-gray-400">
                        {guidePoints.map((code) => (
                            <li key={code} data-point={code}>{L.guidePoints[code]}</li>
                        ))}
                    </ul>
                    {guideSources.length > 0 ? (
                        <div className="mt-3 border-t border-gray-700/60 pt-3">
                            <p className="text-sm font-medium text-gray-300">{L.guideSources}</p>
                            <div className="mt-1 grid gap-1 sm:grid-cols-3">
                                {guideSources.map((url, index) => (
                                    <a
                                        key={url}
                                        href={url}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="flex min-h-11 min-w-11 items-center justify-between gap-2 rounded-md px-2 text-sm text-teal-300 underline underline-offset-4 hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-teal-300"
                                    >
                                        {guideSourceLabel(url, index, t)}
                                        <ExternalLink aria-hidden="true" className="size-4 shrink-0" />
                                    </a>
                                ))}
                            </div>
                        </div>
                    ) : null}
                </div>
            ) : null}

            {calendar ? (
                <div data-testid="tax-calendar" className="mt-4 rounded-md border border-gray-800 px-3 py-2">
                    <h3 className="flex items-center gap-1 text-sm font-semibold text-gray-100">{L.calendarTitle}<InfoTip label={L.calendarTitle}><p>{L.calendarDisclaimer}</p></InfoTip></h3>
                    <ul className="mt-2 flex flex-col gap-2">
                        {calendar.milestones.map((m) => {
                            const from = dateLabel(m.starts_on);
                            const to = dateLabel(m.ends_on);
                            const sellBy = dateLabel(m.sell_by);
                            const debitBy = dateLabel(m.domiciliacion_hasta);
                            const secondPayment = dateLabel(m.segundo_plazo);
                            return (
                                <li key={m.id} data-milestone={m.id} data-status={m.status}
                                    className={`rounded-md border px-3 py-2 text-xs ${calendarAlerts.has(m.id) ? 'border-gray-600/50 text-gray-200' : 'border-gray-800 text-gray-300'}`}>
                                    <span className="font-semibold text-gray-100">{L.calendarMilestones[m.id] ?? m.id}</span>
                                    {' · '}{L.calendarStatus[m.status] ?? m.status}
                                    {from && to ? (
                                        <span className="block text-gray-400">
                                            {t('taxes.assistant.calendar.window', { from, to })}
                                            {typeof m.days_to_end === 'number' && m.status === 'en_curso'
                                                ? ` · ${t('taxes.assistant.calendar.daysToEnd', { days: m.days_to_end })}` : ''}
                                            {typeof m.days_to_start === 'number' && m.status === 'proximo'
                                                ? ` · ${t('taxes.assistant.calendar.daysToStart', { days: m.days_to_start })}` : ''}
                                        </span>
                                    ) : (
                                        <span className="block text-gray-400">{m.starts_on || m.ends_on ? t('common.na') : t('taxes.assistant.calendar.habitual')}</span>
                                    )}
                                    {sellBy ? (
                                        <span className="block text-gray-400">{t('taxes.assistant.calendar.sellBy', { date: sellBy })}</span>
                                    ) : null}
                                    {debitBy && secondPayment ? (
                                        <span className="block text-gray-400">
                                            {t('taxes.assistant.calendar.domiciliacion', { date: debitBy, segundo: secondPayment })}
                                        </span>
                                    ) : null}
                                </li>
                            );
                        })}
                    </ul>
                    <ul className="mt-2 flex list-disc flex-col gap-1 pl-4 text-xs text-gray-400">
                        {(Array.isArray(calendar.checklist) ? calendar.checklist : [])
                            .filter((c) => c.code in L.calendarChecklist)
                            .map((c) => (
                                <li key={c.code} data-check={c.code} data-status={c.status}>{L.calendarChecklist[c.code]}</li>
                            ))}
                    </ul>
                </div>
            ) : null}
            <h3 className="mt-4 text-sm font-semibold text-gray-100">{L.queueTitle}</h3>
            {queue.length === 0 ? (
                <p className="mt-1 text-xs text-gray-400">{queueIsList && reviewOk ? L.queueEmpty : L.queueNotEvaluated}</p>
            ) : (
                <ul data-testid="review-queue" className="mt-2 flex flex-col gap-2">
                    {queue.map((item, index) => (
                        <li key={`${item.source}-${item.kind}-${item.ticker ?? ''}-${item.date ?? ''}-${index}`}
                            data-source={item.source}
                            className="rounded-md border border-gray-800 px-3 py-2 text-xs text-gray-300">
                            <span className="font-semibold text-gray-100">
                                {L.queueSources[item.source] ?? item.source}
                                {[item.ticker, item.country, dateLabel(item.date), item.currency].filter(Boolean).map((v) => ` · ${v}`).join('')}
                            </span>
                            <span className="block text-gray-400">{L.queueReasons[item.kind] ?? item.reason}</span>
                        </li>
                    ))}
                </ul>
            )}
        </section>
    );
}
