import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

/**
 * CT-01 (auditoría maestra 2026-12-15): el social de tesis (votos,
 * comentarios, seguir, colecciones, fork, propuestas, historial) y el
 * botón de compartir enlace solo vivían en /research/[ticker]/tesis,
 * que en producción redirige a la ficha: inalcanzables. Deben montarse
 * en la sección Tesis de la ficha, tras la frontera lazy de la vista.
 */
const ficha = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const lazy = readFileSync('components/research/FichaViewLazy.tsx', 'utf8');

describe('CT-01: social de tesis accesible en la ficha', () => {
    it('la ficha monta comunidad, panel social y botón de compartir', () => {
        expect(ficha).toContain('<ThesisCommunityCard ticker={ticker} votes={communityVotes} comments={communityComments} />');
        expect(ficha).toContain('<ThesisSocialPanel ticker={ticker} state={socialState} />');
        expect(ficha).toContain('<ThesisShareButton key={ticker}');
    });

    it('los tres componentes entran por la frontera lazy de la vista Tesis', () => {
        for (const name of ['ThesisCommunityCard', 'ThesisSocialPanel', 'ThesisShareButton']) {
            expect(lazy).toContain(`export const ${name} = dynamic(`);
            expect(ficha).not.toContain(`from '@/components/research/${name}'`);
        }
    });

    it('la ficha lee votos, comentarios, estado social y enlace en paralelo', () => {
        expect(ficha).toContain('getThesisVotes(ticker)');
        expect(ficha).toContain('getThesisComments(ticker)');
        expect(ficha).toContain('getThesisSocialState(ticker)');
        expect(ficha).toContain('getThesisShareState(ticker)');
    });
});
