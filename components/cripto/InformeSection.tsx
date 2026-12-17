import Link from 'next/link';
import type { CriptoInformeResult } from '@/lib/actions/cripto.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

type Fmt = { percent: (pct: string) => string };

// El servicio desplegado aún devuelve este aviso en español, sin un campo
// de umbral. Sólo traducimos este formato exacto y contrastamos su total.
function paperNotice(data: CriptoInformeResult, ti: TiFn): string | null {
    const raw = data.aviso?.trim();
    if (!raw) return null;
    const match = /^Muestra insuficiente: (\d+) trades cerrados; los rendimientos se muestran a partir de (\d+)\.$/.exec(raw);
    if (!match) return raw;
    const closed = Number(match[1]);
    const minimum = Number(match[2]);
    return Number.isSafeInteger(closed) && Number.isSafeInteger(minimum) && closed === data.cerrados && closed > 0 && minimum > closed
        ? ti('markets.cripto.paperInsufficientSample', { closed, minimum })
        : ti('markets.cripto.paperInsufficientSampleUnknown');
}

export function InformeSection({ data, ti = esT, fmt, retryAllowed = true }: { data: CriptoInformeResult | null; ti?: TiFn; fmt: Fmt; retryAllowed?: boolean }) {
    const nd = ti('markets.cripto.paperNoData');
    const notice = data === null ? null : paperNotice(data, ti);
    const conCerrados = data !== null && (data.cerrados ?? 0) > 0;
    return (
        <section aria-labelledby="cripto-informe-title">
            <h2 id="cripto-informe-title" className="text-xl font-semibold text-gray-100">
                {ti('markets.cripto.paperTitle')}
            </h2>
            {data !== null && data.status !== 'restricted' ? (
                <p className="mt-1 text-xs text-gray-400">{ti('markets.cripto.paperNote')}</p>
            ) : null}
            {data === null || data.status === 'restricted' ? (
                <div role="status" className="mt-1 text-sm text-gray-400">
                    <p>
                        {data !== null && data.status === 'restricted'
                            ? ti('markets.cripto.paperRestricted')
                            : ti('markets.cripto.paperUnavailable')}
                    </p>
                    {retryAllowed && data === null ? (
                        <Link href="/cripto" className="mt-2 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                            {ti('common.actions.retry')}
                        </Link>
                    ) : null}
                </div>
            ) : (
                <>
                {notice ? (
                    <p role="status" className="mt-2 text-xs text-gray-500">
                        {notice}
                    </p>
                ) : null}
                <dl className="mt-4 grid grid-cols-2 gap-2 text-sm text-gray-200 sm:grid-cols-4">
                    <div>
                        <dt className="text-xs text-gray-400">{ti('markets.cripto.paperOpen')}</dt>
                        <dd>{data.abiertos ?? 0}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-400">{ti('markets.cripto.paperClosed')}</dt>
                        <dd>{data.cerrados ?? 0}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-400">{ti('markets.cripto.paperAvgPnl')}</dt>
                        {/* El backend serializa el Decimal con punto y 6 decimales
                            («-0.804000»): se formatea, nunca en crudo. */}
                        <dd>{conCerrados && data.pnl_medio_pct != null ? fmt.percent(data.pnl_medio_pct) : nd}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-400">{ti('markets.cripto.paperWinRate')}</dt>
                        <dd>{conCerrados && data.win_rate_pct != null ? fmt.percent(data.win_rate_pct) : nd}</dd>
                    </div>
                </dl>
                </>
            )}
        </section>
    );
}
