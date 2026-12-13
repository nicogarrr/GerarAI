import { expect, test } from '@playwright/test';
import { waitForHydration } from './fixtures/wait-for-hydration';

test.use({ hasTouch: true, isMobile: true });
test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI required');

test('Alertas: acción principal a la vista y accesos secundarios con teclado y tacto', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 812 });
    await page.goto('/alerts');
    await waitForHydration(page);

    const main = page.getByRole('main');
    const trigger = main.getByRole('button', { name: /^(Más acciones|More actions)$/i });
    const create = main.getByRole('button', { name: /^(Nueva alerta|New alert)$/i });
    const actions = page.getByRole('dialog', { name: /^(Más acciones|More actions)$/i });
    const destinations = ['/settings/conexiones', '/calendar/resultados', '/help#recorrido-alertas'];
    for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 812 });
        await expect(trigger).toBeVisible();
        const title = await main.getByRole('heading', { level: 1 }).boundingBox();
        const button = await create.boundingBox();
        expect(button!.height).toBeGreaterThanOrEqual(44);
        expect(button!.y - title!.y).toBeLessThan(110);
        await trigger.press('Enter');
        await expect(actions).toBeVisible();
        // El diálogo de enlaces recibe el foco inicial; Tab entra en la lista.
        const links = actions.getByRole('link');
        await expect(links).toHaveCount(destinations.length);
        for (const [index, href] of destinations.entries()) {
            await page.keyboard.press('Tab');
            const link = links.nth(index);
            await expect(link).toBeFocused();
            await expect(link).toHaveAttribute('href', href);
            const box = await link.boundingBox();
            expect(box!.height).toBeGreaterThanOrEqual(44);
            expect(box!.x).toBeGreaterThanOrEqual(0);
            expect(box!.x + box!.width).toBeLessThanOrEqual(width);
        }
        await page.keyboard.press('Escape');
        await expect(trigger).toBeFocused();
        await trigger.tap();
        await expect(actions).toBeVisible();
        await main.getByRole('heading', { level: 1 }).tap();
        await expect(actions).toBeHidden();
    }
    await page.setViewportSize({ width: 1280, height: 812 });
    await expect(trigger).toBeHidden();
    for (const href of destinations) {
        await expect(main.locator(`a[href="${href}"]`).first()).toBeVisible();
    }
});
