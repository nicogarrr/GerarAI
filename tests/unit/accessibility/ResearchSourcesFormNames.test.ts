import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/research.json';
import es from '@/lib/i18n/messages/es/research.json';

// Los formularios de añadir fuente viven en la ficha («Datos y fuentes»);
// /research/sources ya solo redirige allí (2026-12-13).
const page = readFileSync(join(process.cwd(), 'app/(root)/research/[ticker]/page.tsx'), 'utf8');

const pins = [
  {
    label: 'importar por texto',
    needle: "<MutationForm aria-label={t('research.sourcesPage.pasteFormAria')} action={importResearchSource}",
    key: 'pasteFormAria',
    es: 'Importar fuente pegando texto',
    en: 'Import source by pasting text',
  },
  {
    label: 'importar documento',
    needle: "<MutationForm aria-label={t('research.fichaUploadFormAria')} action={importResearchDocumentFile}",
    key: 'fichaUploadFormAria',
    es: 'Subir una fuente primaria',
    en: 'Upload a primary source',
  },
  {
    label: 'importar desde URL',
    needle: "<MutationForm aria-label={t('research.fichaImportUrlFormAria')} action={importResearchDocumentUrl}",
    key: 'fichaImportUrlFormAria',
    es: 'Importar documento desde una URL',
    en: 'Import document from a URL',
  },
];

describe('accesibilidad: nombres accesibles en los formularios de fuentes de la ficha', () => {
  it.each(pins)('$label: aria-label del form en la misma linea que su accion', ({ needle }) => {
    const lines = page.split('\n').filter(l => l.includes(needle));
    expect(lines).toHaveLength(1);
    expect(lines[0]).toContain('aria-label');
  });

  it('los nombres visibles para lector de pantalla son los esperados (es y en)', () => {
    for (const p of pins) {
      const esValue = p.key === 'pasteFormAria' ? es.sourcesPage[p.key] : (es as Record<string, unknown>)[p.key];
      const enValue = p.key === 'pasteFormAria' ? en.sourcesPage[p.key] : (en as Record<string, unknown>)[p.key];
      expect(esValue).toBe(p.es);
      expect(enValue).toBe(p.en);
    }
  });
});
