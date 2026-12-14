import { AxeBuilder } from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación local con datos de prueba.');

for (const width of [390, 1373]) {
    test.describe(`Estado del servicio a ${width}px`, () => {
        const mobile = width === 390;
        test.use({ viewport: { width, height: mobile ? 844 : 665 }, isMobile: mobile, hasTouch: mobile, serviceWorkers: 'block' });

        for (const locale of ['es', 'en']) {
            test(`${locale}: degradado, reintento por teclado, desconexión y recuperación`, async ({ page, context, baseURL }) => {
                const es = locale === 'es';
                await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
                let state = 'degraded';
                await page.route('**/api/backend-status', route => route.fulfill({
                    status: state === 'down' ? 503 : 200,
                    json: { status: state },
                }));
                await page.goto('/paper-trading');
                const banner = page.locator('[data-service-banner]');
                const message = banner.getByRole('status');
                const details = banner.getByRole('link', { name: es ? 'Ver el estado del servicio' : 'See the service status' });
                const retry = banner.getByRole('button', { name: es ? 'Reintentar' : 'Retry' });
                await expect(message).toContainText(es ? 'Degradado:' : 'Degraded:', { timeout: 30_000 });
                await expect(details).toHaveAttribute('href', '/estado');
                for (const control of [details, retry]) {
                    const box = await control.boundingBox();
                    expect(box?.width).toBeGreaterThanOrEqual(44);
                    expect(box?.height).toBeGreaterThanOrEqual(44);
                }
                const audit = await new AxeBuilder({ page }).include('[data-service-banner]').withRules(['color-contrast']).analyze();
                expect(audit.violations).toEqual([]);
                expect(audit.passes.length).toBeGreaterThan(0);

                if (!mobile) {
                    // La banda no puede tapar la primera fila del menú fijo.
                    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
                    await expect.poll(() => page.evaluate(() => {
                        const header = document.querySelector('header.header')!.getBoundingClientRect();
                        const menu = document.querySelector('aside')!.getBoundingClientRect();
                        return menu.top - header.bottom;
                    })).toBeGreaterThanOrEqual(0);
                    await page.evaluate(() => window.scrollTo(0, 0));
                }

                await details.focus();
                await page.keyboard.press('Tab');
                await expect(retry).toBeFocused();
                await expect(retry).toHaveCSS('outline-style', 'solid');
                state = 'down';
                await page.keyboard.press('Enter');
                await expect(message).toContainText(es ? 'Fallo detectado' : 'Failure detected');
                await expect(retry).toBeFocused();
                expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);

                await context.setOffline(true);
                await expect(page.locator('[data-online-banner]')).toBeVisible();
                await expect(banner).toHaveCount(0);
                state = 'degraded';
                await context.setOffline(false);
                await expect(message).toContainText(es ? 'Degradado:' : 'Degraded:');
                await expect(page.locator('[data-online-banner]')).toHaveCount(0);

                state = 'ok';
                await retry.focus();
                await page.keyboard.press('Space');
                await expect(banner).toHaveCount(0);
            });
        }
    });
}
