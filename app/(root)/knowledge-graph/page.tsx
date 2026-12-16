import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import type { Metadata } from 'next';
import Link from 'next/link';
import { GitBranch, RefreshCcw } from 'lucide-react';

import KnowledgeGraphCanvas from '@/components/knowledge-graph/KnowledgeGraphCanvas';
import KnowledgeHubTabs from '@/components/knowledge/KnowledgeHubTabs';
import BackendOffline from '@/components/system/BackendOffline';
import { MutationForm } from '@/components/forms/MutationForm';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { PageHeader } from '@/components/ui/page-header';
import { Stat } from '@/components/ui/stat';
import { getLocale, getT } from '@/lib/i18n/server';
import { formatConfidence } from '@/lib/format';
import { graphEdgeTypeLabel, graphNodeTypeLabel, nodeColor } from '@/lib/knowledge-graph/graph-model';
import { chartColorVar } from '@/lib/charts/chart-tokens';
import { getKnowledgeGraph, getKnowledgeNeighborhood, syncKnowledgeGraph } from '@/lib/actions/research-tools.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return {
    title: t('knowledgeGraph.canvas.feature'),
    description: t('knowledgeGraph.page.metadataDescription'),
  };
}

export default async function KnowledgeGraphPage({ searchParams }: { searchParams: Promise<{ node_types?: string; ticker?: string; limit?: string; node?: string; depth?: string }> }) {
  const [t, locale] = await Promise.all([getT(), getLocale()]);
  const query = await searchParams;
  const selectedNode = Number(query.node) || null;
  // Con query vacío `URLSearchParams.toString()` es '' y la plantilla
  // producía '/knowledge-graph?': el guard `retryHref || '/knowledge-graph'`
  // no lo neutraliza porque '…?' es truthy.
  const queryString = new URLSearchParams(
    Object.entries(query).filter(([, value]) => typeof value === 'string' && value !== ''),
  ).toString();
  const retryHref = queryString ? `/knowledge-graph?${queryString}` : '/knowledge-graph';
  // El motor caido se dice con su motivo (BackendOffline), no con un lienzo
  // vacio: el grafo sin backend no es "un grafo sin nodos", es un grafo que no
  // se ha podido leer. Cualquier otro error (un 404 del backend por un nodo o
  // un ticker que no existe) se propaga al error boundary de la ruta.
  let graph;
  try {
    graph = selectedNode
      ? await getKnowledgeNeighborhood(selectedNode, Number(query.depth) || 2)
      : await getKnowledgeGraph({ nodeTypes: query.node_types, ticker: query.ticker, limit: Number(query.limit) || 120 });
  } catch (error) {
    if (isBackendUnavailableError(error)) return <BackendOffline feature={t('knowledgeGraph.canvas.feature')} retryHref={retryHref} />;
    throw error;
  }
  const nodeById = new Map(graph.nodes.map((node) => [node.id, node]));
  // Los aislados no se dibujan como nube de puntos: el lienzo enseña la
  // parte conectada y los sin relaciones se pliegan en una lista honesta.
  const connectedIds = new Set(graph.edges.flatMap((edge) => [edge.from, edge.to]));
  const isolatedNodes = graph.nodes.filter((node) => !connectedIds.has(node.id));
  const connectedNodes = graph.nodes.filter((node) => connectedIds.has(node.id));
  const canvasGraph = connectedNodes.length > 0
    ? { ...graph, nodes: connectedNodes, node_count: connectedNodes.length }
    : graph;
  const sparse = graph.node_count > 0 && graph.edge_count * 2 < graph.node_count;
  const KNOWN_TYPES = ['company', 'sector', 'industry', 'principle', 'author', 'decision', 'decision_lesson', 'kpi', 'risk', 'concept', 'case_study'];
  const typeCounts = Object.entries(graph.nodes.reduce<Record<string, number>>((acc, node) => ({ ...acc, [node.type]: (acc[node.type] ?? 0) + 1 }), {})).sort((a, b) => b[1] - a[1]);
    return <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip"><KnowledgeHubTabs /><PageHeader actions={<MutationForm aria-label={t('knowledgeGraph.page.syncFormAria')} action={syncKnowledgeGraph} successMessage={t('knowledgeGraph.page.synced')}><Button className="h-11 w-full md:w-auto" type="submit"><RefreshCcw aria-hidden="true" className="h-4 w-4" />{t('knowledgeGraph.page.sync')}</Button></MutationForm>} description={t('knowledgeGraph.page.description')} kicker={t('knowledgeGraph.page.kicker')} title={t('knowledgeGraph.canvas.feature')} />
    {selectedNode ? <div className="flex flex-wrap items-center gap-3 rounded-xl border border-teal-900/50 bg-teal-950/10 p-4"><span className="text-sm text-gray-300">{t('knowledgeGraph.page.neighborhood', { id: selectedNode })}</span><Button asChild className="ml-auto" size="sm" variant="outline"><Link href="/knowledge-graph">{t('knowledgeGraph.page.fullGraph')}</Link></Button></div> : <form aria-label={t('knowledgeGraph.page.filterFormAria')} className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4" method="get"><div className="grid grid-cols-1 items-end gap-3 md:grid-cols-[1fr_160px_120px_auto]"><label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('knowledgeGraph.page.nodeTypesLabel')}</span><select className="h-11 w-full rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-200 sm:text-sm" defaultValue={query.node_types ?? ''} name="node_types"><option value="">{t('knowledgeGraph.page.allTypes')}</option>{KNOWN_TYPES.map((type) => <option key={type} value={type}>{graphNodeTypeLabel(type, t)}</option>)}{query.node_types && !KNOWN_TYPES.includes(query.node_types) ? <option value={query.node_types}>{graphNodeTypeLabel(query.node_types, t)}</option> : null}</select></label><label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>Ticker</span><TickerSearchInput className="h-11 w-full" defaultValue={query.ticker} name="ticker" placeholder="Ticker" /></label><label className="grid content-start gap-1 text-sm text-gray-400">{t('knowledgeGraph.page.maxNodes')}<Input className="h-11 w-full" defaultValue={query.limit ?? '120'} max="500" min="1" name="limit" type="number" inputMode="numeric" /></label><Button className="h-11 w-full md:w-auto" type="submit">{t('knowledgeGraph.page.filter')}</Button></div></form>}
    {graph.nodes.length ? <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 lg:grid-cols-6"><Stat label={t('knowledgeGraph.page.statNodes')} value={graph.node_count} /><Stat label={t('knowledgeGraph.page.statEdges')} value={graph.edge_count} /><Stat label={t('knowledgeGraph.page.statConnected')} value={connectedNodes.length} /><Stat label={t('knowledgeGraph.page.statIsolated')} value={isolatedNodes.length} />{typeCounts.slice(0, 2).map(([type, count]) => <Stat key={type} label={graphNodeTypeLabel(type, t)} value={<span style={{ color: chartColorVar(nodeColor(type)) }}>{count}</span>} />)}{graph.total_node_count != null ? <p className="col-span-full text-sm text-gray-400">{t('knowledgeGraph.page.showing', { shown: graph.node_count, total: graph.total_node_count })}</p> : null}</section> : null}
    {/* El dibujo interactivo (pan, zoom, seleccion, busqueda, aislamiento y
        volcado) vive en el cliente; su listado de nodos en texto y el panel de
        detalle se renderizan en el servidor, asi que la pagina no depende del
        JavaScript para ser leida ni para exportar. */}
    {sparse ? <section className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="graph-sparse"><h2 className="text-base font-semibold text-gray-100">{t('knowledgeGraph.page.sparseTitle')}</h2><p className="mt-1 text-sm leading-6 text-gray-400">{t('knowledgeGraph.page.sparseHint')}</p></section> : null}
    <section className="w-full min-w-0 rounded-xl border border-gray-800 bg-surface-0 p-3">
<div className="mb-2 flex flex-wrap gap-2">{typeCounts.map(([type]) => <Badge key={type} variant="outline"><span className="mr-2 inline-block h-2 w-2 rounded-full" style={{ backgroundColor: chartColorVar(nodeColor(type)) }} />{graphNodeTypeLabel(type, t)}</Badge>)}</div>{graph.nodes.length ? <KnowledgeGraphCanvas graph={canvasGraph} /> : <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-2 py-2 text-sm text-gray-400" data-testid="knowledge-graph-empty"><p className="min-w-0 flex-1">{t('knowledgeGraph.page.emptyCompact')}</p></div>}</section>
        {isolatedNodes.length > 0 && connectedNodes.length > 0 ? <details className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="graph-isolated"><summary className="flex min-h-11 cursor-pointer items-center text-base font-semibold text-gray-100">{t('knowledgeGraph.page.isolatedTitle', { count: isolatedNodes.length })}</summary><p className="mt-1 text-sm text-gray-400">{t('knowledgeGraph.page.isolatedHint')}</p><ul className="mt-3 flex flex-wrap gap-2">{isolatedNodes.slice(0, 60).map((node) => <li key={node.id}><Badge variant="outline">{node.label} · {graphNodeTypeLabel(node.type, t)}</Badge></li>)}</ul></details> : null}
        {graph.edges.length ? <section className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5"><div className="mb-4 flex items-center gap-2"><GitBranch aria-hidden="true" className="h-5 w-5 text-teal-300" /><h2 className="font-semibold text-gray-100">{t('knowledgeGraph.page.edgesTitle')}</h2></div>
<div aria-label={t('knowledgeGraph.page.edgesAria')} className="hidden overflow-x-auto md:block" role="region" tabIndex={0}><table className="w-full min-w-[640px] text-left text-sm"><caption className="sr-only">{t('knowledgeGraph.page.edgesTableCaption')}</caption><thead className="text-sm uppercase text-gray-400"><tr><th className="border-b border-gray-800 py-2" scope="col">{t('knowledgeGraph.page.colFrom')}</th><th className="border-b border-gray-800 py-2" scope="col">{t('knowledgeGraph.page.colRelation')}</th><th className="border-b border-gray-800 py-2" scope="col">{t('knowledgeGraph.page.colTo')}</th><th className="border-b border-gray-800 px-3 py-2 text-right" scope="col">{t('knowledgeGraph.page.colConfidence')}</th></tr></thead><tbody>{graph.edges.map((edge) => <tr className="border-b border-gray-900" key={edge.id}><th className="py-3 text-left text-sm font-normal text-gray-300" scope="row">{nodeById.get(edge.from)?.label ?? t('knowledgeGraph.page.nodeFallback', { id: edge.from })}</th><td className="py-3"><Badge variant="outline">{graphEdgeTypeLabel(edge.type, t)}</Badge></td><td className="py-3 text-gray-300">{nodeById.get(edge.to)?.label ?? t('knowledgeGraph.page.nodeFallback', { id: edge.to })}</td><td className="px-3 py-3 text-right text-gray-400">{formatConfidence(edge.confidence, undefined, locale)}</td></tr>)}{!graph.edges.length ? <tr><td className="py-5 text-gray-500" colSpan={4}>{t('knowledgeGraph.page.noEdges')}</td></tr> : null}</tbody></table></div><div className="grid grid-cols-1 gap-3 md:hidden">{!graph.edges.length ? <p className="text-sm text-gray-500">{t('knowledgeGraph.page.noEdges')}</p> : null}{graph.edges.slice(0, 30).map((edge) => <article className="min-w-0 rounded-lg border border-gray-800 bg-black/30 p-4 break-words" key={edge.id}><div className="text-sm font-medium text-gray-200">{nodeById.get(edge.from)?.label ?? t('knowledgeGraph.page.nodeFallback', { id: edge.from })}</div><div className="mt-2 flex flex-wrap items-center gap-2"><Badge variant="outline">{graphEdgeTypeLabel(edge.type, t)}</Badge><span className="text-sm text-gray-400">→</span><span className="text-sm text-gray-300">{nodeById.get(edge.to)?.label ?? t('knowledgeGraph.page.nodeFallback', { id: edge.to })}</span></div><div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-gray-400"><span>{t('knowledgeGraph.page.confidence', { value: formatConfidence(edge.confidence, undefined, locale) })}</span></div></article>)}{graph.edges.length > 30 ? <p className="text-sm text-gray-400">{t('knowledgeGraph.page.truncated', { total: graph.edges.length })}</p> : null}</div></section> : graph.nodes.length ? <p className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-2 text-sm text-gray-400" data-testid="knowledge-graph-no-edges">{t('knowledgeGraph.page.noEdgesCompact')}</p> : null}
  </main>;
}