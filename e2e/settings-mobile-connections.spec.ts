import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación local de prueba.');
test.use({ hasTouch: true, isMobile: true });

for (const width of [320, 390]) {
  for (const locale of ['es', 'en']) {
    test(`Conexiones a ${width}px (${locale}): de Alertas a Telegram sin perder el contexto`, async ({ page, context, baseURL }) => {
      const es = locale === 'es';
      await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
      await page.setViewportSize({ width, height: width === 320 ? 568 : 844 });
      await page.route('**/api/settings/telegram', route => {
        if (route.request().method() !== 'GET') return route.abort();
        return route.fulfill({ json: { data: { status: { configured: false, bot_username: null }, subscriptions: [] } } });
      });

      // Destino del enlace de Alertas. Antes perdía el fragmento y dejaba Telegram a >1.000 px.
      await page.goto('/settings#telegram');
      await expect(page).toHaveURL(/\/settings\/conexiones#telegram$/, { timeout: 30_000 });
      const main = page.getByRole('main');
      const nav = main.getByRole('navigation', { name: es ? 'Conexiones' : 'Connections' });
      const target = async (id: string) => {
        const panel = main.locator('#' + id);
        await expect(panel).toBeFocused();
        await expect(nav.locator('a[aria-current="location"]')).toHaveAttribute('href', '#' + id);
        const heading = panel.getByRole('heading', { level: 2 }).first();
        await expect(heading).toBeInViewport({ ratio: 1 });
        const bar = (await nav.boundingBox())!;
        expect((await heading.boundingBox())!.y).toBeGreaterThanOrEqual(bar.y + bar.height);
      };
      await target('telegram');
      await expect(main.getByText(es ? /El canal de Telegram no está activo/ : /Telegram isn't active/)).toBeVisible();

      const links = nav.getByRole('link');
      await expect(links).toHaveCount(3);
      for (const link of await links.all()) {
        await expect(link).toBeInViewport({ ratio: 1 });
        expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);

      await nav.getByRole('link', { name: es ? 'Fuentes' : 'Sources' }).tap();
      await target('fuentes');
      await nav.getByRole('link', { name: 'IBKR' }).press('Enter');
      await target('ibkr');
      await nav.getByRole('link', { name: 'Telegram' }).tap();
      await target('telegram');
    });
  }
}
