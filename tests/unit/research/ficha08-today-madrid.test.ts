import { describe, expect, it, vi, afterEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { todayLocal } from '@/lib/format';
import { upcomingCatalysts } from '@/lib/research/catalyst-label';

// FICHA-08: «hoy» de la ficha es Europe/Madrid, no UTC. Entre las 22:00 y las
// 00:00 UTC (madrugada en Madrid) el servidor daba el día de Madrid de mañana:
// un catalizador de HOY en Madrid desaparecía de los próximos y el informe se
// fechaba un día por delante.
describe('FICHA-08: hoy de la ficha en Europe/Madrid', () => {
    afterEach(() => vi.useRealTimers());

    it('23:30 UTC del 10 de junio = 11 de junio en Madrid (no el 10 UTC)', () => {
        vi.useFakeTimers();
        vi.setSystemTime(new Date('2026-06-10T23:30:00Z'));
        expect(todayLocal()).toBe('2026-06-11');
        const hoy = [{ date: '2026-06-11' }, { date: '2026-06-10' }, { date: null }];
        expect(upcomingCatalysts(hoy).map((c) => c.date)).toEqual(['2026-06-11', null]);
    });

    it('01:30 UTC del 11 de junio = 11 de junio en Madrid (no el 11 de noche en América)', () => {
        vi.useFakeTimers();
        vi.setSystemTime(new Date('2026-06-11T01:30:00Z'));
        expect(todayLocal()).toBe('2026-06-11');
    });

    it('los dos puntos que calculaban «hoy» usan todayLocal, no toISOString en UTC', () => {
        const catalyst = readFileSync('lib/research/catalyst-label.ts', 'utf8');
        expect(catalyst).toContain('todayLocal()');
        expect(catalyst).not.toContain('toISOString().slice(0, 10)');
        const page = readFileSync('app/(root)/research/[ticker]/informe/page.tsx', 'utf8');
        expect(page).toContain('todayLocal()');
        expect(page).not.toContain('toISOString().slice(0, 10)');
    });
});
