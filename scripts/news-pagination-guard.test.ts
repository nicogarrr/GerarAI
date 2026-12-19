import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const flow = readFileSync('components/research/NewsEventsFlow.tsx', 'utf8');
const page = readFileSync('app/(root)/research/news/page.tsx', 'utf8');
// El feed se extrajo de page.tsx a NewsFeedSection (#4895): la paginación
// vive en el componente; la página conserva el contrato de searchParams.
const section = readFileSync('app/(root)/research/news/NewsFeedSection.tsx', 'utf8');
const actions = readFileSync('lib/actions/research.actions.ts', 'utf8');
const flowEs = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).flow;
const route = readFileSync('data-engine/app/api/routes/news.py', 'utf8');

test('el flujo de noticias pagina dentro de la pagina, sin scroll infinito', () => {
  assert.doesNotMatch(flow, /IntersectionObserver/);
  assert.doesNotMatch(flow, /Cargar más/);
  assert.doesNotMatch(actions, /loadMoreResearchNews/);
  assert.match(flow, /label=\{t\('research\.flow\.paginationAria'\)\}/);
  assert.equal(flowEs.paginationAria, 'Paginación');
  assert.match(flow, /rel="prev"/);
  assert.match(flow, /rel="next"/);
  assert.match(flow, /'pagina'/);
});

test('la pagina pide al servidor la ventana de ?pagina y un evento extra para saber si hay siguiente', () => {
  assert.match(page, /pagina\?: string/);
  assert.match(page, /ticker\?: string/);
  assert.match(page, /page=\{page\}/, 'la página pasa la ventana pedida al componente del feed');
  assert.match(section, /getResearchNews\(\s*lane,\s*\(page - 1\) \* NEWS_PAGE_SIZE,\s*NEWS_PAGE_SIZE \+ 1,\s*ticker,\s*paraTiTickers,?\s*\)/);
  assert.match(section, /fetched\.length > NEWS_PAGE_SIZE/);
  assert.doesNotMatch(section, /events\.filter\(/);
});

test('el carril cambia de pagina conservando lane y la API acota limit/offset en SQL', () => {
  // El reintento vive en NewsFeedSection y fija «todas» explícita sin carril:
  // el defecto de la página es «Para ti» y un reintento no cambia de carril
  // en silencio.
  assert.match(section, /retryParams\.set\('lane', lane \?\? 'todas'\)/);
  assert.match(route, /Annotated\[int, Query\(ge=1, le=100\)\] = 100/);
  assert.match(route, /offset: Annotated\[int, Query\(ge=0\)\] = 0/);
  assert.match(route, /lane: Literal\["empresa", "macro", "gobierno"\]/);
});

test('el móvil alcanza la siguiente página sin bajar treinta tarjetas',()=>{
 assert.match(readFileSync('lib/news-paging.ts','utf8'),/NEWS_PAGE_SIZE = 10/);
 assert.ok(flow.indexOf("label={t('research.flow.paginationAria')}")<flow.indexOf("t('research.flow.laneFilterAria')"));
 assert.match(flow,/label=\{t\('research\.flow\.paginationBottomAria'\)\}/);
 assert.equal(flowEs.paginationBottomAria,'Paginación inferior');
 assert.equal(flowEs.laneFilterAria,'Filtrar por carril');
});

test('solo quedan carriles de fuentes: Gobierno se conserva y Social desaparece', () => {
  assert.doesNotMatch(flow, /SocialChip|key: 'social'|StockTwits/);
  assert.doesNotMatch(page, /query\.lane === 'social'/);
  assert.doesNotMatch(actions, /lane === 'social'/);
  assert.match(flow, /key: 'gobierno', labelKey: 'research\.flow\.lane\.government'/);
  assert.equal(flowEs.lane.government, 'Gobierno');
  assert.match(route, /retired_lane != "social"/);
});

test('?pagina estricto y compartido: nada de parseInt suelto en noticias ni en la ficha', () => {
  const paging = readFileSync('lib/news-paging.ts', 'utf8');
  assert.match(paging, /export function parseNewsPageParam/);
  assert.match(paging, /NEWS_PAGE_MAX = 1000/);
  assert.match(page, /parseNewsPageParam\(query\.pagina\)/);
  assert.doesNotMatch(page, /Number\.parseInt\(firstSearchParam\(query\.pagina\)/);
  const ficha = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
  assert.match(ficha, /parseNewsPageParam\(query\.pagina\)/);
  assert.doesNotMatch(ficha, /Number\.parseInt\(query\.pagina/);
});

test('la landing de cotización no consume hueco: se descarta en el barrido, antes de cortar la página', () => {
  assert.match(route, /def _is_quote_landing/);
  assert.match(route, /if _is_quote_landing\(event\):\s+continue/);
  // Mismo criterio estricto que la barrera del frontend (lib/news-landing.ts).
  assert.match(route, /finance\\\.yahoo\\\.com\/quote\//);
  assert.match(route, /Stock Price, News, Quote/);
});

test('página fuera de rango: vacío propio con retorno a la primera, no «carril sin noticias»', () => {
  assert.match(flow, /emptyPageTitle/);
  assert.match(flow, /emptyPageAction/);
  assert.equal(flowEs.emptyPageAction, 'Volver a la primera página');
  assert.match(flow, /aria-current="page"/);
});
