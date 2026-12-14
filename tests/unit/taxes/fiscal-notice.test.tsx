import { readFileSync } from 'node:fs';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import FiscalNotice from '@/components/taxes/FiscalNotice';

const dict = (lang: string) => JSON.parse(readFileSync(`lib/i18n/messages/${lang}/taxes.json`, 'utf8'));

describe('aviso fiscal de /taxes', () => {
  it('fuera de la vista por defecto; la (i) abre titulo, cuerpo integro y fuentes', () => {
    render(<FiscalNotice title="T aviso" body="B cuerpo" sourcesLabel="Fuentes:" manualLabel="Manual" modeloLabel="Modelo" />);
    expect(screen.queryByText('B cuerpo')).toBeNull();
    const trigger = screen.getByRole('button', { name: 'Más información: T aviso' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(trigger);
    expect(screen.getByText('B cuerpo')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Manual' })).toHaveAttribute('href', expect.stringContaining('agenciatributaria.gob.es'));
    expect(screen.getByRole('link', { name: 'Modelo' })).toHaveAttribute('href', expect.stringContaining('agenciatributaria.gob.es'));
  });

  it.each(['es', 'en'])('el diccionario %s trae el aviso con las tres ideas', (lang) => {
    const n = dict(lang).notice;
    expect(typeof n.title).toBe('string');
    expect(n.title.length).toBeGreaterThan(10);
    expect(n.body).toMatch(/AEAT/);
    expect(n.body).toMatch(lang === 'es' ? /no son una declaración lista para presentar/i : /not a return ready to file/);
    expect(n.body).toMatch(lang === 'es' ? /no presenta nada/ : /does not file anything/);
  });
});
