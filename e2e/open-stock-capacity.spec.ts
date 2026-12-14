import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación local con datos de prueba.');

for (const [width, locale] of [[320, 'es'], [390, 'en'], [1373, 'es']] as const) {
    const mobile = width !== 1373;
    const es = locale === 'es';
    test.describe(`Capacidad de listas a ${width}px, ${locale}`, () => {
        test.use({ viewport: { width, height: mobile ? 844 : 665 }, isMobile: mobile, hasTouch: mobile });

        test('revisa el exceso antes de guardar y conserva el borrador', async ({ context, page, baseURL }) => {
            await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
            await page.goto('/paper-trading');
            const nav = page.getByRole('navigation', { name: es ? 'Acciones abiertas' : 'Open stocks' });
            const add = nav.getByRole('button', { name: es ? 'Nueva lista' : 'New list' });
            const name = nav.getByRole('textbox', { name: es ? 'Nombre de la lista' : 'List name' });
            const input = nav.getByRole('textbox', { name: es ? 'Símbolos separados por comas' : 'Symbols separated by commas' });
            const create = nav.getByRole('button', { name: es ? 'Crear lista' : 'Create list' });
            const list = nav.getByRole('button', { name: /^Dividendos/ });
            const symbols = Array.from({ length: 50 }, (_, i) => 'SYM' + i);
            const over = [...symbols, 'NVDA'].join(', ');

            await expect(add).toBeVisible({ timeout: 30_000 });
            await add.click();
            await name.fill('Dividendos');
            await input.fill(over);
            await expect(input).toHaveAccessibleDescription(es ? /51 de 50 símbolos/ : /51 of 50 unique symbols/);
            await expect(create).toBeDisabled();
            await expect(nav.getByText('51/50', { exact: true })).toBeVisible();
            await expect(nav.getByText(es ? /La lista admite/ : /A list can have/)).toBeVisible();
            expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
            await input.press('Enter');
            await expect(list).toHaveCount(0);
            await input.press('Escape');
            await add.click();
            await expect(name).toHaveValue('Dividendos');
            await expect(input).toHaveValue(over);

            await input.fill([...symbols, ' sym0 '].join(','));
            await expect(create).toBeEnabled();
            await expect(nav.getByText('50/50', { exact: true })).toBeVisible();
            await input.press('Enter');
            await expect(list).toHaveAttribute('aria-expanded', 'true');
            const group = nav.getByRole('group', { name: 'Dividendos' });
            await expect(group.getByRole('link')).toHaveCount(50);
            await expect(group.getByRole('link', { name: 'SYM0', exact: true })).toHaveCount(1);
            await expect(group.getByRole('link', { name: 'SYM49', exact: true })).toHaveCount(1);
            await expect(group.getByRole('link', { name: 'NVDA', exact: true })).toHaveCount(0);
        });
    });
}
