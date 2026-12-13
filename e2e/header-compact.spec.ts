import { expect, test } from '@playwright/test';
import { waitForHydration } from './fixtures/wait-for-hydration';

test.use({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true });
test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI required');

test('la cabecera móvil mantiene los seis accesos táctiles dentro de la pantalla', async ({ page }) => {
    await page.goto('/alerts');
    await waitForHydration(page);
    const header = page.locator('header.header');
    await expect(header).toBeVisible();
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    for (const width of [375, 320, 360, 390, 414, 430, 448, 600]) {
        await page.setViewportSize({ width, height: 812 });
        const controls = await header.locator('a:visible, button:visible').evaluateAll(nodes =>
            nodes.map(node => {
                const { left, right, top, width, height } = node.getBoundingClientRect();
                return { left, right, top, width, height };
            }));
        expect(controls, 'menú, inicio, Cerebro, búsqueda, alertas y cuenta').toHaveLength(6);
        for (const control of controls) {
            expect(control.left).toBeGreaterThanOrEqual(0);
            expect(control.right, 'ancho ' + width).toBeLessThanOrEqual(width);
            expect(control.width).toBeGreaterThanOrEqual(44);
            expect(control.height).toBeGreaterThanOrEqual(44);
            expect(Math.abs(control.top - controls[0].top)).toBeLessThanOrEqual(1);
        }
    }
    await page.setViewportSize({ width: 320, height: 812 });
    await header.locator('button[aria-haspopup=menu]').tap();
    await expect(page.getByRole('menu')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(header.locator('button[aria-haspopup=menu]')).toBeInViewport({ ratio: 1 });
});
