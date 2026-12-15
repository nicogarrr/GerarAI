import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';

const read = (path: string) => readFileSync(path, 'utf8');
async function brand(config: string | undefined, display: string | undefined = undefined) {
  vi.resetModules();
  vi.stubEnv('NEXT_PUBLIC_SUPPORT_EMAIL', config);
  vi.stubEnv('NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY', display);
  return { ...await import('@/lib/config/brand'), ...await import('@/lib/config/support-contact') };
}

afterEach(() => vi.unstubAllEnvs());

describe('public support contact', () => {
  it('has no implicit support destination without deploy configuration', async () => {
    const unconfigured = await brand(undefined);
    expect(unconfigured.SUPPORT_EMAIL).toBe('');
    expect(unconfigured.SUPPORT_EMAIL_DISPLAY).toBe('');
    expect((await brand(' internal@example.invalid ')).SUPPORT_EMAIL).toBe('internal@example.invalid');
  });

  it('any address approved by the owner can be configured, including his own', async () => {
    // Decisión de Nico (15-dic-2026): su correo SE QUEDA como contacto de
    // soporte cuando se declara explícitamente; ya no hay lista de exclusión.
    const own = 'titular@example.invalid';
    expect((await brand(own)).SUPPORT_EMAIL).toBe(own);
    expect((await brand(undefined, own)).SUPPORT_EMAIL_DISPLAY).toBe(own);
    expect((await brand('internal@example.invalid', ' support@example.invalid ')).SUPPORT_EMAIL_DISPLAY).toBe('support@example.invalid');
    expect(read('Dockerfile')).toContain('ENV NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY=$NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY');
    expect(read('docker-compose.frontend.yml')).toContain('NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY: ${NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY:-}');
  });

  it('security.txt reads the display value from the server-only module', () => {
    const route = read('app/.well-known/security.txt/route.ts');
    expect(route).toContain("from '@/lib/config/support-contact'");
    expect(route).not.toContain('lib/config/brand');
    expect(route).toContain('SUPPORT_EMAIL_DISPLAY');
  });

  it('public pages and help read the display value server-side; client components get a prop', () => {
    for (const path of ['app/(public)/privacidad/page.tsx', 'app/(public)/terminos/page.tsx', 'app/(public)/forgot-password/page.tsx', 'app/(public)/help/page.tsx']) {
      const source = read(path);
      expect(source).toContain('SUPPORT_EMAIL_DISPLAY');
      expect(source).not.toMatch(/\bSUPPORT_EMAIL\b(?!_DISPLAY)/);
    }
    const help = read('components/help/HelpTabs.tsx');
    expect(help).toContain('supportEmailDisplay');
    expect(help).not.toMatch(/\bSUPPORT_EMAIL\b/);
  });
});
