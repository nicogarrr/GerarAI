import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación de prueba.');
test.use({ hasTouch: true, isMobile: true });

// El documento cabía a 320 px, pero la lista con scroll oculto cortaba
// «Oportunidades DCA» y su icono se salía por el otro lado del enlace.
for (const width of [320, 390]) {
    test(`Estrategia: Plan y DCA caben enteros sin deslizar a ${width} px`, async ({ page }) => {
        await page.setViewportSize({ width, height: width === 320 ? 568 : 844 });
        await page.goto('/propicks/estrategias', { waitUntil: 'domcontentloaded' });
        const nav = page.locator('main nav').filter({ has: page.locator('a[href="/dca"]') });
        await expect(nav).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        const row = nav.getByRole('list');
        expect(await row.evaluate((list) => list.scrollWidth - list.clientWidth)).toBeLessThanOrEqual(1);
        await expect(row).not.toHaveCSS('touch-action', 'pan-x');
        for (const href of ['/plan', '/dca']) {
            const link = nav.locator(`a[href="${href}"]`);
            await expect(link).toBeInViewport({ ratio: 1 });
            await link.tap({ trial: true });
            const box = await link.evaluate((a) => {
                const rect = a.getBoundingClientRect();
                const range = document.createRange();
                range.selectNodeContents(a);
                const content = range.getBoundingClientRect();
                return { height: rect.height, clipped: Math.max(rect.left - content.left, content.right - rect.right) };
            });
            expect(box.height).toBeGreaterThanOrEqual(44);
            expect(box.clipped).toBeLessThanOrEqual(1);
        }
    });
}
