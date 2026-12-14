import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación local con datos de prueba.');

for (const width of [390, 1373]) {
    test.describe(`Cartera y cuenta demo a ${width}px`, () => {
        const mobile = width === 390;
        test.use({ viewport: { width, height: mobile ? 844 : 665 }, isMobile: mobile, hasTouch: mobile });

        for (const locale of ['es', 'en']) {
            const es = locale === 'es';
            for (const view of [
                { path: '/portfolio', label: es ? 'Secciones de la cartera' : 'Portfolio sections', tabs: 8, end: 'patrimonio' },
                { path: '/paper-trading', label: es ? 'Mi cuenta demo' : 'My demo account', tabs: 4, end: 'historial' },
            ]) {
                test(`${view.path} (${locale}): foco, recarga y desplazamiento de la lista`, async ({ page, context, baseURL }) => {
                    await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
                    await page.goto(view.path + '?via=menu');
                    const list = page.getByRole('tablist', { name: view.label });
                    await expect(list).toHaveAttribute('tabindex', '0', { timeout: 30_000 });
                    const tabs = list.getByRole('tab');
                    await expect(tabs).toHaveCount(view.tabs);
                    if (mobile && view.path === '/portfolio') {
                        // A 390 px el último icono quedaba solo en una segunda fila.
                        const actions = page.locator('main a[href="/api/portfolio/report/pdf"]').locator('..');
                        const controls = actions.locator(':scope > button, :scope > a');
                        await expect(controls).toHaveCount(4);
                        const boxes = await controls.evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().toJSON()));
                        for (const box of boxes) {
                            expect(box.y).toBeCloseTo(boxes[0].y, 0);
                            expect(box.height).toBeGreaterThanOrEqual(44);
                            expect(box.width).toBeGreaterThanOrEqual(44);
                        }
                    }
                    await tabs.first().focus();
                    await page.keyboard.press('End');
                    await expect(tabs.last()).toBeFocused();
                    await expect(tabs.last()).toHaveAttribute('aria-selected', 'true');
                    await expect(page).toHaveURL(url => url.searchParams.get('tab') === view.end && url.searchParams.get('via') === 'menu');
                    await page.reload();
                    await expect(tabs.last()).toHaveAttribute('aria-selected', 'true');
                    await expect.poll(() => tabs.last().evaluate(tab => {
                        const list = tab.closest('[role="tablist"]')!.getBoundingClientRect();
                        const box = tab.getBoundingClientRect();
                        return box.left >= list.left && box.right <= list.right;
                    })).toBe(true);
                    await tabs.last().focus();
                    await page.keyboard.press('Home');
                    await expect(tabs.first()).toBeFocused();
                    await expect(tabs.first()).toHaveAttribute('aria-selected', 'true');
                    await expect(page.getByRole('tabpanel', { name: (await tabs.first().innerText()).trim() })).toBeVisible();
                    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
                });
            }
        }
    });
}
