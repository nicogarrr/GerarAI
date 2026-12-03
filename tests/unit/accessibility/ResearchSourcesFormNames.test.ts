import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/research.json';
import es from '@/lib/i18n/messages/es/research.json';

const page = readFileSync(join(process.cwd(), 'app/(root)/research/sources/page.tsx'), 'utf8');

const pins = [
  {
    label: 'filtro',
    needle: "<form aria-label={t('research.sourcesPage.filterFormAria')} action=\"/research/sources\"",
    es: 'Filtrar fuentes',
    en: 'Filter sources',
  },
  {
    label: 'importar por texto',
    needle: "<MutationForm aria-label={t('research.sourcesPage.pasteFormAria')} action={importResearchSource}",
    es: 'Importar fuente pegando texto',
    en: 'Import source by pasting text',
  },
  {
    label: 'importar documento',
    needle: "<MutationForm aria-label={t('research.sourcesPage.fileFormAria')} action={importResearchDocumentFile}",
    es: 'Importar un documento como fuente',
    en: 'Import a document as a source',
  },
  {
    label: 'importar desde URL',
    needle: "<MutationForm aria-label={t('research.sourcesPage.urlFormAria')} action={importResearchDocumentUrl}",
    es: 'Importar fuente desde una URL',
    en: 'Import source from a URL',
  },
];

describe('accesibilidad: nombres accesibles en los formularios de /research/sources', () => {
  it.each(pins)('$label: aria-label del form en la misma linea que su accion', ({ needle }) => {
    const lines = page.split('\n').filter(l => l.includes(needle));
    expect(lines).toHaveLength(1);
    expect(lines[0]).toContain('aria-label');
  });

  it('los nombres visibles para lector de pantalla son los esperados (es y en)', () => {
    for (const p of pins) {
      const key = p.needle.match(/sourcesPage\.(\w+)/)![1] as keyof typeof es.sourcesPage;
      expect(es.sourcesPage[key]).toBe(p.es);
      expect((en.sourcesPage as Record<string, string>)[key]).toBe(p.en);
    }
  });
});
