/**
 * Diseño 2026-12-12 (orden de Nicolás: fuera el texto pequeño que no sirve):
 * Cerebro sin nota que duplica el saludo, cabecera móvil en una fila, chips
 * y sugerencias a 14 px, aviso de pausa legible sin jerga visible, FAB que
 * tapa menos; Alertas con la cifra grande y la telemetría colapsada (no
 * borrada) tras el último disparo. El descargo sigue visible.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const src = (path: string) => readFileSync(join(ROOT, path), 'utf8');

describe('Cerebro: jerarquía legible sin ruido duplicado', () => {
    it('no pinta la nota que duplicaba el saludo y mantiene el descargo', () => {
        const s = src('components/brain/GlobalBrainPanel.tsx');
        expect(s).not.toContain('singleChatNote');
        expect(s).toContain("t('brain.panel.disclaimer')");
    });

    it('cabecera móvil que envuelve sin recortar acciones y chips/sugerencias a 14 px', () => {
        const s = src('components/brain/GlobalBrainPanel.tsx');
        // flex-nowrap recortaba el botón de cerrar a 390 px: la cabecera
        // envuelve (flex-wrap) y la pastilla baja de línea antes de empujar.
        expect(s).toContain('flex flex-row flex-wrap items-center justify-between');
        expect(s).not.toContain('flex flex-row flex-nowrap');
        expect(s).toContain('px-4 py-1.5 text-sm text-slate-200');
        expect(s).not.toContain('px-3 py-1 text-xs text-slate-300');
    });

    it('aviso de pausa a 14 px y la jerga solo como title del botón', () => {
        const s = src('components/ai/AiAvailabilityNotice.tsx');
        expect(s).toContain('text-sm leading-6 text-gray-200');
        expect(s).toContain("title={t('brain.aiAvailability.localOnly')}");
        expect(s).not.toContain('text-gray-200/70">{t(');
    });

    it('sin FAB: el Cerebro cerrado no pinta nada fijo sobre el contenido', () => {
        const s = src('components/brain/GlobalBrain.tsx');
        expect(s).not.toContain('brain-fab');
        expect(s).toContain('return null;');
        const header = src('components/brain/HeaderBrainButton.tsx');
        expect(header).toContain('min-w-11');
    });
});

describe('Alertas: cifra grande, telemetría colapsada, disparadas primero', () => {
    it('precio/distancia a 16 px y telemetría tras <details>', () => {
        const s = src('components/alerts/AlertsManager.tsx');
        expect(s).toContain('text-base text-gray-300 tabular-nums');
        expect(s).toContain('<details className="mt-1">');
        // Nada se pierde: creada y motor siguen en el DOM, colapsados.
        expect(s).toContain("ti('alerts.list.createdAt'");
        expect(s).toContain("ti('alerts.list.motorEvaluated'");
    });

    it('la sección de disparadas va antes que la lista de reglas', () => {
        const s = src('components/alerts/AlertsManager.tsx');
        expect(s.indexOf('id="disparadas"')).toBeLessThan(s.indexOf('<AlertsList'));
        expect(s).toContain('text-base font-semibold text-gray-100');
    });
});
