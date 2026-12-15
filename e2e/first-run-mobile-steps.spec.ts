import { expect, test } from '@playwright/test';

test.describe('Primera entrada: pasos legibles y operables', () => {
    test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');
    test.use({ viewport: { width: 320, height: 640 }, hasTouch: true, isMobile: true });

    for (const locale of ['es', 'en'] as const) {
        test(`pasos con espacio para leer y enlace de 44 px (${locale})`, async ({ page, context, baseURL }) => {
            if (!baseURL) throw new Error('El fixture necesita baseURL');
            await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL }]);
            await page.goto('/inicio');
            const guide = page.locator('section[aria-labelledby="first-run-title"]');
            await expect(guide).toBeVisible();
            await page.evaluate(() => document.fonts.ready);
            const routes = ['/watchlist?anadir=1', '/research', '/alerts'];
            const steps = guide.locator('ol > li');
            await expect(steps).toHaveCount(routes.length);
            for (const [index, href] of routes.entries()) {
                const step = steps.nth(index);
                const detail = step.locator('div > p').first();
                const link = step.getByRole('link');
                await expect(link).toHaveAttribute('href', href);
                const [card, text, tap] = await Promise.all([step.boundingBox(), detail.boundingBox(), link.boundingBox()]);
                if (!card || !text || !tap) throw new Error('Paso o enlace no visible');
                expect(text.width / card.width).toBeGreaterThan(0.7);
                expect(tap.x).toBeGreaterThanOrEqual(card.x);
                expect(tap.x + tap.width).toBeLessThanOrEqual(card.x + card.width);
                expect(Math.min(tap.width, tap.height)).toBeGreaterThanOrEqual(44);
                await link.focus();
                await expect(link).toBeFocused();
            }
            if (locale === 'es') {
                // A escritorio no se apila la tarjeta: texto y CTA comparten fila.
                await page.setViewportSize({ width: 1280, height: 800 });
                const step = steps.first();
                const detail = await step.locator('div > p').first().boundingBox();
                const tap = await step.getByRole('link').boundingBox();
                if (!detail || !tap) throw new Error('Paso de escritorio no visible');
                expect(tap.x).toBeGreaterThan(detail.x + detail.width);
                expect(Math.abs(tap.y - detail.y)).toBeLessThan(2);
            }
        });
    }
});
