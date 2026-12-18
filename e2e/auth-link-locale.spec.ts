import { expect, test } from '@playwright/test';

test.describe('Navegación dentro del acceso y alta en inglés', () => {
    test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');
    test.use({ locale: 'es-ES', javaScriptEnabled: false, viewport: { width: 390, height: 830 } });

    test('Sign in → alta → Sign in sin cookie ni cambio de idioma', async ({ page, context }) => {
        await page.goto('/sign-in?lang=en&next=%2Fportfolio%3Ftab%3Dpositions', { waitUntil: 'domcontentloaded' });
        await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
        const signup = page.getByRole('link', { name: /^(Create account|Request access)$/ });
        const signupHref = await signup.getAttribute('href');
        expect(new URL(signupHref ?? '', page.url()).searchParams.get('lang')).toBe('en');
        await signup.click();
        expect(new URL(page.url()).searchParams.get('next')).toBe('/portfolio?tab=positions');
        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
        await expect(page.getByRole('heading', { name: /Create your account|Request access to GerarAI/i })).toBeVisible();
        await page.getByRole('link', { name: 'Sign in', exact: true }).last().click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
        await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
        expect((await context.cookies()).find((cookie) => cookie.name === 'gerarai_locale')).toBeUndefined();
    });

    for (const [label, pathname] of [['Terms of use', '/terminos'], ['Privacy policy', '/privacidad']]) {
        test(`${label} desde el alta conserva EN al abrir otra pestaña`, async ({ page, context }) => {
            await page.goto('/sign-up?lang=en', { waitUntil: 'domcontentloaded' });
            const link = page.getByRole('link', { name: label, exact: true }).last();
            await expect(link).toHaveAttribute('target', '_blank');
            await expect(link).toHaveAttribute('href', `${pathname}?lang=en`);
            const [popup] = await Promise.all([page.waitForEvent('popup'), link.click()]);
            await expect(popup).toHaveURL(new RegExp(`${pathname}\\?lang=en$`));
            await expect(popup.locator('html')).toHaveAttribute('lang', 'en');
            expect((await context.cookies()).find((cookie) => cookie.name === 'gerarai_locale')).toBeUndefined();
        });
    }

    test('ES explícito prevalece sobre la cookie EN en el pie, alta y vuelta', async ({ page, context, baseURL }) => {
        if (!baseURL) throw new Error('Falta la URL del frontend E2E');
        await context.addCookies([{ name: 'gerarai_locale', value: 'en', url: baseURL }]);
        await page.goto('/sign-in?lang=es');
        await expect(page.locator('html')).toHaveAttribute('lang', 'es');
        const terms = page.locator('nav a[href^="/terminos"]');
        await expect(terms).toHaveAttribute('href', '/terminos?lang=es');
        await terms.click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'es');
        await page.goto('/sign-in?lang=es');
        const signup = page.getByRole('link', { name: /^(Crear cuenta|Pedir acceso)$/ });
        await expect(signup).toHaveAttribute('href', '/sign-up?lang=es');
        await signup.click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'es');
        for (const path of ['/terminos', '/privacidad']) {
            await expect(page.locator(`a[href^="${path}"]`).last()).toHaveAttribute('href', `${path}?lang=es`);
        }
        const signIn = page.getByRole('link', { name: 'Iniciar sesión', exact: true }).last();
        await expect(signIn).toHaveAttribute('href', '/sign-in?lang=es');
        await signIn.click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'es');
        expect((await context.cookies()).find((cookie) => cookie.name === 'gerarai_locale')?.value).toBe('en');
    });

    test('el pie legal de Sign in conserva EN y las rutas ES siguen limpias', async ({ page }) => {
        await page.goto('/sign-in?lang=en');
        for (const [label, pathname] of [['Privacy', '/privacidad'], ['Terms of use', '/terminos'], ['Methodology', '/metodologia']]) {
            await expect(page.getByRole('link', { name: label, exact: true })).toHaveAttribute('href', `${pathname}?lang=en`);
        }
        await page.goto('/sign-in');
        await expect(page.locator('html')).toHaveAttribute('lang', 'es');
        await expect(page.getByRole('link', { name: 'Privacidad', exact: true })).toHaveAttribute('href', '/privacidad');
    });
});
