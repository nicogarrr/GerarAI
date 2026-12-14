import { describe, expect, it } from 'vitest';

import { groupTriggeredAlerts } from '@/lib/alerts/triggered-groups';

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

  it('sin alertas, sin grupos', () => {
    expect(groupTriggeredAlerts([])).toEqual([]);
  });
});
