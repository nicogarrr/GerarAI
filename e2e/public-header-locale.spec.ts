import { expect, test } from '@playwright/test';

test.describe('La cabecera pública conserva el idioma activo', () => {
    test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');
    test.use({ locale: 'es-ES', javaScriptEnabled: false });

    for (const width of [320, 1366]) {
        test(`/en → Sign in sin cambiar la preferencia (${width}px)`, async ({ page, context }) => {
            await page.setViewportSize({ width, height: 800 });
            await page.goto('/en');
            await expect(page.locator('html')).toHaveAttribute('lang', 'en');
            expect((await context.cookies()).find((cookie) => cookie.name === 'gerarai_locale')).toBeUndefined();
            const signIn = page.locator('header.public-header').getByRole('link', { name: 'Sign in' });
            await expect(signIn).toHaveAttribute('href', '/sign-in?lang=en');
            await signIn.click();
            await expect(page).toHaveURL(/\/sign-in\?lang=en$/);
            await expect(page.locator('html')).toHaveAttribute('lang', 'en');
            await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
            expect((await context.cookies()).find((cookie) => cookie.name === 'gerarai_locale')).toBeUndefined();
        });
    }

    test('los destinos del encabezado EN no dependen de la cookie y ES explícito prevalece', async ({ page, context }) => {
        await page.setViewportSize({ width: 1366, height: 800 });
        await page.goto('/en');
        const header = page.locator('header.public-header');
        await expect(header.getByRole('link', { name: /GerarAI/i })).toHaveAttribute('href', '/?lang=en');
        for (const [label, href] of [['Pricing', '/precios'], ['Methodology', '/metodologia'], ['Community', '/comunidad-de-tesis'], ['Help', '/help']]) {
            await expect(header.getByRole('link', { name: label, exact: true })).toHaveAttribute('href', `${href}?lang=en`);
        }
        const signup = header.getByRole('link', { name: 'Create account' });
        if (await signup.count()) await expect(signup).toHaveAttribute('href', '/sign-up?lang=en');
        await context.addCookies([{ name: 'gerarai_locale', value: 'en', url: page.url() }]);
        await page.goto('/help?lang=es');
        await expect(header.getByRole('link', { name: 'Iniciar sesión' })).toHaveAttribute('href', '/sign-in?lang=es');
        await header.getByRole('link', { name: 'Iniciar sesión' }).click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'es');
        expect((await context.cookies()).find((cookie) => cookie.name === 'gerarai_locale')?.value).toBe('en');
    });

    test('los enlaces de la demo inglesa llevan a destinos en EN', async ({ page }) => {
        await page.goto('/demo?lang=en');
        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
        const content = page.getByRole('main');
        await expect(content.getByRole('link', { name: /^(Create my account|Request access)$/ })).toHaveAttribute('href', '/sign-up?lang=en');
        await expect(content.getByRole('link', { name: 'Full example page (shares, sources, DCF inputs)' })).toHaveAttribute('href', '/ejemplo?lang=en');
        await expect(content.getByRole('link', { name: 'Methodology', exact: true })).toHaveAttribute('href', '/metodologia?lang=en');
    });

    test('el CTA de alta de /en sobrescribe la preferencia ES solo en la navegación', async ({ page, context }) => {
        await page.goto('/en');
        await context.addCookies([{ name: 'gerarai_locale', value: 'es', url: page.url() }]);
        const signup = page.getByRole('link', { name: 'Request free beta access' });
        await expect(signup).toHaveAttribute('href', '/sign-up?lang=en');
        await signup.click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
        expect((await context.cookies()).find((cookie) => cookie.name === 'gerarai_locale')?.value).toBe('es');
    });
});

test.describe('Alta en el menú móvil en inglés', () => {
    test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');
    test.use({ locale: 'es-ES', viewport: { width: 320, height: 800 } });

    test('cuando el alta está abierta, el menú lleva al mismo destino EN que el escritorio', async ({ page }) => {
        await page.goto('/en');
        test.skip(await page.locator('header.public-header').getByRole('link', { name: 'Create account', includeHidden: true }).count() === 0, 'Necesita alta pública abierta');
        await page.locator('header.public-header button[aria-controls="public-mobile-nav-drawer"]').click();
        const signup = page.getByRole('dialog').getByRole('link', { name: 'Create account' });
        await expect(signup).toHaveAttribute('href', '/sign-up?lang=en');
        await signup.click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    });
});
