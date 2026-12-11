import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';

const read = (path: string) => readFileSync(path, 'utf8');
async function brand(config: string | undefined, display: string | undefined = undefined) {
  vi.resetModules();
  vi.stubEnv('NEXT_PUBLIC_SUPPORT_EMAIL', config);
  vi.stubEnv('NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY', display);
  return import('@/lib/config/brand');
}

afterEach(() => vi.unstubAllEnvs());

describe('public support contact', () => {
  it('does not publish the legacy fallback, even when entered as the public address', async () => {
    const unconfigured = await brand(undefined);
    expect(unconfigured.SUPPORT_EMAIL).toBeTruthy();
    expect(unconfigured.SUPPORT_EMAIL_DISPLAY).toBe('');
    expect((await brand(undefined, ` ${unconfigured.SUPPORT_EMAIL.toUpperCase()} `)).SUPPORT_EMAIL_DISPLAY).toBe('');
  });

  it('displays configured public contact and uses the frontend build input', async () => {
    expect((await brand('internal@example.invalid')).SUPPORT_EMAIL_DISPLAY).toBe('');
    expect((await brand('internal@example.invalid', ' support@example.invalid ')).SUPPORT_EMAIL_DISPLAY).toBe('support@example.invalid');
    expect(read('Dockerfile')).toContain('ENV NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY=$NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY');
    expect(read('docker-compose.frontend.yml')).toContain('NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY: ${NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY:-}');
  });

  it('uses only the public selector in both layers of /help', () => {
    for (const path of ['components/help/HelpTabs.tsx', 'app/(public)/layout.tsx']) {
      const source = read(path);
      expect(source).toContain('mailto:${SUPPORT_EMAIL_DISPLAY}');
      expect(source).not.toMatch(/\bSUPPORT_EMAIL\b/);
    }
  });
});
