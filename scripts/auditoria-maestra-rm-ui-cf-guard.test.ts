/**
 * Auditoría maestra 2026-12-15, tanda RM-07/RM-12/UI-06/UI-11/CF-12:
 * - RM-07: el redirect /screeners conserva universo=watchlist.
 * - RM-12: claves repetidas (?ticker=A&ticker=B) no tiran noticias/insider/políticos.
 * - UI-06: el skip-link global (#content) tiene destino en deals y estrategias.
 * - UI-11: sin transition-all en el panel del Cerebro.
 * - CF-12: la neutralización CSV cubre arrays/objetos (ver taxes-export-guard).
 *
 * Ejecución: node --experimental-strip-types --test scripts/auditoria-maestra-rm-ui-cf-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

describe('auditoría maestra: RM-07/RM-12/UI-06/UI-11', () => {
    it('RM-07: /screeners reenvía universo al redirect', () => {
        assert.match(read('app/(root)/screeners/page.tsx'), /'universo'/);
    });

    it('RM-12: noticias e insider normalizan claves repetidas con firstSearchParam', () => {
        const news = read('app/(root)/research/news/page.tsx');
        assert.match(news, /firstSearchParam\(query\.ticker\)/);
        assert.match(news, /firstSearchParam\(query\.lane\)/);
        assert.match(news, /firstSearchParam\(query\.pagina\)/);
        const insider = read('app/(root)/insider/page.tsx');
        assert.match(insider, /firstSearchParam\(query\.ticker\)/);
        assert.match(insider, /firstSearchParam\(query\.vista\)/);
        const politicians = read('components/insider/PoliticiansListSection.tsx');
        assert.match(politicians, /firstParam\(sp\.q\)/);
        assert.match(politicians, /string \| string\[\]/);
    });

    it('UI-06: deals, detalle de deal y estrategias tienen id="content"', () => {
        for (const path of [
            'app/(root)/deals/page.tsx',
            'app/(root)/deals/[id]/page.tsx',
            'app/(root)/propicks/estrategias/page.tsx',
        ]) {
            const mains = read(path).match(/<main [^>]*>/g) ?? [];
            assert.ok(mains.length > 0, path);
            for (const main of mains) assert.match(main, /id="content"/, `${path}: ${main}`);
        }
    });

    it('UI-11: el panel del Cerebro no usa transition-all', () => {
        assert.doesNotMatch(read('components/brain/GlobalBrainPanel.tsx'), /transition-all/);
    });
});
