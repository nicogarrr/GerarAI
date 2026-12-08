import { readFileSync } from 'node:fs';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import FiscalNotice from '@/components/taxes/FiscalNotice';

const dict = (lang: string) => JSON.parse(readFileSync(`lib/i18n/messages/${lang}/taxes.json`, 'utf8'));

describe('aviso fiscal de /taxes', () => {
  it('muestra titulo y cuerpo como nota accesible', () => {
    render(<FiscalNotice title="T aviso" body="B cuerpo" />);
    const note = screen.getByRole('note', { name: 'T aviso' });
    expect(note.textContent).toContain('T aviso');
    expect(note.textContent).toContain('B cuerpo');
  });

  it.each(['es', 'en'])('el diccionario %s trae el aviso con las tres ideas', (lang) => {
    const n = dict(lang).notice;
    expect(typeof n.title).toBe('string');
    expect(n.title.length).toBeGreaterThan(10);
    expect(n.body).toMatch(/AEAT/);
    expect(n.body).toMatch(lang === 'es' ? /no son una declaración lista para presentar/i : /not a return ready to file/);
    expect(n.body).toMatch(lang === 'es' ? /no presenta nada/ : /does not file anything/);
  });

  it('la pagina renderiza el aviso fuera del estado del informe', () => {
    const page = readFileSync('app/(root)/taxes/page.tsx', 'utf8');
    const view = page.indexOf('<TaxesView');
    const notice = page.indexOf("<FiscalNotice title={t('taxes.notice.title')} body={t('taxes.notice.body')} />");
    expect(notice).toBeGreaterThan(-1);
    expect(notice).toBeLessThan(view);
  });
});
