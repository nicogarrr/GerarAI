import { fireEvent, render, screen } from '@testing-library/react';
import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de ramas de app/(root)/risk/page.tsx (puerta >=85% por archivo,
// aviso del auditor 30-nov-2026 en #6055: la página estaba en 0/0).
// Variantes: panel con datos, motor caído (BackendOffline) y otro error
// (se propaga). Además guarda la caja atómica de 44px del enlace
// «Inteligencia de cartera» (auditoría 375px: el inline partía en dos
// líneas y el ::before solo cubría el primer fragmento).
const mocks = vi.hoisted(() => ({
  locale: 'es',
  getRiskDashboard: vi.fn(),
}));

vi.mock('next/navigation', () => ({ usePathname: () => '/risk' }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ tradingHorizon: null }) }));
vi.mock('next/headers', () => ({
  headers: async () => new Headers({ 'accept-language': 'es-ES' }),
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
}));
vi.mock('@/lib/actions/risk.actions', () => ({ getRiskDashboard: mocks.getRiskDashboard }));
// Se conserva el popover real: el enlace no existe en el HTML inicial.
vi.mock('@/components/risk/RiskDashboardView', () => ({ default: () => null }));
vi.mock('@/components/system/BackendOffline', () => ({
  default: ({ feature }: { feature: string }) => <div data-testid="backend-offline">{feature}</div>,
}));

import RiskPage, { generateMetadata } from '@/app/(root)/risk/page';
import { AppError } from '@/lib/types/errors';

async function renderHtml() {
  const page = await RiskPage();
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
  mocks.getRiskDashboard.mockReset().mockResolvedValue({});
});

describe('/risk: cobertura de ramas', () => {
  it('con datos: cabecera y enlace a Inteligencia como caja atómica de 44px sin pseudo', async () => {
    render(await RiskPage());
    expect(screen.getByRole('heading', { name: /Exposiciones de cartera/ })).toBeVisible();
    expect(screen.queryByTestId('backend-offline')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Exposiciones de cartera/ }));
    const link = await screen.findByRole('link', { name: 'Inteligencia de cartera' });
    expect(link).toHaveAttribute('href', '/portfolio/intelligence');
    expect(link).toHaveClass('inline-flex', 'min-h-11', 'items-center', 'underline');
    expect(link.className).not.toMatch(/before:|after:/);
  });

  it('motor caído: BackendOffline con el nombre de la pantalla', async () => {
    mocks.getRiskDashboard.mockRejectedValueOnce(new AppError('motor caído', 'EXTERNAL_API_ERROR'));
    const html = await renderHtml();
    expect(html).toContain('backend-offline');
  });

  it('otro error (4xx) se propaga, no se disfraza de motor caído', async () => {
    const error = new AppError('no encontrado', 'RESEARCH_API_ERROR', 404);
    mocks.getRiskDashboard.mockRejectedValueOnce(error);
    await expect(RiskPage()).rejects.toBe(error);
  });

  it('generateMetadata usa el título propio de riesgo', async () => {
    expect((await generateMetadata()).title).toBe('Exposiciones de cartera');
  });
});
