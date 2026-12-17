import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { alertSkipNote } from '@/lib/alerts/skip-note';
// @ts-expect-error TS5097: import con extensión para el runner de node.
import { translateMessage } from '@/lib/i18n/translate.ts';

describe('alertSkipNote', () => {
    it('explains a rule skipped because a trading session is missing (#3274)', () => {
        expect(alertSkipNote('skipped_session_gap')).toMatch(/falta una sesión/);
    });

    it('names the stored close and says when the rule will be evaluated again', () => {
        // Antes decía solo «dato desactualizado»: ni qué cierre había ni con
        // cuál se compararía.
        expect(alertSkipNote('skipped_stale_observation', undefined, { date: '28 nov 2026' })).toBe(
            'último cierre 28 nov 2026; se evaluará con el cierre de hoy',
        );
        expect(alertSkipNote('skipped_stale_observation')).toBe(
            'el último cierre guardado es antiguo; se evaluará con el cierre de hoy',
        );
    });

    it('translates the notes to English instead of hardcoding Spanish', () => {
        const enT = (key: Parameters<typeof translateMessage>[1], vars?: Parameters<typeof translateMessage>[2]) =>
            translateMessage('en', key, vars);
        expect(alertSkipNote('skipped_stale_observation', enT, { date: '28 Nov 2026' })).toBe(
            "last close 28 Nov 2026; it will be evaluated with today's close",
        );
        expect(alertSkipNote('skipped_session_gap', enT)).toMatch(/trading session is missing/);
    });

    it('explains a rule waiting for the current session price', () => {
        expect(alertSkipNote('skipped_awaiting_session_price')).toMatch(/sesión en curso/);
        const enT = (key: Parameters<typeof translateMessage>[1], vars?: Parameters<typeof translateMessage>[2]) =>
            translateMessage('en', key, vars);
        expect(alertSkipNote('skipped_awaiting_session_price', enT)).toMatch(/session in progress/);
    });

    it('adds nothing for a normal evaluation', () => {
        expect(alertSkipNote('ok')).toBeNull();
        expect(alertSkipNote(undefined)).toBeNull();
    });

    it('is what the alerts card renders for every skip status, with the close date', () => {
        const src = readFileSync(join(process.cwd(), 'components/alerts/AlertsManager.tsx'), 'utf8');
        // Con el traductor del locale elegido: sin `ti` la nota saldría
        // siempre en español, también en la UI en inglés. La fecha es la del
        // cierre que el motor guardó en last_result.observation.
        expect(src).toContain('alertSkipNote(alert.lastResultStatus, ti, {');
        expect(src).toContain('date: alert.lastCloseDate ? f.formatUserDate(alert.lastCloseDate) : null');
        expect(src).not.toContain("=== 'skipped_stale_observation'");
    });
});
