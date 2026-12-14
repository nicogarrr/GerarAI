import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Requiere la aplicación local de prueba.');
test.use({ hasTouch: true, isMobile: true });

for (const width of [320, 390]) {
  for (const locale of ['es', 'en']) {
    test(`Impuestos a ${width}px (${locale}): salto al ejercicio y pestaña activa completa`, async ({ page, context, baseURL }) => {
      const es = locale === 'es';
      await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
      await page.setViewportSize({ width, height: width === 320 ? 568 : 844 });
      await page.goto('/taxes?year=2025&tab=modelo720', { waitUntil: 'domcontentloaded' });

      const main = page.getByRole('main');
      const list = main.getByRole('tablist', { name: es ? 'Secciones de impuestos' : 'Tax sections' });
      await expect(list).toHaveAttribute('tabindex', '0');
      const year = main.getByRole('combobox', { name: es ? 'Ejercicio' : 'Tax year', exact: true });
      const link = main.getByRole('link', { name: es ? 'Ejercicio 2025' : 'Tax year 2025', exact: true });
      await expect(link).toBeInViewport({ ratio: 1 });
      expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      if (width === 320) await link.tap();
      else await link.press('Enter');
      await expect(year).toBeFocused();
      await expect(year).toBeInViewport({ ratio: 1 });
      await expect(year).toHaveValue('2025');

      const model = list.getByRole('tab', { name: 'Modelo 720', exact: true });
      await expect(model).toHaveAttribute('aria-selected', 'true');
      await expect(model).toBeInViewport({ ratio: 0.99 });
      // El ajuste por proximidad dejaba 60 px de «Modelo 720» fuera al abrir a 390 px.
      await model.press('ArrowLeft');
      await expect(page).toHaveURL(/[?&]tab=irpf(&|#|$)/);
      await expect(list.getByRole('tab', { selected: true })).toBeFocused();
      await page.keyboard.press('ArrowRight');
      await expect(model).toBeFocused();
      await expect(model).toHaveAttribute('aria-selected', 'true');
      await expect(model).toBeInViewport({ ratio: 0.99 });
      await expect(page).toHaveURL(/[?&]tab=modelo720(&|#|$)/);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    });
  }
}
