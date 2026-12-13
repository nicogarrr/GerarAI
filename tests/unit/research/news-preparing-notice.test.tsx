import React from 'react';
import { readFileSync } from 'node:fs';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ preparing: vi.fn(), locale: '', language: '' }));
vi.mock('@/lib/research/news-preparing', () => ({ getNewsPreparing: (t: string) => mocks.preparing(t) }));
vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => mocks.locale ? { value: mocks.locale } : undefined }),
  headers: async () => new Headers(mocks.language ? { 'Accept-Language': mocks.language } : {}),
}));
vi.mock('@/components/research/DcaPreparingRefresh', () => ({ default: () => <span data-testid="refresh" /> }));
import { NewsPreparingNotice } from '@/components/research/NewsPreparingNotice';

function expectSingleNewsNotice(source: string): void {
  expect(source.match(/<NewsPreparingNotice\s/g)?.length ?? 0).toBe(1);
}

describe('NewsPreparingNotice', () => {
  beforeEach(() => { mocks.preparing.mockReset(); mocks.locale = ''; mocks.language = ''; });

  it('con la petición de noticias pendiente dice «preparando» y se recarga sola', async () => {
    mocks.preparing.mockResolvedValue(true);
    render(await NewsPreparingNotice({ ticker: 'ABCD', fallback: <p>Sin noticias recientes de esta empresa.</p> }));
    const el = screen.getByTestId('news-preparing');
    expect(el).toHaveTextContent('Preparando las noticias de esta empresa');
    expect(screen.getByTestId('refresh')).toBeInTheDocument();
    expect(screen.queryByText('Sin noticias recientes de esta empresa.')).not.toBeInTheDocument();
    expect(mocks.preparing).toHaveBeenCalledWith('ABCD');
  });

  it.each([
    ['en-GB,en;q=0.9', 'Preparing this company'],
    ['fr-FR', 'Preparando las noticias'],
    ['', 'Preparando las noticias'],
  ])('sin cookie negocia Accept-Language o aplica el español por defecto: %s', async (language, message) => {
    mocks.language = language;
    mocks.preparing.mockResolvedValue(true);
    render(await NewsPreparingNotice({ ticker: 'ABCD', fallback: null }));
    expect(screen.getByTestId('news-preparing')).toHaveTextContent(message);
  });

  it('la preferencia de idioma prevalece sobre la cabecera', async () => {
    mocks.language = 'es';
    mocks.locale = 'en';
    mocks.preparing.mockResolvedValue(true);
    render(await NewsPreparingNotice({ ticker: 'ABCD', fallback: null }));
    expect(screen.getByTestId('news-preparing')).toHaveTextContent("Preparing this company's news");
  });

  it('sin nada pendiente enseña el vacío de siempre y no refresca', async () => {
    mocks.preparing.mockResolvedValue(false);
    render(await NewsPreparingNotice({ ticker: 'ABCD', fallback: <p>Sin noticias recientes de esta empresa.</p> }));
    expect(screen.getByText('Sin noticias recientes de esta empresa.')).toBeInTheDocument();
    expect(screen.queryByTestId('news-preparing')).not.toBeInTheDocument();
    expect(screen.queryByTestId('refresh')).not.toBeInTheDocument();
  });

  it('acepta JSX multilínea, pero detecta un aviso ausente o duplicado', () => {
    expectSingleNewsNotice('<NewsPreparingNotice\n ticker="A" />');
    expectSingleNewsNotice('<NewsPreparingNotice\r\n ticker="A" />');
    expect(() => expectSingleNewsNotice('<NewsPreparingNoticeOther />')).toThrow();
    expect(() => expectSingleNewsNotice('<NewsPreparingNotice ticker="A" /><NewsPreparingNotice\n ticker="B" />')).toThrow();
  });

  it('mantiene una sola lista y un solo aviso en el archivo de Fuentes, sin repetirlos en Resumen (#7771)', () => {
    const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
    expectSingleNewsNotice(page);
    expect(page.match(/<NewsEventsFlow\s/g)).toHaveLength(1);
    expect(page).toMatch(/optionalSection\('noticias', [^\n]*buildNoticiasSection\)/);
    const archive = page.slice(page.indexOf('const buildNoticiasSection'), page.indexOf('<NewsEventsFlow'));
    expectSingleNewsNotice(archive);
    expect(archive).toContain('!fichaNewsError && newsEvents.length === 0 && newsPage === 1');
    expect(archive).toContain('getNewsPreparing(ticker)');
  });
});
