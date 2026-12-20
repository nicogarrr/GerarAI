import { describe, expect, it } from 'vitest';

import { countActionableTriggered, displaySeverity, groupTriggeredAlerts, hasVerifiableHeadline, sortPriorityAlerts, triageTriggeredView, TRIAGE_DEFAULT_MAX, type TriggeredDedupable } from '@/lib/alerts/triggered-groups';

const alert = (id: number, severity: string, ticker: string | null,
  alert_type = 'price', triggeredAt = '2026-12-14T10:00:00Z') => ({
  id, severity, ticker, alert_type, triggeredAt,
  createdAt: '2026-12-14T09:00:00Z',
});

// Fixture completa del contrato de dedupe: groupedCount/portfolioWeightPct
// viven en TriggeredDedupable, no en el literal mínimo de `alert`.
type FullAlert = TriggeredDedupable & {
  status?: string;
  companyId?: number | null;
  eventHeadline?: string | null;
};

describe('groupTriggeredAlerts', () => {
  it('agrupa por ticker y ordena por importancia', () => {
    const groups = groupTriggeredAlerts([
      alert(1, 'low', 'MSFT'),
      alert(2, 'medium', 'NVDA'),
      alert(3, 'critical', 'NVDA'),
      alert(4, 'high', null, 'daily_digest'),
      alert(5, 'low', 'MSFT'),
    ]);
    expect(groups.map((g) => g.key)).toEqual([
      'ticker:NVDA:price', 'type:daily_digest', 'ticker:MSFT:price',
    ]);
    expect(groups[0].severity).toBe('critical');
    // La cabecera cuenta por severidad: una crítica no etiqueta todo el grupo.
    expect(groups[0].severityCounts).toEqual({ medium: 1, critical: 1 });
    expect(groups[2].severityCounts).toEqual({ low: 2 });
    // Dentro de la empresa también se lee antes la crítica abierta.
    expect(groups[0].items.map((i) => i.id)).toEqual([3, 2]);
    expect(groups[2].items).toHaveLength(2);
  });

  it('a igual severidad manda el disparo más reciente y nada se pierde', () => {
    const input = [
      alert(1, 'high', 'AAA', 'price', '2026-12-14T08:00:00Z'),
      alert(2, 'high', 'BBB', 'price', '2026-12-14T11:00:00Z'),
      alert(3, 'desconocida', 'CCC'),
    ];
    const groups = groupTriggeredAlerts(input);
    expect(groups.map((g) => g.ticker)).toEqual(['BBB', 'AAA', 'CCC']);
    expect(groups.flatMap((g) => g.items)).toHaveLength(input.length);
  });

  it('info ordena por debajo de low, no como medium', () => {
    const groups = groupTriggeredAlerts([
      alert(1, 'info', 'AAA'),
      alert(2, 'low', 'BBB'),
      alert(3, 'medium', 'CCC'),
    ]);
    expect(groups.map((g) => g.ticker)).toEqual(['CCC', 'BBB', 'AAA']);
  });

  it('sin alertas, sin grupos', () => {
    expect(groupTriggeredAlerts([])).toEqual([]);
  });
});

import { alertInboxQueue, dedupeTriggeredAlerts, pickTodayTriggeredAlert } from '@/lib/alerts/triggered-groups';

describe('dedupeTriggeredAlerts', () => {
  const full = (id: number, over: Partial<FullAlert> = {}): FullAlert => ({
    ...alert(id, 'high', 'ASTS', 'filing'),
    title: 'ASTS 8-K', sourceUrl: 'https://sec.gov/doc', eventForm: '8-K',
    eventDate: '2026-12-14', ...over,
  });

  it('pliega el mismo id y el mismo documento disparado por dos reglas', () => {
    const result = dedupeTriggeredAlerts([
      full(1), full(1), full(2),
      full(3, { sourceUrl: 'https://sec.gov/otro' }),
      full(4, { ticker: 'META', sourceUrl: 'https://sec.gov/doc' }),
    ]);
    expect(result.map((i) => i.id)).toEqual([1, 3, 4]);
  });

  it('distingue los documentos de la SEC y no deja que el histórico oculte el pendiente', () => {
    const same = 'https://www.sec.gov/ix?doc=/Archives/a';
    const result = dedupeTriggeredAlerts([
      full(1, { status: 'resolved', severity: 'critical', sourceUrl: same }),
      full(2, { status: 'open', sourceUrl: 'https://www.sec.gov/ix?doc=/Archives/b' }),
      full(3, { status: 'open', sourceUrl: 'https://www.sec.gov/ix?utm_source=x&doc=%2FArchives%2Fa#part' }),
      full(4, { status: 'open', sourceUrl: same, ticker: 'META' }),
    ]);
    expect(result.map((item) => item.id)).toEqual([3, 2, 4]);
    expect(countActionableTriggered(result)).toBe(3);
  });

  it('no pliega un documento de dos emisores por faltar el ticker', () => {
    expect(dedupeTriggeredAlerts([
      full(1, { ticker: null, companyId: 7 }), full(2, { ticker: null, companyId: 8 }),
    ])).toHaveLength(2);
  });

  it('prefiere la regla con evidencia del mismo hecho y no lo cuenta dos veces', () => {
    const result = dedupeTriggeredAlerts([
      full(1, { alert_type: 'tracked_news', severity: 'critical', eventForm: null }),
      full(2, { alert_type: 'thesis_invalidation', severity: 'high', eventForm: null, eventHeadline: 'ASTS recorta su previsión anual de ingresos' }),
    ]);
    expect(result.map((item) => item.id)).toEqual([2]);
  });

  it('una fuente genérica común no pliega acciones de distinta familia', () => {
    const kinds = ['price_above', 'price_below', 'valuation', 'tracked_news'];
    const result = dedupeTriggeredAlerts(kinds.map((kind, index) => full(index, {
      alert_type: kind, eventForm: null, sourceUrl: 'https://example.com/quote/ASTS',
    })));
    expect(result.map((item) => item.alert_type)).toEqual(kinds);
  });

  it('pliega tipos insider distintos sobre el mismo documento', () => {
    const result = dedupeTriggeredAlerts([
      full(1, { alert_type: 'insider_csuite_buy', eventForm: null }),
      full(2, { alert_type: 'insider_big_buy', eventForm: null }),
      full(3, { alert_type: 'insider_cluster_buy', eventForm: null, sourceUrl: 'https://sec.gov/otro' }),
    ]);
    expect(result.map((i) => i.id)).toEqual([1, 3]);
  });

  it('un mismo documento entre familias es un solo hecho (espejo del motor)', () => {
    const result = dedupeTriggeredAlerts([
      full(1, { alert_type: 'insider_csuite_buy', eventForm: null }),
      full(2, { alert_type: 'new_filing' }),
      full(3, { alert_type: 'tracked_news', eventForm: null }),
      full(4, { alert_type: 'thesis_invalidation_filing', eventForm: null }),
      full(5, { alert_type: 'new_filing', sourceUrl: 'https://sec.gov/otro' }),
      full(6, { alert_type: 'insider_big_buy', eventForm: null, ticker: 'META' }),
    ]);
    expect(result.map((i) => i.id)).toEqual([1, 5, 6]);
    expect(result[0].groupedCount).toBe(3);
  });

  it('el plegado se declara: groupedCount cuenta copias, no la misma fila repetida', () => {
    const result = dedupeTriggeredAlerts([full(1), full(1), full(2), full(3)]);
    expect(result).toHaveLength(1);
    // 3 hechos distintos (1, 2 y 3): 2 copias plegadas en el representante.
    expect(result[0].groupedCount).toBe(2);
    const syndicated = dedupeTriggeredAlerts([
      { ...full(1, { alert_type: 'tracked_news', eventForm: null, sourceUrl: 'https://medio-a.example/nvda' }),
        title: 'Noticia sobre ASTS: ASTS recorta su previsión anual de ingresos',
        eventHeadline: 'ASTS recorta su previsión anual de ingresos' },
      { ...full(2, { alert_type: 'tracked_news', eventForm: null, sourceUrl: 'https://medio-b.example/copia' }),
        title: 'Noticia sobre ASTS: ASTS recorta su previsión anual de ingresos',
        eventHeadline: 'ASTS recorta su previsión anual de ingresos' },
    ]);
    expect(syndicated).toHaveLength(1);
    expect(syndicated[0].groupedCount).toBe(1);
  });

  it('una lista ajena se pliega entre empresas: un artículo, no un hecho por ticker', () => {
    const headline = '7 stocks to buy before the end of the year';
    const list = (id: number, ticker: string) => ({
      ...full(id, {
        alert_type: 'tracked_news', eventForm: null, ticker,
        sourceUrl: 'https://example.com/7-stocks-to-buy',
      }),
      title: `Noticia sobre ${ticker}: ${headline}`,
      eventHeadline: headline,
    });
    const result = dedupeTriggeredAlerts([
      list(1, 'ASTS'), list(2, 'NVDA'), list(3, 'SAN.MC'), list(4, 'BRK.B'),
    ]);
    expect(result).toHaveLength(1);
    expect(result[0].groupedCount).toBe(3);
    // Un hecho material con la misma URL en otra empresa no se pliega:
    // su titular no es de género opinión/lista.
    const material = dedupeTriggeredAlerts([
      list(1, 'ASTS'),
      {
        ...full(2, {
          alert_type: 'tracked_news', eventForm: null, ticker: 'NVDA',
          sourceUrl: 'https://example.com/7-stocks-to-buy',
        }),
        title: 'Noticia sobre NVDA: Nvidia recorta su previsión anual',
        eventHeadline: 'Nvidia recorta su previsión anual de ingresos',
      },
    ]);
    expect(material).toHaveLength(2);
  });

  it('ASTS: pliega copias con companyId distinto y sufijo de medio', () => {
    const base = {
      alert_type: 'tracked_news', eventForm: null,
      title: 'Noticia sobre ASTS: ASTS recorta su previsión anual de ingresos',
      eventHeadline: 'ASTS recorta su previsión anual de ingresos',
      eventDate: '2026-12-14',
    };
    const result = dedupeTriggeredAlerts([
      { ...full(1, { ...base, companyId: 41, sourceUrl: 'https://medio-a.example/asts' }) },
      { ...full(2, { ...base, companyId: null,
        eventHeadline: 'ASTS recorta su previsión anual de ingresos - Reuters',
        sourceUrl: 'https://medio-b.example/copia-asts' }) },
      { ...full(3, { ...base, alert_type: 'news_potential_invalidation', companyId: 99,
        sourceUrl: 'https://medio-a.example/asts' }) },
    ]);
    expect(result).toHaveLength(1);
    expect(result[0].groupedCount).toBe(2);
  });

  it('pliega la copia www/amp y con otra fecha del mismo documento', () => {
    // Re-test 2026-12-18 (duplicado tipo AAPL en Inicio): la identidad
    // documental del cliente se partía por eventDate/eventForm y por
    // www/amp, mientras el servidor ya las contaba un solo hecho.
    const result = dedupeTriggeredAlerts([
      { ...full(1, { alert_type: 'tracked_news', eventForm: null,
        sourceUrl: 'https://medio.example/apple-recorta', eventDate: '2026-12-14' }),
        title: 'Noticia sobre ASTS: Apple recorta su previsión anual',
        eventHeadline: 'Apple recorta su previsión anual de ingresos' },
      { ...full(2, { alert_type: 'tracked_news', eventForm: null,
        sourceUrl: 'https://www.medio.example/apple-recorta/amp', eventDate: null }),
        title: 'Noticia sobre ASTS: Apple (ASTS) recorta su previsión',
        eventHeadline: 'Apple (ASTS) recorta su previsión anual de ingresos' },
    ]);
    expect(result).toHaveLength(1);
    expect(result[0].groupedCount).toBe(1);
    // Sindicada en otro medio: solo el titular-día las une, y el ticker
    // entre paréntesis no debe partirlo.
    const syndicated = dedupeTriggeredAlerts([
      { ...full(3, { alert_type: 'tracked_news', eventForm: null,
        sourceUrl: 'https://medio-a.example/apple', eventDate: '2026-12-14' }),
        title: 'Noticia sobre ASTS: Apple recorta su previsión anual',
        eventHeadline: 'Apple recorta su previsión anual de ingresos' },
      { ...full(4, { alert_type: 'tracked_news', eventForm: null,
        sourceUrl: 'https://medio-b.example/copia', eventDate: '2026-12-14' }),
        title: 'Noticia sobre ASTS: Apple (ASTS) recorta su previsión',
        eventHeadline: 'Apple (ASTS) recorta su previsión anual de ingresos' },
    ]);
    expect(syndicated).toHaveLength(1);
  });

  it('sin URL fuente no fusiona por parecido', () => {
    const result = dedupeTriggeredAlerts([
      full(1, { sourceUrl: null, eventForm: null, eventDate: null }),
      full(2, { sourceUrl: null, eventForm: null, eventDate: null }),
    ]);
    expect(result.map((i) => i.id)).toEqual([1, 2]);
  });
});

describe('pickTodayTriggeredAlert', () => {
  const now = Date.parse('2026-12-14T12:00:00Z');
  it('elige la más reciente de 24 h y cuenta ids únicos', () => {
    const picked = pickTodayTriggeredAlert([
      alert(1, 'high', 'AAA', 'price', '2026-12-14T11:00:00Z'),
      alert(1, 'high', 'AAA', 'price', '2026-12-14T11:00:00Z'),
      alert(2, 'high', 'BBB', 'price', '2026-12-10T11:00:00Z'),
    ], now);
    expect(picked.item?.id).toBe(1);
    expect(picked.recentCount).toBe(1);
  });

  it('sin recientes cae a la última conocida; las futuras no cuentan', () => {
    const picked = pickTodayTriggeredAlert([
      alert(1, 'high', 'AAA', 'price', '2026-12-15T11:00:00Z'),
      alert(2, 'high', 'BBB', 'price', '2026-12-10T11:00:00Z'),
    ], now);
    expect(picked.item?.id).toBe(2);
    expect(picked.recentCount).toBe(0);
  });
});

describe('sortPriorityAlerts: cola determinista de Inicio = bandeja', () => {
  it('banda, severidad, peso, recencia e id con el mismo reloj', () => {
    const now = Date.parse('2026-12-14T12:00:00Z');
    const item = (id: number, severity: string, over: Record<string, unknown> = {}) => ({
      ...alert(id, severity, `T${id}`, 'price', '2026-12-14T10:00:00Z'),
      status: 'open', ...over,
    });
    const input = [
      item(1, 'high', { portfolioWeightPct: 60 }),
      item(2, 'critical'),
      item(3, 'high', { portfolioWeightPct: 60, triggeredAt: '2026-12-14T11:00:00Z' }),
      item(4, 'medium'),
      item(5, 'high', { status: 'acknowledged' }),
      item(6, 'high', { portfolioWeightPct: 60, triggeredAt: '2026-12-14T11:00:00Z' }),
    ];
    // Ámbito de cartera primero (#10549): las altas propias (60 %) van
    // separadas antes que la crítica ajena; a igual severidad y peso,
    // recencia y luego id descendente; media abierta antes que alta
    // reconocida (banda de la bandeja).
    expect(sortPriorityAlerts(input, now).map((i) => i.id)).toEqual([6, 3, 1, 2, 4, 5]);
    expect(input.map((i) => i.id)).toEqual([1, 2, 3, 4, 5, 6]);
  });
});

describe('displaySeverity: crítica sin titular verificable no encabeza', () => {
  const news = (over: Record<string, unknown> = {}) => ({
    ...alert(1, 'critical', 'NVDA', 'news_material_update'),
    title: 'NVDA: material update', sourceUrl: null, eventForm: null,
    eventHeadline: null, publicSourceHeadline: null, ...over,
  });
  it('degrada crítica/alta de noticia sin titular ni fuente a media', () => {
    expect(displaySeverity(news())).toBe('medium');
    expect(displaySeverity(news({ severity: 'high' }))).toBe('medium');
    expect(hasVerifiableHeadline(news())).toBe(false);
  });
  it.each(['critical', 'high'])('una URL no acredita el titular ni borra la prioridad original (%s)', (severity) => {
    const pending = news({ severity, sourceUrl: 'https://example.com/noticia', eventHeadline: '  ', publicSourceHeadline: ' ' });
    expect(hasVerifiableHeadline(pending)).toBe(false);
    expect(displaySeverity(pending)).toBe('medium');
    expect(countActionableTriggered([pending])).toBe(0);
    expect(triageTriggeredView([pending]).visible).toEqual([pending]);
    expect(pending.severity).toBe(severity);
  });
  it('titular verificado sin lado adverso encabeza como alta; el filing SEC conserva crítica', () => {
    const url = 'https://example.com/noticia';
    // Crítica exige lado adverso confirmado (severidad significativa):
    // titular y fuente acreditan el hecho, no su dirección.
    expect(displaySeverity(news({ eventHeadline: 'Titular real verificable', sourceUrl: url }))).toBe('high');
    expect(displaySeverity(news({ publicSourceHeadline: 'Titular público verificable', sourceUrl: url }))).toBe('high');
    expect(displaySeverity(news({ eventForm: '8-K', sourceUrl: url }))).toBe('critical');
    expect(displaySeverity({ ...news({ sourceUrl: url }), alert_type: 'tracked_news', title: 'Noticia sobre NVDA: resultados trimestrales publicados' })).toBe('high');
  });
  it('misma regla de fuente que el servidor: sin URL no hay crítica y sin fuente no hay alta', () => {
    // Titular + fuente declarada sin enlace: alta, como alert_triage.
    expect(displaySeverity(news({ eventHeadline: 'Titular real verificable', sourceName: 'Reuters' }))).toBe('high');
    expect(displaySeverity(news({ severity: 'high', eventHeadline: 'Titular real verificable', sourceName: 'Reuters' }))).toBe('high');
    // Titular sin ninguna fuente: media, no encabeza ni cuenta accionable.
    expect(displaySeverity(news({ eventHeadline: 'Titular real verificable' }))).toBe('medium');
    expect(displaySeverity(news({ severity: 'high', eventHeadline: 'Titular real verificable' }))).toBe('medium');
    expect(countActionableTriggered([news({ eventHeadline: 'Titular real verificable', status: 'open' })])).toBe(0);
  });
  it('crítica solo con titular, fuente del hecho y fecha: portada o fecha futura no encabezan', () => {
    const now = Date.parse('2026-12-15T12:00:00Z');
    const base = { eventHeadline: 'NVDA recorta su previsión de ingresos' };
    // Artículo + fecha válida: crítica, como la campana.
    expect(displaySeverity(news({ ...base, sourceUrl: 'https://reuters.com/nvda-guidance' }), now)).toBe('critical');
    // Portada del medio: fuente declarada, no verificable del hecho → alta.
    expect(displaySeverity(news({ ...base, sourceUrl: 'https://reuters.com/' }), now)).toBe('high');
    expect(displaySeverity(news({ ...base, sourceUrl: 'http://localhost/noticia' }), now)).toBe('high');
    // Sin fecha afirmable o con fecha futura: ni crítica ni alta.
    expect(displaySeverity(news({ ...base, sourceUrl: 'https://reuters.com/nvda', triggeredAt: null, createdAt: '' }), now)).toBe('low');
    expect(displaySeverity(news({ ...base, sourceUrl: 'https://reuters.com/nvda', eventDate: '2026-12-20' }), now)).toBe('low');
    expect(displaySeverity(news({ ...base, severity: 'high', sourceName: 'Reuters', eventDate: 'no-es-fecha' }), now)).toBe('low');
    // Precio crítico con disparo futuro tampoco alimenta el badge.
    expect(displaySeverity({ ...alert(7, 'critical', 'NVDA', 'price_above', '2026-12-20T10:00:00Z') }, now)).toBe('low');
  });

  it('decae por edad como la campana: vieja no vuelve a encabezar ni cuenta accionable', () => {
    const now = Date.parse('2026-12-16T12:00:00Z');
    const base = {
      eventHeadline: 'NVDA recorta su previsión de ingresos',
      sourceUrl: 'https://reuters.com/nvda-guidance', status: 'open',
    };
    expect(displaySeverity(news({ ...base, eventDate: '2026-12-02T12:00:00Z' }), now)).toBe('critical');
    expect(displaySeverity(news({ ...base, eventDate: '2026-12-01T11:59:59Z' }), now)).toBe('medium');
    expect(displaySeverity(news({ ...base, eventDate: '2026-11-15T11:59:59Z' }), now)).toBe('low');
    expect(displaySeverity(news({ ...base, eventDate: '2026-09-16T11:59:59Z' }), now)).toBe('info');
    // También precio/oportunidad: la condición vieja es seguimiento, no urgencia de hoy.
    expect(displaySeverity({ ...alert(8, 'critical', 'NVDA', 'price_above', '2026-11-01T10:00:00Z'), status: 'open' }, now)).toBe('low');
    expect(displaySeverity({ ...alert(9, 'high', 'NVDA', 'dca_signal', '2026-11-01T10:00:00Z'), status: 'open' }, now)).toBe('low');
  });

  it('la noticia sin titular no sustituye al disparo acreditado de las mismas 24 h', () => {
    const pending = news({ sourceUrl: 'https://example.com/noticia', triggeredAt: '2026-12-14T11:00:00Z' });
    const verified = news({ id: 2, publicSourceHeadline: 'Resultados trimestrales récord', sourceUrl: 'https://example.com/resultados' });
    const now = Date.parse('2026-12-14T12:00:00Z');
    expect(pickTodayTriggeredAlert([pending, verified], now)).toEqual({ item: verified, recentCount: 2 });
    // Con recientes, el titular pertenece al conjunto de 24 h contado:
    // la alta acreditada anterior no encabeza junto al conteo de otra.
    expect(pickTodayTriggeredAlert([pending, { ...verified, triggeredAt: '2026-12-10T10:00:00Z' }], now))
      .toEqual({ item: pending, recentCount: 1 });
    expect(triageTriggeredView([pending, verified])).toEqual({ visible: [verified], actionableCount: 1, hiddenCount: 1 });
    expect(triageTriggeredView([pending, verified], true).visible).toEqual([verified, pending]);
  });
  it.each([
    'Dow rises 400 points as investors await the opening bell',
    'Nasdaq closes higher in a quiet session for big technology',
    'What to know about the market before the opening bell today',
    'Worker dies in accident at a supplier plant near the city',
    'Career advice: how to negotiate a salary at work this year',
    'Review: the new game trailer shown for Xbox this week',
    'Qué saber de la bolsa antes de la apertura de hoy',
    'Cierre de la bolsa con subidas moderadas en la sesión',
  ])('genérica sin hecho material no pinta crítica/alta aunque traiga titular y URL: %s', (eventHeadline) => {
    const item = news({ eventHeadline, sourceUrl: 'https://example.com/noticia' });
    expect(displaySeverity(item)).toBe('medium');
    expect(displaySeverity({ ...item, severity: 'high' })).toBe('medium');
    expect(countActionableTriggered([{ ...item, status: 'open' }])).toBe(0);
  });
  it('hecho material o muerte de directivo no se degrada por genérica', () => {
    const url = 'https://example.com/noticia';
    // Genérica de índice + decisión de tipos: manda el hecho (alert_triage)
    // y no degrada a media; sin lado adverso para la empresa, alta.
    expect(displaySeverity(news({
      eventHeadline: 'Dow rises after the Fed announces a rate cut today', sourceUrl: url,
    }))).toBe('high');
    expect(displaySeverity(news({
      eventHeadline: 'Company chief executive dies after a long illness', sourceUrl: url,
    }))).toBe('critical');
    // Ingresos récord es hecho positivo material: alta, nunca crítica
    // (mismo techo que alert_triage; antes la vista lo pintaba crítica).
    expect(displaySeverity(news({
      eventHeadline: 'NVDA anuncia resultados e ingresos récord del trimestre', sourceUrl: url,
    }))).toBe('high');
  });
  it('crítica genérica de revisión sin titular tampoco encabeza', () => {
    const generic = { ...alert(9, 'critical', 'NVDA', 'thesis_invalidation'), title: 'Revisión necesaria: cambio de tesis', sourceUrl: 'https://example.com/x' };
    expect(displaySeverity(generic)).toBe('medium');
    expect(countActionableTriggered([{ ...generic, status: 'open' }])).toBe(0);
  });
  it('titular corto o plantilla no sostiene crítica/alta, como la campana', () => {
    const url = 'https://example.com/noticia';
    expect(displaySeverity(news({ eventHeadline: 'Titular real', sourceUrl: url }))).toBe('medium');
    expect(displaySeverity(news({
      eventHeadline: 'Revisión necesaria: cambio de tesis', sourceUrl: url,
    }))).toBe('medium');
  });
  it('invalidación de tesis alta sin titular no cuenta accionable, traiga enlace', () => {
    const item = {
      ...alert(8, 'high', 'ASTS', 'thesis_invalidation'),
      title: 'Invalidación de tesis por cambio material',
      eventHeadline: null, publicSourceHeadline: null,
      sourceUrl: 'https://example.com/fuente', eventForm: null, status: 'open',
    };
    expect(hasVerifiableHeadline(item)).toBe(false);
    expect(displaySeverity(item)).toBe('medium');
    expect(countActionableTriggered([item])).toBe(0);
    expect(displaySeverity({ ...item, severity: 'critical' })).toBe('medium');
  });
  it('invalidación de tesis con titular y fuente conserva su severidad', () => {
    const item = {
      ...alert(8, 'high', 'ASTS', 'thesis_invalidation'),
      title: 'Revisión necesaria: cambio de tesis',
      eventHeadline: 'ASTS recorta su previsión anual de ingresos',
      sourceUrl: 'https://example.com/asts-guidance', eventForm: null,
      publicSourceHeadline: null,
    };
    expect(hasVerifiableHeadline(item)).toBe(true);
    expect(displaySeverity(item)).toBe('high');
  });
  it.each([
    'Is Rocket Lab Stock a Buy Now?',
    'Should You Buy AST SpaceMobile Stock Before Earnings?',
    'Lyft Stock: Buy, Sell, or Hold?',
    'Better Buy: Hims & Hers vs. Novo Nordisk',
    'Prediction: MicroStrategy Stock Will Double by 2030',
    '3 Reasons to Buy Bank of America Stock',
    'Why Hims & Hers Stock Is Plunging Today',
    'Top 5 Dividend Stocks to Buy This Month',
  ])('opinión/lista no pinta crítica/alta en la vista (espejo del servidor): %s', (eventHeadline) => {
    const item = news({ eventHeadline, sourceUrl: 'https://example.com/noticia', impactDirection: 'negative' });
    expect(displaySeverity(item)).toBe('low');
    expect(displaySeverity({ ...item, severity: 'high' })).toBe('low');
    expect(countActionableTriggered([{ ...item, status: 'open' }])).toBe(0);
  });
  it.each([
    'The Bull Case for Rocket Lab Stock',
    'AST SpaceMobile Stock Is Still a Buy',
    "Don't Buy Lyft Stock Before Earnings",
    'Why Hims & Hers Stock Could Double From Here',
    'Novo Nordisk Looks Expensive After the Rally',
    'El caso bajista de Telefónica en bolsa',
  ])('veredicto de opinión no pinta crítica/alta en la vista: %s', (eventHeadline) => {
    const item = news({ eventHeadline, sourceUrl: 'https://example.com/noticia', impactDirection: 'negative' });
    expect(displaySeverity(item)).toBe('low');
    expect(countActionableTriggered([{ ...item, status: 'open' }])).toBe(0);
  });
  it('nota de analista como mucho alta; el hecho duro en el titular rescata', () => {
    const url = 'https://example.com/noticia';
    // Downgrade/precio objetivo es opinión profesional, no hecho de la
    // empresa: nunca crítica aunque case el lado adverso.
    expect(displaySeverity(news({
      eventHeadline: 'UBS downgrades Nvidia to sell, price target cut',
      sourceUrl: url, impactDirection: 'negative',
    }))).toBe('high');
    expect(displaySeverity(news({
      eventHeadline: 'Santander recorta el precio objetivo de Telefónica',
      sourceUrl: url, impactDirection: 'negative',
    }))).toBe('high');
    expect(displaySeverity(news({
      eventHeadline: 'Nvidia cuts guidance and warns on profit; UBS downgrades to sell',
      sourceUrl: url, impactDirection: 'negative',
    }))).toBe('critical');
  });
  it('rumor como mucho alta y filing corrobora en la vista', () => {
    const url = 'https://example.com/noticia';
    expect(displaySeverity(news({
      eventHeadline: 'Novo Nordisk reportedly considering a large acquisition',
      sourceUrl: url, impactDirection: 'negative',
    }))).toBe('high');
    expect(displaySeverity(news({
      eventHeadline: 'Is Rocket Lab Stock a Buy Now?', sourceUrl: url, eventForm: '8-K',
    }))).toBe('critical');
    expect(displaySeverity(news({
      eventHeadline: 'Rocket Lab cuts guidance and warns on profit',
      sourceUrl: url, impactDirection: 'negative',
    }))).toBe('critical');
  });
  it.each([
    'Rocket Lab stock is priced for perfection',
    'Rocket Lab shares are overpriced after the run',
    'Rocket Lab valuation is stretched, upside is limited',
    'The case against owning Rocket Lab stock',
    'Rocket Lab risk/reward is unattractive here',
  ])('opinión de valoración no pinta crítica/alta en la vista (espejo #10635): %s', (eventHeadline) => {
    const item = news({ eventHeadline, sourceUrl: 'https://example.com/noticia', impactDirection: 'negative' });
    expect(displaySeverity(item)).toBe('low');
    expect(displaySeverity({ ...item, severity: 'high' })).toBe('low');
    expect(countActionableTriggered([{ ...item, status: 'open' }])).toBe(0);
  });
  it('plataforma de opinión sin hecho duro es baja; con hecho, manda el hecho', () => {
    const url = 'https://example.com/noticia';
    // La procedencia es parte del género (news_relevance): sin veredicto
    // explícito ni hecho duro, Seeking Alpha no encabeza como crítica.
    expect(displaySeverity(news({
      eventHeadline: 'Rocket Lab momentum faces valuation questions',
      sourceUrl: url, sourceName: 'Seeking Alpha', impactDirection: 'negative',
    }))).toBe('low');
    // El cierre confirmado de adquisición es alta (positivo), por encima
    // de la opinión baja: hecho material > veredicto.
    expect(displaySeverity(news({
      severity: 'high', eventHeadline: 'Rocket Lab completes acquisition of Geost',
      sourceUrl: url, sourceName: 'Seeking Alpha', impactDirection: 'positive',
    }))).toBe('high');
  });
  it('crítica solo con hecho material confirmado en el titular o filing', () => {
    const url = 'https://example.com/noticia';
    // Sin hecho declarado ni filing: como mucho alta, aunque el productor
    // guardara crítica con dirección negativa (puerta de alert_triage).
    expect(displaySeverity(news({
      eventHeadline: 'Rocket Lab faces questions over its valuation',
      sourceUrl: url, impactDirection: 'negative',
    }))).toBe('high');
    expect(displaySeverity(news({
      eventHeadline: 'Analysts warn Rocket Lab momentum is fading',
      sourceUrl: url, impactDirection: 'negative',
    }))).toBe('high');
    // Hecho material adverso confirmado: crítica (también los términos
    // que #10635 añadió a _MATERIAL_EVENT: fraude/cargos SEC).
    for (const eventHeadline of [
      'Rocket Lab cuts guidance and warns on profit',
      'Rocket Lab files for bankruptcy protection',
      'SEC charges Rocket Lab with fraud',
    ]) {
      expect(displaySeverity(news({
        eventHeadline, sourceUrl: url, impactDirection: 'negative',
      }))).toBe('critical');
    }
    // Filing enlazado corrobora aunque el titular sea genérico.
    expect(displaySeverity(news({
      eventHeadline: 'Rocket Lab update', sourceUrl: url, eventForm: '8-K',
    }))).toBe('critical');
  });
  it('no degrada alertas que no son de noticia ni severidades bajas', () => {
    expect(displaySeverity(alert(2, 'critical', 'NVDA', 'price'))).toBe('critical');
    expect(displaySeverity(news({ severity: 'low' }))).toBe('low');
  });
  it('el grupo cuenta la severidad mostrada, no la heredada', () => {
    // Los grupos son por empresa Y familia (triggeredFamily, espejo de
    // alert_triage._family): la noticia degradada cuenta como media en el
    // suyo y el cruce de precio como baja en el propio; nada se pierde.
    const groups = groupTriggeredAlerts([news(), alert(3, 'low', 'NVDA', 'price')]);
    expect(groups).toHaveLength(2);
    const newsGroup = groups.find((group) => group.alertType === 'news');
    const priceGroup = groups.find((group) => group.alertType === 'price');
    expect(newsGroup?.severity).toBe('medium');
    expect(newsGroup?.severityCounts).toEqual({ medium: 1 });
    expect(newsGroup?.items).toHaveLength(1);
    expect(priceGroup?.severity).toBe('low');
    expect(priceGroup?.severityCounts).toEqual({ low: 1 });
  });
});

describe('countActionableTriggered: el badge cuenta solo lo accionable', () => {
  it('excluye degradadas sin evidencia y ya triadas', () => {
    const items = [
      { ...alert(1, 'critical', 'AAA', 'filing'), status: 'open', sourceUrl: 'https://sec.gov/a' },
      { ...alert(2, 'high', 'BBB', 'price'), status: 'acknowledged' },
      { ...alert(3, 'critical', 'CCC', 'news_material_update'), status: 'open', title: 'sin titular', sourceUrl: null },
      { ...alert(4, 'medium', 'DDD', 'price'), status: 'open' },
      { ...alert(5, 'high', 'EEE', 'price'), status: 'snoozed' },
      { ...alert(6, 'high', 'FFF', 'price'), status: 'resolved' },
    ];
    expect(countActionableTriggered(items)).toBe(1);
    expect(countActionableTriggered([])).toBe(0);
  });
});

describe('triageTriggeredView: lista triada por defecto', () => {
  const item = (id: number, severity: string, status = 'open', triggeredAt = '2026-12-14T10:00:00Z') => ({
    ...alert(id, severity, `T${id}`, 'price', triggeredAt), status,
  });
  it('por defecto solo accionables, crítica antes que alta y reciente primero', () => {
    const view = triageTriggeredView([
      item(1, 'medium'), item(2, 'low'), item(3, 'info'),
      item(4, 'high', 'open', '2026-12-14T08:00:00Z'),
      item(5, 'critical', 'open', '2026-12-14T07:00:00Z'),
      item(6, 'high', 'resolved'), item(7, 'high', 'acknowledged'),
    ]);
    expect(view.visible.map((i) => i.id)).toEqual([5, 4]);
    expect(view.actionableCount).toBe(2);
    expect(view.hiddenCount).toBe(5);
  });
  it('máximo creíble visible y el resto tras ver todo, sin perder ninguna', () => {
    const many = Array.from({ length: TRIAGE_DEFAULT_MAX + 5 }, (_, i) => item(i + 1, 'high'));
    const view = triageTriggeredView(many);
    expect(view.visible).toHaveLength(TRIAGE_DEFAULT_MAX);
    expect(view.hiddenCount).toBe(5);
    const all = triageTriggeredView(many, true);
    expect(all.visible).toHaveLength(many.length);
    expect(all.hiddenCount).toBe(0);
  });
  it('sin accionables enseña las sin cerrar recientes, no una sección muda', () => {
    const view = triageTriggeredView([
      item(1, 'medium'), item(2, 'low'), item(3, 'medium', 'resolved'),
    ]);
    expect(view.visible.map((i) => i.id)).toEqual([1, 2]);
    expect(view.hiddenCount).toBe(1);
    expect(triageTriggeredView([])).toEqual({ visible: [], hiddenCount: 0, actionableCount: 0 });
  });
});

describe('severidad discriminante y agrupación empresa+tipo (c7)', () => {
  it('oportunidad, genérica y ya triada nunca encabezan como crítica/alta', () => {
    expect(displaySeverity(alert(1, 'critical', 'NVDA', 'valuation_level'))).toBe('medium');
    expect(displaySeverity(alert(2, 'high', 'NVDA', 'dca_level'))).toBe('medium');
    expect(displaySeverity({
      ...alert(3, 'critical', 'NVDA', 'tracked_news'),
      title: 'Noticia sobre NVDA: Bolsa hoy: los valores a seguir',
      eventHeadline: 'Bolsa hoy: los valores a seguir',
      sourceUrl: 'https://example.com/bolsa-hoy',
    })).toBe('medium');
    expect(displaySeverity({ ...alert(4, 'critical', 'NVDA', 'price'), status: 'resolved' })).toBe('medium');
    expect(displaySeverity({ ...alert(5, 'high', 'NVDA', 'price'), status: 'acknowledged' })).toBe('medium');
    // Con hecho material sí puede encabezar.
    expect(displaySeverity({
      ...alert(6, 'critical', 'NVDA', 'tracked_news'),
      title: 'Noticia sobre NVDA: NVDA recorta su previsión de ingresos',
      eventHeadline: 'NVDA recorta su previsión de ingresos',
      sourceUrl: 'https://example.com/nvda-guidance',
    })).toBe('critical');
  });

  it('agrupa por empresa y familia: noticia y precio no se mezclan', () => {
    const groups = groupTriggeredAlerts([
      alert(1, 'high', 'NVDA', 'tracked_news'),
      alert(2, 'critical', 'NVDA', 'price_above'),
      alert(3, 'medium', 'NVDA', 'news_material_update'),
    ]);
    expect(groups.map((g) => g.key)).toEqual(['ticker:NVDA:price', 'ticker:NVDA:news']);
    expect(groups[1].items.map((i) => i.id)).toEqual([1, 3]);
  });

  it('pliega la sindicación: mismo titular y día, URL distinta por medio', () => {
    const base = {
      ...alert(1, 'high', 'NVDA', 'tracked_news'),
      title: 'Noticia sobre NVDA: NVDA recorta su previsión anual de ingresos',
      eventHeadline: 'NVDA recorta su previsión anual de ingresos',
      eventForm: null, eventDate: '2026-12-14',
    };
    const result = dedupeTriggeredAlerts([
      { ...base, sourceUrl: 'https://medio-a.example/nvda' },
      { ...base, id: 2, sourceUrl: 'https://medio-b.example/otra-copia' },
      { ...base, id: 3, eventDate: '2026-12-10', triggeredAt: '2026-12-10T10:00:00Z', sourceUrl: 'https://medio-a.example/nvda-vieja' },
    ]);
    expect(result.map((i) => i.id)).toEqual([1, 3]);
  });
});

describe('displaySeverity: hecho rutinario no encabeza (espejo de alert_triage)', () => {
  const routine = (eventHeadline: string, severity = 'critical') => ({
    ...alert(1, severity, 'SAN', 'tracked_news'),
    title: `Noticia sobre SAN: ${eventHeadline}`,
    eventHeadline, sourceUrl: 'https://example.com/noticia', eventForm: null,
    publicSourceHeadline: null, status: 'open',
  });
  it.each([
    'Banco Santander organiza un seminario antifraude para clientes',
    'Santander hosts an anti-fraud awareness webinar this week',
    'Santander anuncia el nombramiento de una nueva directora de riesgos',
    'Santander appoints a new head of retail banking in Spain',
    'Santander lanza una nueva tarjeta para jóvenes en España',
    'Santander launches a new app for small business customers',
  ])('seminario, nombramiento o lanzamiento es media, no crítica/alta: %s', (headline) => {
    expect(displaySeverity(routine(headline))).toBe('medium');
    expect(displaySeverity(routine(headline, 'high'))).toBe('medium');
    expect(countActionableTriggered([routine(headline)])).toBe(0);
  });
  it.each([
    'Santander nombra consejero delegado tras la dimisión del anterior',
    'Santander retrasa el lanzamiento y retira el producto del mercado',
    'Santander, investigada por fraude en la venta de productos',
  ])('el hecho grave en el mismo titular sí puede encabezar: %s', (headline) => {
    expect(displaySeverity(routine(headline))).toBe('critical');
  });
});

describe('displaySeverity: dirección manda sobre materialidad', () => {
  const news = (eventHeadline: string, extra: Record<string, unknown> = {}) => ({
    ...alert(1, 'critical', 'UNH', 'tracked_news'),
    title: `Noticia sobre UNH: ${eventHeadline}`,
    eventHeadline, sourceUrl: 'https://example.com/noticia', eventForm: null,
    publicSourceHeadline: null, status: 'open', ...extra,
  });
  it('desestimación favorable no es crítica ni por revisar', () => {
    const item = news('Judge dismisses shareholder lawsuit against UnitedHealth',
      { impactDirection: 'negative' });
    expect(displaySeverity(item)).toBe('medium');
    expect(countActionableTriggered([item])).toBe(0);
  });
  it('no eleva a crítica el alivio judicial ni dos demandas agrupadas', () => {
    expect(displaySeverity(news("Walmart's Myntra wins court relief", { impactDirection: 'negative' }))).toBe('medium');
    expect(displaySeverity(news('Meta sued over privacy as Coca-Cola faces a suit', { impactDirection: 'negative' }))).toBe('high');
  });
  it('positiva material como mucho alta; neutra media; mixta alta', () => {
    expect(displaySeverity(news('UnitedHealth earnings beat, guidance raised',
      { impactDirection: 'positive' }))).toBe('high');
    expect(displaySeverity(news('UnitedHealth presenta su plan anual',
      { impactDirection: 'neutral' }))).toBe('medium');
    expect(displaySeverity(news('UnitedHealth resultados mixtos del trimestre',
      { impactDirection: 'mixed' }))).toBe('high');
  });
  it('positivo nunca crítica en ninguna familia (filing, tesis, earnings)', () => {
    for (const [ticker, alertType] of [['NVDA', 'new_filing'], ['BBVA', 'thesis_watch'], ['ITX', 'earnings_release']] as const) {
      const item = { ...news(`${ticker} supera las previsiones del trimestre`, { impactDirection: 'positive' }), ticker, alert_type: alertType };
      expect(displaySeverity(item)).toBe('high');
    }
    const price = { ...news('Precio sobre el nivel fijado', { impactDirection: 'positive' }), alert_type: 'price_above' };
    expect(displaySeverity(price)).toBe('critical');
  });
  it('adversa material con titular y fuente sigue crítica', () => {
    expect(displaySeverity(news('UnitedHealth guidance cut, earnings miss',
      { impactDirection: 'negative' }))).toBe('critical');
  });
});

describe('orden determinista: severidad, ámbito de cartera, peso, fecha', () => {
  it('la crítica fuera de cartera va delante de las altas de tus posiciones', () => {
    const groups = groupTriggeredAlerts([
      { ...alert(1, 'critical', 'FUERA'), portfolioWeightPct: undefined },
      { ...alert(2, 'high', 'GRANDE'), portfolioWeightPct: 40 },
      { ...alert(3, 'high', 'CHICA'), portfolioWeightPct: 5 },
    ]);
    // Severidad primero: ninguna alta propia encabeza sobre una
    // crítica, aunque la crítica sea de un valor que no tienes.
    expect(groups.map((g) => g.ticker)).toEqual(['FUERA', 'GRANDE', 'CHICA']);
    expect(groups[0].portfolioWeightPct).toBe(0);
    expect(groups[0].severity).toBe('critical');
    expect(groups[1].portfolioWeightPct).toBe(40);
  });

  it('sin posiciones, el orden entre valores ajenos sigue siendo severidad y fecha', () => {
    const groups = groupTriggeredAlerts([
      { ...alert(1, 'high', 'AAA', 'price', '2026-12-14T11:00:00Z') },
      { ...alert(2, 'critical', 'BBB', 'price', '2026-12-14T08:00:00Z') },
    ]);
    expect(groups.map((g) => g.ticker)).toEqual(['BBB', 'AAA']);
  });

  it('a igual severidad manda el peso en posiciones, no la recencia (ASTS 61,3 % antes que ONDS 3,6 %)', () => {
    const groups = groupTriggeredAlerts([
      { ...alert(1, 'high', 'ONDS', 'price', '2026-12-14T11:00:00Z'), portfolioWeightPct: 3.6 },
      { ...alert(2, 'high', 'ASTS', 'price', '2026-12-14T08:00:00Z'), portfolioWeightPct: 61.3 },
      { ...alert(3, 'high', 'FUERA', 'price', '2026-12-14T12:00:00Z') },
    ]);
    expect(groups.map((g) => g.ticker)).toEqual(['ASTS', 'ONDS', 'FUERA']);
    const view = triageTriggeredView([
      { ...alert(1, 'high', 'ONDS', 'price', '2026-12-14T11:00:00Z'), status: 'open', portfolioWeightPct: 3.6 },
      { ...alert(2, 'high', 'ASTS', 'price', '2026-12-14T08:00:00Z'), status: 'open', portfolioWeightPct: 61.3 },
    ], true);
    expect(view.visible.map((i) => i.id)).toEqual([2, 1]);
  });

  it('la vista de triaje espeja el orden del servidor', () => {
    const view = triageTriggeredView([
      { ...alert(1, 'critical', 'FUERA'), status: 'open' },
      { ...alert(2, 'high', 'GRANDE'), status: 'open', portfolioWeightPct: 40 },
      { ...alert(3, 'critical', 'CHICA'), status: 'open', portfolioWeightPct: 5 },
    ], true);
    // Severidad primero: las dos críticas delante del alta propia;
    // entre críticas, la de tu posición antes que la ajena.
    expect(view.visible.map((i) => i.id)).toEqual([3, 1, 2]);
  });

  it('peso corrupto o cero no prioriza', () => {
    const groups = groupTriggeredAlerts([
      { ...alert(1, 'high', 'AAA'), portfolioWeightPct: Number.NaN },
      { ...alert(2, 'high', 'BBB'), portfolioWeightPct: 0 },
      { ...alert(3, 'high', 'CCC'), portfolioWeightPct: 1 },
    ]);
    expect(groups[0].ticker).toBe('CCC');
    expect(groups.slice(1).map((g) => g.portfolioWeightPct)).toEqual([0, 0]);
  });
});

describe('ruido/severidad: positivo sin dirección, dedup por sufijo y peso', () => {
  const news = (eventHeadline: string, extra: Record<string, unknown> = {}) => ({
    ...alert(1, 'critical', 'UNH', 'tracked_news'),
    title: `Noticia sobre UNH: ${eventHeadline}`,
    eventHeadline, sourceUrl: 'https://example.com/noticia', eventForm: null,
    publicSourceHeadline: null, status: 'open', ...extra,
  });

  it('titular positivo sin dirección declarada nunca es crítica', () => {
    expect(displaySeverity(news('UnitedHealth beats estimates and raises guidance'))).toBe('high');
    expect(displaySeverity(news('UnitedHealth supera las previsiones del trimestre'))).toBe('high');
    expect(displaySeverity(news('UnitedHealth earnings in line with estimates'))).toBe('medium');
    // Mixto: positivo y adverso en el mismo titular, alta hasta confirmar.
    expect(displaySeverity(news('UnitedHealth beats estimates but cuts guidance'))).toBe('high');
    expect(displaySeverity(news('UnitedHealth misses estimates and cuts guidance'))).toBe('critical');
  });

  it('SAN y SAN.MC son la misma empresa al plegar y agrupar', () => {
    const base = {
      alert_type: 'tracked_news', title: 'Noticia sobre SAN: Santander recorta previsiones',
      eventHeadline: 'Santander recorta su previsión anual de ingresos',
      eventForm: null, eventDate: '2026-12-14', status: 'open',
    };
    const deduped = dedupeTriggeredAlerts([
      { ...alert(1, 'high', 'SAN', 'tracked_news'), ...base, sourceUrl: 'https://medio-a.example/san' },
      { ...alert(2, 'high', 'SAN.MC', 'tracked_news'), ...base, sourceUrl: 'https://medio-b.example/san' },
      { ...alert(3, 'high', 'BRK.B', 'tracked_news'), ...base, sourceUrl: 'https://medio-a.example/san' },
    ]);
    expect(deduped.map((i) => i.id)).toEqual([1, 3]);
    const groups = groupTriggeredAlerts([
      { ...alert(1, 'high', 'SAN'), portfolioWeightPct: 10 },
      { ...alert(2, 'medium', 'SAN.MC'), portfolioWeightPct: 10 },
    ]);
    expect(groups).toHaveLength(1);
    expect(groups[0].items).toHaveLength(2);
  });

  it('el representante plegado conserva el peso en cartera de sus copias', () => {
    const full = (id: number, over: Partial<FullAlert> = {}): FullAlert => ({
      ...alert(id, 'high', 'ASTS', 'filing'), title: 'ASTS 8-K',
      sourceUrl: 'https://sec.gov/doc', eventForm: '8-K',
      eventDate: '2026-12-14', status: 'open', ...over,
    });
    const result = dedupeTriggeredAlerts([
      full(1, { severity: 'critical', portfolioWeightPct: undefined }),
      full(2, { portfolioWeightPct: 35 }),
    ]);
    expect(result).toHaveLength(1);
    expect(result[0].portfolioWeightPct).toBe(35);
  });

  it('lo de hoy encabeza por severidad pintada, dentro del conjunto contado', () => {
    const now = Date.parse('2026-12-14T12:00:00Z');
    const picked = pickTodayTriggeredAlert([
      { ...alert(1, 'critical', 'FUERA', 'price', '2026-12-14T11:30:00Z'), status: 'open' },
      { ...alert(2, 'high', 'GRANDE', 'price', '2026-12-14T08:00:00Z'), status: 'open', portfolioWeightPct: 40 },
    ], now);
    // El titular es la crítica (aunque sea ajena) y pertenece al
    // conjunto de 24 h contado: ninguna alta encabeza sobre ella.
    expect(picked.item?.id).toBe(1);
    expect(picked.recentCount).toBe(2);
    // Positivo guardado «crítico» no encabeza sobre crítica adversa.
    const adverse = pickTodayTriggeredAlert([
      { ...news('UnitedHealth beats estimates and raises guidance'), id: 3, triggeredAt: '2026-12-14T11:30:00Z' },
      { ...news('UnitedHealth misses estimates and cuts guidance'), id: 4, triggeredAt: '2026-12-14T08:00:00Z' },
    ], now);
    expect(adverse.item?.id).toBe(4);
  });
});

describe('positivo nunca crítica: sinónimos y titular amplio', () => {
  const news = (headline: string, over: Record<string, unknown> = {}) => ({
    ...alert(1, 'critical', 'NVDA', 'tracked_news'),
    title: `Noticia sobre NVDA: ${headline}`,
    sourceUrl: 'https://example.com/noticia', eventForm: null,
    eventHeadline: headline, publicSourceHeadline: headline,
    eventDate: '2026-12-14T09:00:00Z', status: 'open', ...over,
  });

  it.each([
    'Nvidia wins a major contract with a cloud provider',
    'FDA approves the new drug for wider patient use',
    'Nvidia gana un contrato marco con un proveedor cloud',
    'El beneficio de Nvidia crece con fuerza este trimestre',
  ])('titular positivo amplio capa a alta: %s', (headline) => {
    expect(displaySeverity(news(headline))).toBe('high');
  });

  it.each(['bullish', 'favorable', 'alcista', 'positiva'])(
    'dirección %s capa a alta aunque el titular no lo diga', (impactDirection) => {
      expect(displaySeverity(news('Nvidia anuncia cambios en su consejo', { impactDirection }))).toBe('high');
    });

  it('adverso amplio sigue crítica', () => {
    expect(displaySeverity(news('Nvidia pierde un contrato marco relevante'))).toBe('critical');
    expect(displaySeverity(news('FDA rejects the new drug application'))).toBe('critical');
  });
});

describe('severidad significativa y estado que se sustituye', () => {
  const now = Date.parse('2026-12-18T08:00:00Z');
  const news = (headline: string, over: Record<string, unknown> = {}) => ({
    ...alert(1, 'critical', 'NVDA', 'tracked_news', '2026-12-18T07:00:00Z'),
    title: `Noticia sobre NVDA: ${headline}`,
    sourceUrl: 'https://example.com/noticia', eventForm: null,
    eventHeadline: headline, publicSourceHeadline: headline,
    eventDate: '2026-12-18T06:00:00Z', status: 'open', ...over,
  });

  it('crítica sin lado adverso confirmado baja a alta', () => {
    expect(displaySeverity(
      news('Nvidia anuncia un acuerdo estratégico con un cliente'), now,
    )).toBe('high');
    // Dirección negativa declarada sin hecho material en el titular:
    // alta, no crítica (puerta de hecho confirmado de #10635, espejo
    // de alert_triage; antes la vista lo pintaba crítica y la campana
    // ya lo contaba alta).
    expect(displaySeverity(
      news('Nvidia anuncia un acuerdo estratégico con un cliente',
        { impactDirection: 'negative' }), now,
    )).toBe('high');
  });

  it('el estado del sistema nunca encabeza como alta', () => {
    expect(displaySeverity({
      ...alert(2, 'high', null, 'queue_stuck', '2026-12-18T07:00:00Z'),
      status: 'open',
    }, now)).toBe('medium');
  });

  it('el periódico vigente pliega las ediciones anteriores', () => {
    const digest = (id: number, triggeredAt: string, severity: string): FullAlert => ({
      ...alert(id, severity, null, 'daily_digest', triggeredAt),
      title: 'Resumen diario', sourceUrl: null, eventForm: null, eventDate: null,
    });
    const result = dedupeTriggeredAlerts([
      digest(1, '2026-12-15T08:00:00Z', 'high'),
      digest(2, '2026-12-17T08:00:00Z', 'medium'),
      digest(3, '2026-12-18T08:00:00Z', 'low'),
    ]);
    expect(result.map((i) => i.id)).toEqual([3]);
    expect(result[0].groupedCount).toBe(2);
  });
});

describe('alertInboxQueue: cola de Inicio = cola de la bandeja', () => {
  const now = Date.parse('2026-12-18T12:00:00Z');
  const full = (id: number, over: Partial<FullAlert> = {}): FullAlert => ({
    ...alert(id, 'high', 'AAA', 'price_above', '2026-12-18T10:00:00Z'),
    title: `Aviso ${id}`, sourceUrl: null, eventForm: null, eventDate: null,
    status: 'open', ...over,
  });

  it('aplana la agrupación de la bandeja con varias empresas y no depende del orden de llegada', () => {
    const page = [
      full(1, { severity: 'critical', ticker: 'AAA' }),
      full(2, { severity: 'high', ticker: 'BBB', triggeredAt: '2026-12-18T11:00:00Z' }),
      full(3, { severity: 'medium', ticker: 'AAA', triggeredAt: '2026-12-18T11:30:00Z' }),
      full(4, { severity: 'high', ticker: 'CCC', triggeredAt: '2026-12-18T08:00:00Z' }),
    ];
    const bandeja = groupTriggeredAlerts(page, now).flatMap((group) => group.items.map((entry) => entry.id));
    expect(bandeja).toEqual([1, 3, 2, 4]);
    expect(alertInboxQueue([page[2], page[3], page[0], page[1]], now).map((entry) => entry.id)).toEqual(bandeja);
    expect(alertInboxQueue(page, now, 3).map((entry) => entry.id)).toEqual([1, 3, 2]);
  });

  it('el head es el titular y sin titular verificable también encabeza', () => {
    const queue = alertInboxQueue([
      full(2, { severity: 'low', ticker: 'EEE' }),
      full(1, {
        severity: 'critical', ticker: 'DDD', alert_type: 'news_material_update',
        title: 'Aviso sin evidencia', sourceUrl: null, eventHeadline: null,
      }),
    ], now);
    expect(queue.map((entry) => entry.id)).toEqual([1, 2]);
    expect(pickTodayTriggeredAlert(queue, now).item?.id).toBe(queue[0].id);
  });

  it('agrupar respeta la banda: lo abierto encabeza sobre lo ya triado pesado', () => {
    // Reconocida crítica (pintada media) del 60 % frente a abierta
    // media ligera y abierta alta ligera: el orden plano del servidor
    // pone lo abierto primero; agrupar no puede invertirlo por peso.
    const queue = alertInboxQueue([
      full(1, { severity: 'critical', ticker: 'PESADA', status: 'acknowledged', portfolioWeightPct: 60 }),
      full(2, { severity: 'medium', ticker: 'LIGERA', portfolioWeightPct: 1 }),
      full(3, { severity: 'high', ticker: 'OTRA', portfolioWeightPct: 2 }),
      full(4, { severity: 'critical', ticker: 'CERRADA', status: 'resolved', portfolioWeightPct: 30 }),
    ], now);
    expect(queue.map((entry) => entry.id)).toEqual([3, 2, 1, 4]);
    expect(sortPriorityAlerts(queue, now).map((entry) => entry.id)).toEqual([3, 2, 1, 4]);
  });

  it('el titular de 24 h es abierto del conjunto contado, no la triada pesada', () => {
    const queue = alertInboxQueue([
      full(1, { severity: 'critical', ticker: 'PESADA', status: 'acknowledged', portfolioWeightPct: 60, triggeredAt: '2026-12-18T11:00:00Z' }),
      full(2, { severity: 'high', ticker: 'LIGERA', portfolioWeightPct: 1, triggeredAt: '2026-12-18T09:00:00Z' }),
    ], now);
    const picked = pickTodayTriggeredAlert(queue, now);
    expect(picked.item?.id).toBe(2);
    expect(picked.recentCount).toBe(2);
    expect(queue.map((entry) => entry.id)).toContain(picked.item?.id);
  });

  it('a igual severidad manda el peso también dentro del grupo por tipo', () => {
    const groups = groupTriggeredAlerts([
      full(1, { severity: 'high', ticker: null, alert_type: 'daily_digest', portfolioWeightPct: 1, triggeredAt: '2026-12-18T11:00:00Z' }),
      full(2, { severity: 'high', ticker: null, alert_type: 'daily_digest', portfolioWeightPct: 40, triggeredAt: '2026-12-18T08:00:00Z' }),
    ], now);
    expect(groups).toHaveLength(1);
    expect(groups[0].items.map((entry) => entry.id)).toEqual([2, 1]);
  });
});

describe('dedupeTriggeredAlerts: historia reescrita e impacto del clúster', () => {
  const now = Date.parse('2026-12-18T21:00:00Z');
  const news = (id: number, headline: string, over: Partial<FullAlert> = {}): FullAlert => ({
    id, severity: 'high', ticker: 'ASTS', alert_type: 'tracked_news',
    title: `Noticia sobre ASTS: ${headline}`, eventHeadline: headline,
    sourceUrl: `https://medio-${id}.example/noticia`, eventForm: null,
    sourceName: `Medio ${id}`, eventDate: '2026-12-18T18:00:00Z',
    triggeredAt: '2026-12-18T19:00:00Z', createdAt: '2026-12-18T19:00:00Z',
    status: 'open', ...over,
  });

  it('tres copias reescritas son una pieza mixta, no crítica + alta + media', () => {
    const result = dedupeTriggeredAlerts([
      news(1, 'AST SpaceMobile and AT&T expand FirstNet satellite coverage for first responders',
        { severity: 'critical', impactDirection: 'negative' }),
      news(2, 'AT&T and AST SpaceMobile bring FirstNet satellite coverage to responders',
        { severity: 'high', impactDirection: 'positive' }),
      news(3, 'FirstNet first responders gain AST SpaceMobile satellite coverage through AT&T',
        { severity: 'medium', impactDirection: 'neutral' }),
      // Hecho distinto de la misma empresa: no se pliega por el tema.
      news(4, 'AST SpaceMobile launches BlueBird satellite from Cape Canaveral spaceport',
        { severity: 'high', impactDirection: 'positive' }),
    ]);
    expect(result.map((item) => item.id).sort()).toEqual([1, 4]);
    const cluster = result.find((item) => item.id === 1);
    expect(cluster?.groupedCount).toBe(2);
    expect(cluster?.impactDirection).toBe('mixed');
    // Como en Noticias («Mixto») y en la bandeja del servidor: alta,
    // nunca crítica por el lado negativo de una sola copia.
    expect(cluster && displaySeverity(cluster, now)).toBe('high');
  });

  it('la opinión absorbida no tiñe el hecho ni lo vuelve mixto', () => {
    const result = dedupeTriggeredAlerts([
      news(1, 'AST SpaceMobile and AT&T expand FirstNet satellite coverage for first responders',
        { severity: 'critical', impactDirection: 'negative' }),
      news(2, 'The bull case for AST SpaceMobile FirstNet satellite coverage responders',
        { severity: 'critical', impactDirection: 'positive' }),
    ]);
    expect(result).toHaveLength(1);
    expect(result[0].impactDirection).toBe('negative');
    // El hecho absorbido no declara hecho material en el titular
    // (expansión de cobertura): alta como en la campana (#10635), no
    // crítica por la dirección negativa de una copia.
    expect(displaySeverity(result[0], now)).toBe('high');
  });
});

describe('displaySeverity: severidad sin ruido, espejo de materialidad', () => {
  const now = Date.parse('2026-12-18T12:00:00Z');
  const item = (eventHeadline: string) => ({
    ...alert(1, 'critical', 'AAA', 'news_potential_invalidation', '2026-12-18T10:00:00Z'),
    title: 'Revisión necesaria', sourceUrl: 'https://example.com/noticia',
    eventForm: null, eventHeadline, impactDirection: 'negative',
    eventDate: '2026-12-18T09:00:00Z', status: 'open',
  });
  it('genérica de mercado nunca crítica/alta, como en Noticias (materialidad <=4)', () => {
    for (const headline of [
      'Dow futures fall ahead of the open',
      'European stocks open higher as banks gain',
      'Ibex 35 abre al alza con la banca en verde',
      'La bolsa española cierra en rojo',
      'Premarket movers: Nvidia, Tesla and Apple',
      'Earnings season kicks off as Dow futures fall',
    ]) expect(displaySeverity(item(headline), now), headline).toBe('medium');
  });
  it('opinión/promocional baja (materialidad <=2), analista como mucho alta', () => {
    for (const headline of [
      'Dividend stocks to buy and hold forever',
      'Top analyst picks for December',
      'Sponsored content: a small-cap with big upside',
      'Why Nvidia is a must-own stock',
      'The case for owning Nvidia',
      'Telefónica: ¿es buen momento para entrar?',
    ]) expect(displaySeverity(item(headline), now), headline).toBe('low');
    expect(displaySeverity(item('Analysts see 40% upside in Nvidia stock'), now)).toBe('high');
  });
  it('hecho duro adverso sigue crítico', () => {
    expect(displaySeverity(item('Nvidia cuts guidance and warns on profit'), now)).toBe('critical');
    expect(displaySeverity(item('Santander presenta resultados y recorta previsiones'), now)).toBe('critical');
  });
});
