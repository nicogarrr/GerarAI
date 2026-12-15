import { expect, test } from '@playwright/test';

test.describe('entrada al formulario de acceso en móvil', () => {
  test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');
  test.use({ viewport: { width: 320, height: 480 }, hasTouch: true, isMobile: true });

  test('conserva el orden de foco con o sin proveedores de acceso', async ({ page, baseURL }, testInfo) => {
    const origin = new URL(baseURL ?? 'http://127.0.0.1').origin;
    const unexpectedWrites: string[] = [];
    await page.route('**/*', (route) => {
      const request = route.request();
      if (new URL(request.url()).origin !== origin) return route.abort();
      if (!['GET', 'HEAD'].includes(request.method())) {
        unexpectedWrites.push(new URL(request.url()).pathname);
        return route.abort();
      }
      return route.continue();
    });
    await page.goto('/sign-in');
    await expect(page.getByRole('button', { name: 'Iniciar sesión', exact: true })).toBeEnabled();
    const email = page.locator('#email');
    const password = page.locator('#password');
    const skipLink = page.getByRole('link', { name: 'Saltar al contenido' });
    const providers = page.getByRole('button', { name: /^Continuar con (Google|Apple|GitHub)$/ });
    const providerNames = await providers.allTextContents();
    testInfo.annotations.push({ type: 'proveedores', description: providerNames.join(', ') || 'ninguno' });

    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    await expect(email).not.toBeFocused();
    await page.keyboard.press('Tab');
    await expect(skipLink).toBeFocused();

    // Verificar el orden relativo, sin acoplar el test al número de enlaces
    // legales ni a los proveedores habilitados por el despliegue.
    const visited: string[] = [];
    const maxTabs = 12;
    for (let i = 0; i < maxTabs; i++) {
      await page.keyboard.press('Tab');
      if (await email.evaluate((field) => document.activeElement === field)) break;
      const focusedProvider = await providers.evaluateAll((buttons) =>
        buttons.find((button) => button === document.activeElement)?.textContent);
      if (focusedProvider !== undefined && focusedProvider !== null) visited.push(focusedProvider);
    }
    expect(visited).toEqual(providerNames);
    await expect(email).toBeFocused();

    await password.tap();
    await expect(password).toBeFocused();
    const toggle = page.getByRole('button', { name: 'Mostrar contraseña' });
    const target = await toggle.boundingBox();
    expect(target?.width).toBeGreaterThanOrEqual(44);
    expect(target?.height).toBeGreaterThanOrEqual(44);
    await toggle.tap();
    await expect(password).toHaveAttribute('type', 'text');
    expect(unexpectedWrites).toEqual([]);
  });
});
