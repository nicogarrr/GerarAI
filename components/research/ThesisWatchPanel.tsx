'use client';

import { useEffect, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Panel } from '@/components/ui/panel';
import { useT } from '@/lib/i18n/client';

type WatchItem = {
  id: number;
  kind: string;
  label: string;
  expected_window: string | null;
  state: string;
  source_quote: string;
  depends_on: string | null;
};

type WatchEvent = {
  id: number;
  kind: string | null;
  label: string | null;
  assumption: string | null;
  relation: string;
  quote: string;
  source_url: string | null;
  observed_date: string | null;
  state_before: string;
  state_after: string;
  decision: string | null;
};

type WatchTimeline = {
  enabled: boolean;
  thesis_version: number | null;
  items: WatchItem[];
  events: WatchEvent[];
  pending_change: boolean;
  note: string | null;
  position: { held: boolean; label: string } | null;
};

const KIND_KEYS = {
  produccion: 'labels.eventTypes.produccion',
  lanzamiento: 'labels.eventTypes.lanzamiento',
  permiso: 'labels.eventTypes.permiso',
  capacidad: 'labels.eventTypes.capacidad',
  cliente: 'labels.eventTypes.cliente',
  financiacion: 'labels.eventTypes.financiacion',
} as const;

const STATE_CLASS: Record<string, string> = {
  confirmado: 'bg-emerald-500/10 text-emerald-300',
  cumplido: 'bg-emerald-500/10 text-emerald-300',
  en_plazo: 'bg-sky-500/10 text-sky-300',
  retrasado: 'bg-amber-500/10 text-amber-200',
  contradicho: 'bg-red-500/10 text-red-300',
  sin_datos: 'bg-gray-800 text-gray-300',
};

/**
 * Hitos de la tesis (tesis viva al día): estado + supuesto publicado por
 * hito y línea temporal «qué cambió desde la publicación», con cita exacta,
 * fuente, peso en cartera y decisión que termina el recorrido. Con el flag
 * apagado y sin hitos, no pinta nada.
 */
export function ThesisWatchPanel({ ticker }: { ticker: string }) {
  const t = useT();
  const [data, setData] = useState<WatchTimeline | null>(null);
  const [decided, setDecided] = useState<Record<number, string>>({});
  const [error, setError] = useState(false);

  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    fetch(`/api/companies/${encodeURIComponent(ticker)}/thesis-watch`, {
      cache: 'no-store',
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
    })
      .then((response) => (response.ok ? (response.json() as Promise<WatchTimeline>) : null))
      .then((value) => { if (!disposed) setData(value); })
      .catch(() => { if (!disposed) setData(null); });
    return () => { disposed = true; controller.abort(); };
  }, [ticker]);

  if (!data || data.thesis_version == null) return null;
  if (!data.enabled && data.items.length === 0) return null;

  const decide = async (eventId: number, decision: 'mantener' | 'actualizar' | 'descartar') => {
    setError(false);
    try {
      const response = await fetch(
        `/api/companies/${encodeURIComponent(ticker)}/thesis-watch/events/${eventId}/decision`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ decision, actor: 'user' }),
        },
      );
      if (!response.ok) throw new Error('decision failed');
      setDecided((prev) => ({ ...prev, [eventId]: decision }));
    } catch {
      setError(true);
    }
  };

  return (
    <Panel title={t('research.thesisWatch.heading')}>
      <p className="text-sm text-gray-400">
        {t('research.thesisWatch.sincePublished', { version: data.thesis_version })}
        {data.pending_change ? (
          <Badge className="ml-2 bg-amber-500/10 text-amber-200">
            {t('research.thesisWatch.pending')}
          </Badge>
        ) : null}
      </p>
      <p className="mt-1 text-xs text-gray-500">
        {t('research.thesisWatch.position')}:{' '}
        {data.position?.held ? data.position.label : t('research.thesisWatch.noPosition')}
      </p>

      {data.items.length === 0 ? (
        <p className="mt-3 text-sm text-gray-400">
          {t('research.thesisWatch.noItems', { version: data.thesis_version })}
        </p>
      ) : (
        <ul className="mt-3 space-y-2">
          {data.items.map((item) => (
            <li key={item.id} className="rounded-lg border border-gray-800 px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-gray-200">{item.label}</span>
                <Badge className={STATE_CLASS[item.state] ?? STATE_CLASS.sin_datos}>
                  {item.state}
                </Badge>
                <span className="text-xs text-gray-500">{item.kind in KIND_KEYS ? t(KIND_KEYS[item.kind as keyof typeof KIND_KEYS]) : item.kind}</span>
                {item.expected_window ? (
                  <span className="text-xs text-gray-500">
                    {t('research.thesisWatch.expectedWindow')}: {item.expected_window}
                  </span>
                ) : null}
                {item.depends_on ? (
                  <span className="text-xs text-gray-500">
                    {t('research.thesisWatch.dependsOn', { kind: item.depends_on })}
                  </span>
                ) : null}
              </div>
              <p className="mt-1 text-xs text-gray-400">
                {t('research.thesisWatch.assumption')}: «{item.source_quote}»
              </p>
            </li>
          ))}
        </ul>
      )}

      {data.events.length === 0 ? (
        <p className="mt-3 text-sm text-gray-400">{t('research.thesisWatch.noChanges')}</p>
      ) : (
        <ol className="mt-4 space-y-3 border-l border-gray-800 pl-4">
          {data.events.map((event) => {
            const decision = decided[event.id] ?? event.decision;
            return (
              <li key={event.id} className="relative">
                <p className="text-sm text-gray-200">
                  {event.observed_date ? `${event.observed_date} · ` : ''}
                  {event.label} · {event.relation} ({event.state_before} → {event.state_after})
                </p>
                {event.assumption ? (
                  <p className="mt-0.5 text-xs text-gray-500">
                    {t('research.thesisWatch.assumption')}: «{event.assumption}»
                  </p>
                ) : null}
                <blockquote className="mt-1 border-l-2 border-teal-500/40 pl-2 text-sm text-gray-300">
                  <span className="text-xs text-gray-500">{t('research.thesisWatch.evidence')}: </span>«{event.quote}»
                </blockquote>
                {event.source_url && /^https:\/\//.test(event.source_url) ? (
                  <a
                    href={event.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-1 inline-block text-xs text-teal-400 underline"
                  >
                    {t('research.thesisWatch.source')}
                  </a>
                ) : null}
                {decision ? (
                  <p className="mt-1 text-xs text-emerald-300">
                    {t('research.thesisWatch.decided', { decision })}
                  </p>
                ) : (
                  <div className="mt-2 flex flex-wrap gap-2">
                    <button type="button" onClick={() => decide(event.id, 'mantener')}
                      className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-200">
                      {t('research.thesisWatch.keep')}
                    </button>
                    <button type="button" onClick={() => decide(event.id, 'actualizar')}
                      className="rounded-md border border-teal-600 px-2 py-1 text-xs text-teal-200">
                      {t('research.thesisWatch.update', { version: (data.thesis_version ?? 0) + 1 })}
                    </button>
                    <button type="button" onClick={() => decide(event.id, 'descartar')}
                      className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-400">
                      {t('research.thesisWatch.discard')}
                    </button>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
      {error ? <p className="mt-2 text-xs text-red-300">{t('research.thesisWatch.error')}</p> : null}
    </Panel>
  );
}
