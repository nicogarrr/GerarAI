import { describe, expect, it } from 'vitest';

import { countActionableTriggered, displaySeverity, groupTriggeredAlerts, hasVerifiableHeadline } from '@/lib/alerts/triggered-groups';

const alert = (id: number, severity: string, ticker: string | null,
  alert_type = 'price', triggeredAt = '2026-12-14T10:00:00Z') => ({
  id, severity, ticker, alert_type, triggeredAt,
  createdAt: '2026-12-14T09:00:00Z',
});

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
      'ticker:NVDA', 'type:daily_digest', 'ticker:MSFT',
    ]);
    expect(groups[0].severity).toBe('critical');
    // La cabecera cuenta por severidad: una crítica no etiqueta todo el grupo.
    expect(groups[0].severityCounts).toEqual({ medium: 1, critical: 1 });
    expect(groups[2].severityCounts).toEqual({ low: 2 });
    expect(groups[0].items.map((i) => i.id)).toEqual([2, 3]);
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

import { dedupeTriggeredAlerts, pickTodayTriggeredAlert } from '@/lib/alerts/triggered-groups';

describe('dedupeTriggeredAlerts', () => {
  const full = (id: number, over: Record<string, unknown> = {}) => ({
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
  it('conserva la severidad con URL fuente, titular o formulario SEC', () => {
    expect(displaySeverity(news({ sourceUrl: 'https://example.com/noticia' }))).toBe('critical');
    expect(displaySeverity(news({ eventHeadline: 'Titular real' }))).toBe('critical');
    expect(displaySeverity(news({ publicSourceHeadline: 'Titular público' }))).toBe('critical');
    expect(displaySeverity(news({ eventForm: '8-K' }))).toBe('critical');
    expect(displaySeverity({ ...news(), alert_type: 'tracked_news', title: 'Noticia sobre NVDA: resultados' })).toBe('critical');
  });
  it('no degrada alertas que no son de noticia ni severidades bajas', () => {
    expect(displaySeverity(alert(2, 'critical', 'NVDA', 'price'))).toBe('critical');
    expect(displaySeverity(news({ severity: 'low' }))).toBe('low');
  });
  it('el grupo cuenta la severidad mostrada, no la heredada', () => {
    const groups = groupTriggeredAlerts([news(), alert(3, 'low', 'NVDA', 'price')]);
    expect(groups[0].severity).toBe('medium');
    expect(groups[0].severityCounts).toEqual({ medium: 1, low: 1 });
    expect(groups[0].items).toHaveLength(2);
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
