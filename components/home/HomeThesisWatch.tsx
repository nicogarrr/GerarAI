'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, Flag } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useT } from '@/lib/i18n/client';
import { encodedTickerSegment, researchHref } from '@/lib/research/research-href';
import {
  selectThesisWatchTickers,
  sortThesisWatchSummaries,
  summarizeThesisWatch,
  type ThesisWatchSummary,
  type ThesisWatchTimeline,
} from '@/lib/home/thesis-watch-summary';

/** Tope de lecturas por visita: Inicio es una mirada, la ficha es el detalle. */
const MAX_TICKERS = 8;

/**
 * Hitos de tus tesis en Inicio, con la MISMA lectura que pinta la ficha
 * (ThesisWatchPanel en Cambios). Sin hitos ni cambios pendientes no pinta
 * nada: no es una tarjeta vacía más. Cada fila enlaza al ancla de hitos
 * de su ficha, donde se decide mantener/actualizar/descartar.
 */
export default function HomeThesisWatch() {
  const t = useT();
  const [rows, setRows] = useState<ThesisWatchSummary[]>([]);
  // Alcance declarado: cuántas tesis se revisaron de cuántas hay y
  // cuántas lecturas fallaron. Sin esto el tope de lecturas y un fallo
  // suelto hacían que este bloque contara menos tesis que el resto de
  // Inicio sin decir por qué.
  const [scope, setScope] = useState<{ checked: number; total: number; failed: number } | null>(null);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]);
    (async () => {
      try {
        const home = await fetch('/api/home/thesis', { cache: 'no-store', signal });
        if (!home.ok) return;
        const { tickers } = (await home.json()) as { tickers?: string[] | null };
        const { selected, total } = selectThesisWatchTickers(tickers, MAX_TICKERS);
        if (selected.length === 0) return;
        let failed = 0;
        const summaries = await Promise.all(
          selected.map(async (ticker) => {
            try {
              const response = await fetch(
                `/api/companies/${encodedTickerSegment(ticker)}/thesis-watch`,
                { cache: 'no-store', signal },
              );
              if (!response.ok) { failed += 1; return null; }
              return summarizeThesisWatch(ticker, (await response.json()) as ThesisWatchTimeline);
            } catch {
              failed += 1;
              return null;
            }
          }),
        );
        if (active) {
          setRows(sortThesisWatchSummaries(summaries.filter((row): row is ThesisWatchSummary => row !== null)));
          setScope({ checked: selected.length, total, failed });
        }
      } catch {
        // Bloque secundario: un fallo no pinta un «no disponible» falso en
        // Inicio; los hitos siguen en la ficha de cada empresa.
      }
    })();
    return () => { active = false; controller.abort(); };
  }, []);

  const scopeNote = scope && (scope.total > scope.checked || scope.failed > 0);
  if (rows.length === 0 && !scopeNote) return null;
  return (
    <Card className="border-teal-800/60">
      <CardHeader className="border-b border-gray-700/50 pb-3">
        <CardTitle as="h2" className="flex items-center gap-2 text-lg text-gray-100">
          <Flag aria-hidden="true" className="h-5 w-5 text-teal-300" />
          {t('home.thesisWatch.title')}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 pt-4">
        <ul className="space-y-3">
          {rows.map((row) => (
            <li key={row.ticker} className="rounded-lg border border-gray-700 bg-gray-900/40 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-white">{row.ticker}</span>
                <span className="text-xs text-gray-400">
                  {t('home.thesisWatch.version', { version: row.version })}
                  {' · '}
                  {row.itemCount === 1
                    ? t('home.thesisWatch.oneItem')
                    : t('home.thesisWatch.items', { count: row.itemCount })}
                </span>
                {row.pending ? (
                  <span className="rounded border border-amber-700 px-2 py-0.5 text-xs text-amber-200">
                    {row.pendingKind === 'review'
                      ? t('home.thesisWatch.pendingReview')
                      : t('home.thesisWatch.pending')}
                  </span>
                ) : null}
              </div>
              {row.firstLabel ? (
                <p className="mt-2 break-words text-sm leading-relaxed text-gray-300">{row.firstLabel}</p>
              ) : null}
              <Link
                href={researchHref(row.ticker, '?view=fuentes#cambios')}
                className="mt-1 inline-flex min-h-11 items-center gap-1 text-sm text-teal-300 hover:underline"
              >
                {t('home.thesisWatch.open', { ticker: row.ticker })}
                <ArrowRight aria-hidden="true" className="h-4 w-4" />
              </Link>
            </li>
          ))}
        </ul>
        {scopeNote && scope ? (
          <p className="text-xs text-gray-400">
            {scope.total > scope.checked
              ? t('home.thesisWatch.scope', { checked: scope.checked, total: scope.total })
              : null}
            {scope.total > scope.checked && scope.failed > 0 ? ' ' : null}
            {scope.failed > 0
              ? t('home.thesisWatch.unavailable', { count: scope.failed })
              : null}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
