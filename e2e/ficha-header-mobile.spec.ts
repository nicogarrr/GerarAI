import { expect, test } from "@playwright/test";

const runUiE2E = process.env.E2E_UI_RUN === "1";
// Skip before the page fixture launches: the API-only job has no browser.
test.skip(!runUiE2E, "Set E2E_UI_RUN=1 to run browser tests.");

// Cabecera de la ficha en móvil: a 375px el ticker llegó a elidirse hasta en
// fichas de 4 letras («UB…» en UBER, medido en prod el 2 dic 2026; ASTS y
// BFIT.AS igual o peor) porque los 3 botones de acción (shrink-0, ~200px)
// estrujaban la columna del h1 a ~66px. La fila ahora envuelve y las acciones
// bajan a una fila propia en <sm. Aquí se mide la geometría real: el h1 no
// puede quedar elidido (scrollWidth > clientWidth con `truncate` = ellipsis
// visible) y cada acción debe quedar dentro del viewport y ser tocable.
for (const width of [320, 375, 390]) {
  test.describe(`cabecera ficha ${width}px`, () => {
    test.use({ viewport: { width, height: 844 }, hasTouch: true, isMobile: true });

    test(`el ticker no se elide y las acciones son tocables a ${width}px`, async ({ page }) => {
      await page.goto("/research/UBER");
      const h1 = page.getByRole("heading", { level: 1 }).first();
      await expect(h1).toBeVisible();

      const h1Metrics = await h1.evaluate((el) => ({
        client: el.clientWidth,
        scroll: el.scrollWidth,
        text: el.textContent ?? "",
      }));
      expect(
        h1Metrics.scroll,
        `ticker "${h1Metrics.text}" elidido a ${width}px (${h1Metrics.scroll}>${h1Metrics.client})`,
      ).toBeLessThanOrEqual(h1Metrics.client + 1);

      // Sin scroll horizontal de página: la cabecera nunca empuja el layout.
      const noPageOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1,
      );
      expect(noPageOverflow, `scroll horizontal de página a ${width}px`).toBe(true);

      // Seguir / Alerta / menú: dentro del viewport y alcanzables al toque
      // (el centro del botón responde al propio botón o a un hijo suyo).
      const actions = [
        page.getByRole("button", { name: /seguir|siguiendo|disponible/i }).first(),
        page.getByRole("button", { name: /alerta/i }).first(),
        page.getByRole("button", { name: /opciones|acciones|menú/i }).first(),
      ];
      for (const action of actions) {
        await expect(action).toBeVisible();
        const box = await action.boundingBox();
        expect(box, "acción sin caja visible").not.toBeNull();
        expect(box!.x).toBeGreaterThanOrEqual(-1);
        expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
        const hit = await action.evaluate((el) => {
          const b = el.getBoundingClientRect();
          const target = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
          return target === el || el.contains(target);
        });
        expect(hit, "acción tapada por otro elemento").toBe(true);
      }
    });
  });
}
