'use client';

import { safeAssistantSourceUrl as safeSourceUrl } from '@/lib/research/assistant-contract';
import Link from 'next/link';
import IntentLink from '@/components/layout/IntentLink';
import { useState, type ReactNode } from 'react';
import { useFormat, useT } from '@/lib/i18n/client';

type Candidate = {
  ticker: string;
  company_name: string | null;
  direction: 'beneficiada' | 'perjudicada' | 'incierta';
  exposure: { field: string; value: string };
  causal_chain: { cause: string; effect: string }[];
};
type SecondOrder = {
  status: 'hipótesis_no_verificadas' | 'sin_datos';
  mode: 'determinista' | 'llm';
  candidates: Candidate[];
  graph?: Graph;
};
type GraphStake = {
  accession_number: string;
  percent_of_class: number | null;
  aggregate_shares: number | null;
  filing_date: string | null;
  report_date: string | null;
  securities_class_title: string;
  source_url?: string | null;
};
type GraphStep = { edge_type: string; classification: string; stakes?: GraphStake[]; provenance?: string | null; date?: string | null };
type GraphCandidate = { company_id: number | null; node_key?: string; label: string | null; ticker?: string | null; path: GraphStep[] };
type Graph = { status: string; observed_filings: GraphCandidate[]; discovery_candidates: GraphCandidate[] };
type Load = { state: 'idle' } | { state: 'loading' } | { state: 'error' } | { state: 'ready'; data: SecondOrder };

const GROUPS = [
  { key: 'beneficiada', labelKey: 'research.flow.second.benefited' },
  { key: 'perjudicada', labelKey: 'research.flow.second.harmed' },
  { key: 'incierta', labelKey: 'research.flow.second.uncertain' },
] as const;
const PER_GROUP = 8;
const GRAPH_COMPANY_LINK = 'inline-flex min-h-11 min-w-11 max-w-full items-center font-semibold underline underline-offset-2 hover:text-teal-200 sm:min-h-0 sm:min-w-0';

/**
 * Único desplegable por fila de noticia: el contexto de la fuente (children,
 * server-rendered) y los efectos de segundo orden (carga perezosa al abrir).
 */
export function NewsSecondOrder({ eventId, summary, subjectTicker, children }: { eventId: number; summary: string; subjectTicker?: string | null; children?: ReactNode }) {
  const t = useT();
  const fmt = useFormat();
  // RM-22: fechas completas con el formateador del locale; parciales, tal cual.
  const dateOf = (value: string) => (/^\d{4}-\d{2}-\d{2}$/.test(value) ? fmt.formatMarketDate(value, undefined, value) : value);
  const [load, setLoad] = useState<Load>({ state: 'idle' });
  const [llmState, setLlmState] = useState<'idle' | 'loading' | 'error'>('idle');

  const parse = async (res: Response) => {
    const data = res.ok ? ((await res.json()) as SecondOrder) : null;
    return data && Array.isArray(data.candidates) ? data : null;
  };

  async function fetchOnce() {
    if (load.state !== 'idle' && load.state !== 'error') return;
    setLoad({ state: 'loading' });
    try {
      // Abrir el desplegable solo pide el camino determinista (coste cero, sin
      // llamada al modelo): grafo observado, descubrimiento y reglas.
      const deterministic = await parse(await fetch(`/api/news/${eventId}/second-order?llm=0`, { signal: AbortSignal.timeout(58_000) }));
      setLoad(deterministic ? { state: 'ready', data: deterministic } : { state: 'error' });
    } catch {
      setLoad({ state: 'error' });
    }
  }

  async function fetchLlm() {
    if (llmState === 'loading') return;
    setLlmState('loading');
    try {
      // Acción explícita del usuario: única vía que consume cuota de modelo.
      // Si falla, el panel determinista ya renderizado no se oculta.
      const llm = await parse(await fetch(`/api/news/${eventId}/second-order`, { signal: AbortSignal.timeout(58_000) }));
      if (llm) {
        setLoad({ state: 'ready', data: llm });
        setLlmState('idle');
      } else {
        setLlmState('error');
      }
    } catch {
      setLlmState('error');
    }
  }

  const llmButton = load.state === 'ready' && load.data.mode !== 'llm' ? (
    <button type="button" className="ml-2 min-h-11 text-teal-300 underline hover:text-teal-200" disabled={llmState === 'loading'} onClick={() => void fetchLlm()}>
      {llmState === 'loading' ? t('research.flow.second.loading') : t('research.flow.second.llmAction')}
    </button>
  ) : null;
  // Fallo del modelo (acción opcional y medida): copia propia, NUNCA la de
  // reabrir — cerrar y abrir no repite la llamada con cuota; solo el botón lo
  // reintenta, como acción explícita. La copia de reabrir (`error`) queda
  // reservada al fallo de la ruta inicial, donde reabrir sí reintenta.
  const llmError = llmState === 'error' ? <span className="ml-2 text-gray-500">{t('research.flow.second.errorModel')}</span> : null;

  return (
    <details className="mt-2 text-xs text-gray-400" onToggle={(event) => { if ((event.currentTarget as HTMLDetailsElement).open) void fetchOnce(); }}>
      <summary className="min-h-11 cursor-pointer py-2 text-teal-300">{summary}</summary>
      {children}
      {load.state === 'loading' ? <p className="mt-1" role="status">{t('research.flow.second.loading')}</p> : null}
      {load.state === 'error' ? <p className="mt-1">{t('research.flow.second.error')}</p> : null}
      {load.state === 'ready' && load.data.status === 'sin_datos' ? (
        <p className="mt-1">
          {subjectTicker
            ? t('research.flow.second.noneWithSubject', { ticker: subjectTicker })
            : t('research.flow.second.none')}
          {llmButton}
          {llmError}
        </p>
      ) : null}
      {load.state === 'ready' && load.data.status !== 'sin_datos' ? (
        <div className="mt-1 space-y-3 rounded-md border border-gray-800 p-2">
          <p className="font-medium text-gray-300">
            {t('research.flow.second.hypotheses')} · {load.data.mode === 'llm' ? t('research.flow.second.modeModel') : t('research.flow.second.modeRules')}
            {llmButton}
            {llmError}
          </p>
          {GROUPS.map((group) => {
            const items = load.data.candidates.filter((item) => item.direction === group.key);
            if (!items.length) return null;
            return (
              <div key={group.key}>
                <h4 className="font-semibold text-gray-200">{t(group.labelKey)} ({items.length})</h4>
                <ul className="mt-1 space-y-1">
                  {items.slice(0, PER_GROUP).map((item) => (
                    <li className="break-words" key={`${group.key}-${item.ticker}`}>
                      <Link className="inline-flex min-h-11 min-w-11 items-center font-semibold text-teal-300 hover:text-teal-200" href={`/research/${item.ticker}`}>{item.ticker}</Link>
                      {item.company_name ? ` · ${item.company_name}` : ''}
                      <span className="text-gray-500"> · {item.exposure.value}</span>
                      {item.causal_chain[0] ? <span className="block text-gray-500">{item.causal_chain[0].cause} → {item.causal_chain[0].effect}</span> : null}
                    </li>
                  ))}
                </ul>
                {items.length > PER_GROUP ? <p className="mt-1 text-gray-500">{t('research.flow.second.more', { count: items.length - PER_GROUP })}</p> : null}
              </div>
            );
          })}
        </div>
      ) : null}
      {load.state === 'ready' && load.data.graph && (load.data.graph.observed_filings.length > 0 || load.data.graph.discovery_candidates.length > 0) ? (
        <div className="mt-1 space-y-2 rounded-md border border-dashed border-gray-800 p-2">
          <p className="font-medium text-gray-300">{t('research.flow.second.graphTitle')}</p>
          <p className="text-gray-500">{t('research.flow.second.graphCaveat')}</p>
          {load.data.graph.observed_filings.length > 0 ? (
            <div>
              <h4 className="font-semibold text-gray-200">{t('research.flow.second.graphObserved')} ({load.data.graph.observed_filings.length})</h4>
              <p className="text-gray-500">{t('research.flow.second.graphObservedAsOf')}</p>
              <ul className="mt-1 space-y-1">
                {load.data.graph.observed_filings.map((item) => (
                  <li className="break-words" key={`obs-${item.node_key ?? item.company_id}`}>
                    {item.ticker
                      ? <IntentLink className={`${GRAPH_COMPANY_LINK} text-teal-300`} href={`/research/${encodeURIComponent(item.ticker)}`}>{item.label ?? t('research.flow.second.graphUnknown')}</IntentLink>
                      : <span className="font-semibold text-teal-300">{item.label ?? t('research.flow.second.graphUnknown')}</span>}
                    {item.path.flatMap((step) => step.stakes ?? []).map((stake) => {
                      const sourceHref = safeSourceUrl(stake.source_url);
                      return (
                        <span className="block text-gray-500" key={stake.accession_number}>
                          {stake.percent_of_class != null ? fmt.formatPercent(stake.percent_of_class, { fromRatio: false, digits: 2 }) : fmt.na}
                          {stake.securities_class_title ? ` · ${stake.securities_class_title}` : ''}
                          {stake.filing_date ? ` · filing ${dateOf(stake.filing_date)}` : ''}
                          {stake.report_date ? ` · report ${dateOf(stake.report_date)}` : ''}
                          <span className="mt-1 block sm:mt-0 sm:inline">
                            <span className="hidden sm:inline">{' · '}</span>
                            {sourceHref
                              ? <a className="inline-flex min-h-11 min-w-11 max-w-full items-center underline underline-offset-2 hover:text-gray-300 sm:min-h-0 sm:min-w-0" href={sourceHref} target="_blank" rel="noreferrer">{stake.accession_number}</a>
                              : stake.accession_number}
                          </span>
                        </span>
                      );
                    })}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {load.data.graph.discovery_candidates.length > 0 ? (
            <div>
              <h4 className="font-semibold text-gray-200">{t('research.flow.second.graphDiscovery')} ({load.data.graph.discovery_candidates.length})</h4>
              <ul className="mt-1 space-y-1">
                {load.data.graph.discovery_candidates.map((item) => {
                  // Procedencia y fecha legibles salto a salto: un path
                  // multi-salto nunca se resume con la etiqueta ni la fecha
                  // del primero; un salto sin fecha no la inventa.
                  const hops = item.path.map((step) => {
                    const label = step.provenance === 'manual' || step.provenance === 'curated'
                      ? t('research.flow.second.graphPeerManual')
                      : step.provenance === 'automatic'
                        ? t('research.flow.second.graphPeerInferred')
                        : t('research.flow.second.graphPeerOther');
                    return step.date ? `${label} · ${dateOf(step.date)}` : label;
                  });
                  return (
                    <li className="break-words" key={`disc-${item.node_key ?? item.company_id}`}>
                      {item.ticker
                        ? <IntentLink className={`${GRAPH_COMPANY_LINK} text-gray-300`} href={`/research/${encodeURIComponent(item.ticker)}`}>{item.label ?? t('research.flow.second.graphUnknown')}</IntentLink>
                        : <span className="font-semibold text-gray-300">{item.label ?? t('research.flow.second.graphUnknown')}</span>}
                      <span className="text-gray-500"> · {hops.join(' → ')}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
      {load.state === 'ready' && load.data.graph?.status === 'no_evidence' ? (
        <p className="mt-1 text-gray-500">{t('research.flow.second.graphNoEvidence')}</p>
      ) : null}
      {load.state === 'ready' && (load.data.graph?.status === 'degraded' || load.data.graph?.status === 'error') ? (
        <p className="mt-1 text-gray-500">{t('research.flow.second.graphDegraded')}</p>
      ) : null}
    </details>
  );
}
