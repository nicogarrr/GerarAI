import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación local con datos de prueba.');

for (const width of [320, 390, 1373]) {
    const mobile = width !== 1373;
    test.describe(`Pestañas abiertas a ${width}px`, () => {
        test.use({ viewport: { width, height: mobile ? 844 : 665 }, isMobile: mobile, hasTouch: mobile });

        for (const locale of ['es', 'en']) {
            test(`${locale}: crear, consultar y quitar listas sin desplazar el contenido de la página`, async ({ page, context, baseURL }) => {
                const es = locale === 'es';
                await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
                await page.goto('/paper-trading');
                const nav = page.getByRole('navigation', { name: es ? 'Acciones abiertas' : 'Open stocks' });
                const add = nav.getByRole('button', { name: es ? 'Nueva lista' : 'New list' });
                const name = nav.getByRole('textbox', { name: es ? 'Nombre de la lista' : 'List name' });
                const tickers = nav.getByRole('textbox', { name: es ? 'Símbolos separados por comas' : 'Symbols separated by commas' });

                await expect(add).toBeVisible({ timeout: 30_000 });
                await page.evaluate(() => document.fonts.ready);
                const initial = await page.locator('main h1').first().boundingBox();
                await add.click();
                await expect(name).toBeFocused();
                await name.fill('Dividendos');
                await name.press('Escape');
                await expect(add).toBeFocused();
                await add.press('Enter');
                await expect(name).toHaveValue('Dividendos');
                await tickers.fill('amd, MSFT, AMD');
                await tickers.press('Enter');

                const list = nav.getByRole('button', { name: /^Dividendos/ });
                await expect(list).toBeFocused();
                await expect(list).toHaveAttribute('aria-expanded', 'true');
                const group = nav.getByRole('group', { name: 'Dividendos' });
                await expect(group.getByRole('link')).toHaveCount(2);
                await group.getByRole('button', { name: /AMD/ }).click();
                await expect(group.getByRole('link', { name: 'MSFT' })).toBeFocused();
                await page.reload();
                await expect(list).toHaveAttribute('aria-expanded', 'false');
                await list.click();
                await expect(group.getByRole('link')).toHaveCount(1);
                await expect(group.getByRole('link')).toHaveAttribute('href', '/research/MSFT');

                // Quitar el último símbolo no equivale a borrar la lista.
                await group.getByRole('button', { name: /MSFT/ }).click();
                await expect(list).toBeFocused();
                await page.reload();
                await expect(list).toHaveAttribute('aria-expanded', 'false');
                await list.click();
                await expect(group).toBeVisible();
                await expect(group.getByRole('link')).toHaveCount(0);
                await list.click();

                // El peor caso de la barra: 12 listas, sin depender de datos de una cuenta real.
                for (let i = 1; i < 12; i++) {
                    await add.click();
                    await name.fill(i === 11 ? 'MegatendenciasDePrueba'.repeat(5) : 'Lista ' + i);
                    await tickers.fill('AAPL, NVDA');
                    await tickers.press('Enter');
                    await expect(tickers).toHaveCount(0);
                }
                const last = nav.getByRole('button', { name: /^Megatendencias/ });
                await expect(last).toBeFocused();
                await last.press('Enter');
                await expect(last).toHaveAttribute('aria-expanded', 'false');
                await expect(add).toBeInViewport({ ratio: 1 });
                if (!mobile) {
                    const title = nav.getByText(es ? 'Pestañas y listas' : 'Tabs and lists', { exact: true });
                    expect(await title.evaluate(node => node.clientHeight / parseFloat(getComputedStyle(node).lineHeight))).toBeLessThanOrEqual(1);
                }
                const final = await page.locator('main h1').first().boundingBox();
                expect(final!.y - initial!.y).toBeLessThanOrEqual(20);
                const sizes = await nav.locator('button, a').evaluateAll(nodes => nodes.map(n => [n.clientWidth, n.clientHeight]));
                for (const [w, h] of sizes) {
                    expect(w).toBeGreaterThanOrEqual(44);
                    expect(h).toBeGreaterThanOrEqual(44);
                }
                expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
                await nav.getByRole('button', { name: es ? 'Eliminar la lista Dividendos' : 'Delete the Dividendos list' }).click();
                await expect(nav.getByRole('button', { name: /^Lista 1 / })).toBeFocused();
            });
        }
    });
}
