/**
 * Guard F142 (formulario de subida de conocimiento localizado y guiado):
 * /knowledge?tab=subir mezclaba campos sin etiqueta visible con valores de
 * ejemplo en inglés («book», «en», «Choose File» del navegador en-US) y un
 * textbox libre de tipo que no declaraba el vocabulario aceptado. Ahora:
 * etiquetas visibles en español, selects con el vocabulario real del
 * backend (KNOWLEDGE_DOCUMENT_TYPES, language es|en) y disparador de
 * archivo en español.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/knowledge-upload-form-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
const upload = readFileSync('components/forms/FileUploadInput.tsx', 'utf8');
const backend = readFileSync('data-engine/app/services/knowledge_library_service.py', 'utf8');
const backendRoutes = readFileSync('data-engine/app/api/routes/knowledge.py', 'utf8');

describe('knowledge upload form guard (F142)', () => {
  it('cada campo tiene etiqueta visible asociada', () => {
    // La etiqueta sale del diccionario (es/en); el español sigue siendo el de referencia.
    const esK = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
    for (const [id, key, label] of [
      ['kw-title', 'titleLabel', 'Título'],
      ['kw-collection', 'colCollection', 'Colección'],
      ['kw-author', 'authorLabel', 'Autor'],
      ['kw-doctype', 'typeLabel', 'Tipo de documento'],
      ['kw-pubdate', 'publicationDateLabel', 'Fecha de publicación'],
      ['kw-language', 'languageLabel', 'Idioma del documento'],
    ]) {
      assert.ok(page.includes(`htmlFor="${id}">{t('knowledge.${key}')}`), `etiqueta ${label}`);
      assert.equal(esK[key], label, `etiqueta ${label} en español`);
    }
  });

  it('el tipo es un select con el vocabulario exacto del backend', () => {
    const typesBlock = backend.match(/KNOWLEDGE_DOCUMENT_TYPES = \{([^}]*)\}/);
    assert.ok(typesBlock, 'KNOWLEDGE_DOCUMENT_TYPES localizado');
    const backendTypes = [...typesBlock[1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]).sort();
    assert.deepEqual(backendTypes, ['article', 'book', 'fund_letter', 'historical_case', 'own_thesis', 'paper', 'personal_note', 'personal_postmortem', 'sector_report', 'third_party_thesis']);
    for (const t of backendTypes) {
      assert.ok(page.includes(`value="${t}"`), `option ${t} presente`);
    }
    assert.equal(page.includes('name="document_type" defaultValue="book" placeholder'), false, 'sin textbox libre de tipo');
  });

  it('el idioma es un select es|en (el backend rechaza otros)', () => {
    assert.match(page, /name="language" defaultValue="en" required/, 'select de idioma');
    const esK = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
    assert.ok(page.includes(`<option value="es">{t('knowledge.languageEs')}</option>`) && esK.languageEs === 'Español', 'opción Español');
    assert.ok(page.includes(`<option value="en">{t('knowledge.languageEn')}</option>`) && esK.languageEn === 'Inglés', 'opción Inglés');
    assert.match(backendRoutes, /normalized_language not in \("en", "es"\)/, 'el backend sigue validando es|en');
  });

  it('el selector de archivo habla español, no el idioma del navegador', () => {
    const esErrors = JSON.parse(readFileSync('lib/i18n/messages/es/errors.json', 'utf8'));
    assert.equal(esErrors.upload.choose, 'Elegir archivo', 'disparador en español');
    assert.ok(upload.includes("t('errors.upload.choose')"), 'el disparador consume la clave i18n');
    assert.equal(esErrors.upload.noFile, 'Ningún archivo seleccionado', 'estado vacío en español');
    assert.ok(upload.includes("t('errors.upload.noFile')"), 'el estado vacío consume la clave i18n');
    assert.match(upload, /className="sr-only"/, 'input nativo oculto pero accesible');
  });
});

it('un duplicado se devuelve como aviso de validación, antes de cualquier cambio de precio', () => {
  const actions = readFileSync('lib/actions/research-tools.actions.ts', 'utf8');
  const uploadAction = actions.slice(actions.indexOf('export async function uploadKnowledgeDocument('), actions.indexOf('export type FormMutationResult'));
  assert.match(uploadAction, /error\.statusCode === 409[\s\S]*?domainCode === 'knowledge_upload_duplicate'[\s\S]*?throw new ValidationError\([^\n]+, 'duplicate_upload'\)/);
  assert.ok(uploadAction.indexOf("'duplicate_upload'") < uploadAction.indexOf("method: 'PATCH'"));
  const resultAction = actions.slice(actions.indexOf('export async function uploadKnowledgeDocumentResult('));
  assert.match(resultAction, /duplicate_upload: t\('knowledge\.duplicateUpload'\)/);
});
