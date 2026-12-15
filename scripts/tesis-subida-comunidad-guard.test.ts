/**
 * Guard: tesis propia subida (multi-formato, versionada, privada por
 * defecto), comunidad con adoptar/fork/suscripcion y pago solo preparado
 * tras flag (sin Stripe ni cobro).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/tesis-subida-comunidad-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
const visibilityFields = readFileSync('components/knowledge/ShareThesisForm.tsx', 'utf8')
  .split('export function UploadVisibilityFields()')[1] ?? '';
const comunidad = readFileSync('app/(root)/comunidad/page.tsx', 'utf8');
const tesis = readFileSync('app/(root)/research/[ticker]/tesis/page.tsx', 'utf8');
const routes = readFileSync('data-engine/app/api/routes/knowledge.py', 'utf8');
const library = readFileSync('data-engine/app/services/knowledge_library_service.py', 'utf8');
const ingestion = readFileSync('data-engine/app/services/document_ingestion_service.py', 'utf8');

describe('tesis subida y comunidad', () => {
  it('acepta PDF/DOCX/EPUB/MD/TXT/HTML/XLSX/CSV e imagen OCR', () => {
    for (const ext of ['.pdf', '.docx', '.epub', '.md', '.txt', '.html', '.xlsx', '.csv', '.png', '.jpg', '.webp']) {
      assert.ok(page.includes(ext), `accept incluye ${ext}`);
      assert.ok(ingestion.includes(`"${ext}"`), `backend soporta ${ext}`);
    }
    assert.ok(ingestion.includes('tesseract'), 'OCR local para imagenes');
  });

  it('privada por defecto, versionada y con descarga solo del dueno', () => {
    assert.match(page, /<UploadVisibilityFields\s*\/>/, 'subida compone el selector compartido');
    assert.match(visibilityFields, /<select\b[^>]*defaultValue="tenant_private"[^>]*name="visibility"/, 'selector inicia en privado');
    assert.match(visibilityFields, /choice === 'community'[\s\S]*name="share_confirm" required type="checkbox"/, 'compartir exige confirmación');
    assert.match(routes, /visibility: str = Form\(default="tenant_private"/, 'el backend tampoco publica por defecto');
    assert.ok(page.includes('version_of_document_id'), 'nueva version explicita');
    assert.ok(routes.includes('/documents/{document_id}/download'), 'descarga privada');
    assert.ok(library.includes('"is_latest": True'), 'versionado tipo repo');
  });

  it('comunidad: compartir, adoptar, fork y suscripcion a actualizaciones', () => {
    assert.ok(routes.includes('/community/theses'), 'listado comunidad');
    assert.ok(routes.includes('/documents/{document_id}/adopt'), 'adoptar/fork');
    assert.ok(routes.includes('/subscription/sync'), 'sincronizar suscripcion');
    assert.ok(comunidad.includes('adoptCommunityThesis'), 'UI adoptar/fork');
    assert.ok(tesis.includes('type=own_thesis&ticker='), 'subir mi tesis con ticker');
  });

  it('pago preparado tras flag, sin Stripe ni cobro', () => {
    assert.ok(library.includes('GERARAI_PAID_THESES_ENABLED'), 'flag de pago');
    assert.ok(library.includes('preparado_sin_cobro'), 'estado honesto sin cobro');
    assert.ok(!/import stripe|stripe\./i.test(library + routes), 'sin Stripe en este frente');
  });
});
