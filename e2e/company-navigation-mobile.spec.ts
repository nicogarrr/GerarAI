import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Set E2E_UI_RUN=1 to run browser tests.');

for (const width of [320, 390]) {
  test.describe(`pestañas de ficha a ${width}px`, () => {
    test.use({ viewport: { width, height: 844 }, hasTouch: true, isMobile: true });

    test('cada etiqueta queda dentro de su enlace incluso con la barra fija', async ({ page }, testInfo) => {
      await page.goto('/research/UBER');
      const nav = page.getByTestId('company-navigation');
      const ticker = nav.getByTestId('company-navigation-ticker');
      await expect(nav.getByRole('link')).toHaveCount(3);
      await expect(ticker).toBeHidden();
      await page.evaluate(() => document.fonts.ready.then(() => undefined));

      async function expectLabelsInsideLinks() {
        const issues = await nav.evaluate((bar) => {
          const rect = bar.getBoundingClientRect();
          const issues: string[] = [];
          if (bar.scrollWidth > bar.clientWidth + 1) issues.push('scroll lateral');
          for (const link of bar.querySelectorAll('a')) {
            const hitbox = link.getBoundingClientRect();
            if (hitbox.width < 44 || hitbox.height < 48) issues.push(`objetivo pequeño: ${link.textContent}`);
            if (hitbox.left < rect.left - 1 || hitbox.right > rect.right + 1) issues.push(`fuera de la barra: ${link.textContent}`);
            const walker = document.createTreeWalker(link, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
              const text = walker.currentNode;
              if (!text.textContent?.trim() || text.parentElement?.closest('.sr-only')) continue;
              const range = document.createRange();
              range.selectNodeContents(text);
              for (const line of range.getClientRects()) {
                if (line.left < hitbox.left - 1 || line.right > hitbox.right + 1 || line.top < hitbox.top - 1 || line.bottom > hitbox.bottom + 1) {
                  issues.push(`etiqueta fuera del objetivo: ${text.textContent}`);
                }
              }
            }
          }
          return issues;
        });
        expect(issues).toEqual([]);
      }

      await expectLabelsInsideLinks();
      await nav.evaluate((bar) => window.scrollBy(0, bar.getBoundingClientRect().top + 160));
      await expect(ticker).toBeVisible();
      await expectLabelsInsideLinks();
      await page.screenshot({ path: testInfo.outputPath('ficha-tabs-fijas.png') });

      const valuation = nav.getByRole('link', { name: 'Valoración y finanzas' });
      await valuation.tap();
      await expect(page).toHaveURL(/view=valoracion/);
      await expect(valuation).toHaveAttribute('aria-current', 'page');
    });
  });
}
