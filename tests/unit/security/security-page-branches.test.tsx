import { prerender } from 'react-dom/static';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de ramas de app/(root)/security/page.tsx (puerta >=85% por
// archivo, aviso del auditor 30-nov-2026 en #6055: la página estaba en
// 0/0). Variantes: sin sesión (redirectToSignIn), estado 2FA disponible o
// desconocido, restablecer por correo configurado o no, email ausente
// (?? ''). Además guarda la caja atómica de 44px del enlace «restablecer
// contraseña» (auditoría 375px: el inline partía en dos líneas y el
// ::before solo cubría el primer fragmento).
const mocks = vi.hoisted(() => ({
  locale: 'es',
  requireAuthenticatedUser: vi.fn(),
  redirectToSignIn: vi.fn(() => 'REDIRECT_TO_SIGNIN'),
  getTwoFactorStatus: vi.fn(),
  isPasswordResetEmailConfigured: vi.fn(),
}));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.requireAuthenticatedUser }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn: mocks.redirectToSignIn }));
vi.mock('@/lib/actions/auth.actions', () => ({ getTwoFactorStatus: mocks.getTwoFactorStatus }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: mocks.isPasswordResetEmailConfigured }));
// Componentes client ajenos a las ramas de la página: stubs neutros.
vi.mock('@/components/security/TwoFactorSettings', () => ({ default: () => null }));
vi.mock('@/components/security/ChangePassword', () => ({ default: () => null }));
vi.mock('@/components/security/PrivacySettings', () => ({ default: () => null }));
vi.mock('@/components/pwa/InstallApp', () => ({ default: () => null }));
vi.mock('@/components/ui/panel', () => ({
  Panel: ({ children }: { children?: ReactNode }) => <>{children}</>,
}));

import SecurityPage, { generateMetadata } from '@/app/(root)/security/page';

async function renderHtml() {
  const page = await SecurityPage();
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
  mocks.requireAuthenticatedUser.mockReset().mockResolvedValue({ email: 'nico@example.com' });
  mocks.redirectToSignIn.mockClear();
  mocks.getTwoFactorStatus.mockReset().mockResolvedValue({ success: true, enabled: true });
  mocks.isPasswordResetEmailConfigured.mockReset().mockReturnValue(true);
});

describe('/security: cobertura de ramas', () => {
  it('sin sesión redirige al acceso sin consultar nada más', async () => {
    mocks.requireAuthenticatedUser.mockRejectedValueOnce(new Error('sin sesión'));
    await expect(SecurityPage()).resolves.toBe('REDIRECT_TO_SIGNIN');
    expect(mocks.redirectToSignIn).toHaveBeenCalledOnce();
    expect(mocks.getTwoFactorStatus).not.toHaveBeenCalled();
  });

  it('con 2FA disponible y SMTP: «restablecer contraseña» es caja atómica de 44px sin pseudo', async () => {
    const html = await renderHtml();
    expect(html).toContain('nico@example.com');
    expect(html).toContain('inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200');
    expect(html).not.toContain('before:');
    expect(html).not.toContain('two-factor-unavailable');
  });

  it('2FA desconocido, sin SMTP y email ausente: aviso 2FA y sin enlace de restablecimiento', async () => {
    mocks.requireAuthenticatedUser.mockResolvedValueOnce({});
    mocks.getTwoFactorStatus.mockResolvedValueOnce({ success: false });
    mocks.isPasswordResetEmailConfigured.mockReturnValueOnce(false);
    const html = await renderHtml();
    expect(html).toContain('two-factor-unavailable');
    expect(html).not.toContain('restablecimiento por correo no está configurado');
    expect(html).not.toContain('/forgot-password');
  });

  it('generateMetadata usa el título propio de seguridad', async () => {
    expect((await generateMetadata()).title).toBe('Seguridad');
  });
});
