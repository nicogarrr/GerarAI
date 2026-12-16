import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

/** La tarjeta «Última tesis» no enseña veredicto ni cifras de un borrador; su texto sí, con aviso llano. */
// @ts-expect-error TS5097: node strip-types requires the extension.
const { thesisIsPublic } = await import('../lib/research/thesis-publication.ts');

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('ficha: borrador sin veredicto ni cifras en «Última tesis»', () => {
    it('solo published es pública; el helper es el que usa la ficha', () => {
        assert.equal(thesisIsPublic('published'), true);
        for (const status of ['approved', 'final', 'draft', 'review', 'changes_requested', 'insufficient_data', '', null, undefined]) {
            assert.equal(thesisIsPublic(status), false, String(status));
        }
        assert.match(page, /import \{ thesisIsPublic \} from '@\/lib\/research\/thesis-publication'/);
        assert.match(page, /thesisIsPublic\(overviewThesis\.thesis\.status\)/);

    });
    it('rating oficial solo con tesis publicada; la final auditada se marca como pendiente', () => {
        assert.match(page, /thesisIsPublic\(overviewThesis\.thesis\.status\) && visibleThesisRating\(overviewThesis\.thesis\.rating, snapshot\)/);
        assert.match(page, /<ThesisSummary thesis=\{overviewThesis\.thesis\} model=\{snapshot\.model_summary\} locale=\{locale\} \/>/);
        assert.match(page, /fichaAuditedDraftNotice/);
        const summary = readFileSync('components/research/ThesisSummary.tsx', 'utf8');
        assert.match(summary, /thesisIsPublic\(thesis\.status\)/);
        // #6208: la condición vive en canShowThesisText; el resumen solo sale con ella.
        assert.match(summary, /canShowThesisText\(thesis, model\)/);
        // La final auditada se muestra con marca de agua; el borrador se lee
        // con aviso llano y sus cifras siguen tras la puerta publicable.
        assert.match(summary, /thesis\.status === 'final'/);
        assert.match(summary, /canShowThesisFigures/);
        assert.match(summary, /draftPlain/);
    });
    it('aprobada sin publicar y borrador sin auditoría también se leen (FICHA-02)', () => {
        const summary = readFileSync('components/research/ThesisSummary.tsx', 'utf8');
        // El cuerpo no se esconde en los estados en los que toca decidir;
        // las cifras siguen tras la puerta publicable.
        assert.match(summary, /'approved', 'draft_failed_audit'/);
        assert.match(summary, /canShowThesisFigures\(thesis, model\)/);
    });
});
