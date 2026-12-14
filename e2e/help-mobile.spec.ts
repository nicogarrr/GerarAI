import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación local de prueba.');
test.use({ hasTouch: true, isMobile: true });

for (const width of [320, 390]) {
  for (const locale of ['es', 'en']) {
    test(`Ayuda móvil a ${width}px (${locale}): primer vistazo, búsqueda y foco`, async ({ page, context, baseURL }) => {
      const es = locale === 'es';
      await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
      await page.setViewportSize({ width, height: width === 320 ? 568 : 844 });
      await page.goto('/help');
      const main = page.getByRole('main');
      const list = main.getByRole('tablist', { name: es ? 'Secciones de la ayuda' : 'Help sections' });
      await expect(list).toHaveAttribute('tabindex', '0', { timeout: 30_000 });
      const tabs = list.getByRole('tab');
      const search = main.getByRole('searchbox');
      await expect(tabs).toHaveCount(3);
      // Antes de la primera interacción la barra estaba a más de 3.200 px.
      for (const control of [search, ...await tabs.all()]) {
        await expect(control).toBeInViewport({ ratio: 1 });
        expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);

      await tabs.nth(1).tap();
      await expect(tabs.nth(1)).toHaveAttribute('aria-selected', 'true');
      await tabs.nth(1).press('End');
      await expect(tabs.last()).toBeFocused();
      await expect(main.locator('#contacto')).toBeVisible();
      await tabs.last().press('Home');
      await expect(tabs.first()).toBeFocused();

      const question = es ? '¿Cómo importo mi cartera?' : 'How do I import my portfolio?';
      const faq = main.locator('details').filter({ has: page.getByRole('heading', { name: question }) });
      const summary = faq.locator('summary');
      await summary.tap();
      await expect(faq.locator('p')).toBeVisible();
      await summary.press('Enter');
      await expect(faq.locator('p')).toBeHidden();
      await search.tap();
      await search.fill(question);
      await expect(main.getByRole('heading', { name: question })).toHaveCount(1);
      await expect(faq.locator('p')).toBeVisible();
      const clear = main.getByRole('button', { name: es ? 'Limpiar búsqueda' : 'Clear search' });
      expect((await clear.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await clear.tap();
      await expect(search).toBeFocused();
      await expect(search).toHaveValue('');

      const contact = es ? 'Contacto' : 'Contact';
      await search.fill(contact);
      await main.getByRole('link', { name: contact, exact: true }).tap();
      await expect(main.locator('#contacto')).toBeFocused();
      await tabs.first().tap();
      const docs = es ? 'Documentación' : 'Documentation';
      await search.fill(docs);
      await main.getByRole('link', { name: docs, exact: true }).press('Enter');
      await expect(main.locator('#docs-inicio')).toBeFocused();
    });
  }
}
