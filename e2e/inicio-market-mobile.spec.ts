import { expect, test } from "@playwright/test";

const runUiE2E = process.env.E2E_UI_RUN === "1";
// Skip before the page fixture launches: the API-only job has no browser.
test.skip(!runUiE2E, "Set E2E_UI_RUN=1 to run browser tests.");

// Tarjetas de mercado del Inicio a 375px: «24.689,01 ptos.» (Nasdaq) medía
// ~138px en una caja útil de ~136px y se elidía («24.689,01 pto…», medido en
// prod el 3 dic 2026). El valor baja a text-sm en <sm; truncate queda de
// guarda. Con truncate, scrollWidth > clientWidth significa ellipsis visible.
test.use({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true });

async function expectNoElidedValue(
  page: import("@playwright/test").Page,
  path: string,
  regionName: RegExp,
) {
  await page.goto(path);
  const region = page.getByRole("region", { name: regionName });
  await expect(region).toBeVisible();
  const values = region.locator("li p.font-mono.text-base");
  const count = await values.count();
  expect(count, `sin tarjetas de mercado en ${path}`).toBeGreaterThan(0);
  for (let i = 0; i < count; i++) {
    const m = await values.nth(i).evaluate((el) => ({
      client: el.clientWidth,
      scroll: el.scrollWidth,
      text: (el.textContent ?? "").trim(),
    }));
    expect(
      m.scroll,
      `${path}: valor elidido a 375px: "${m.text}" (${m.scroll}>${m.client})`,
    ).toBeLessThanOrEqual(m.client + 1);
  }
}

test("las tarjetas de mercado no eliden el valor a 375px en Inicio", async ({ page }) => {
  await expectNoElidedValue(page, "/inicio", /^mercado$/i);
});

// La misma tarjeta en /discover va dentro de una surface-card con p-5: la caja
// útil baja a ~115px y aquí ni a 14px cabía la Nasdaq (121px, medido en prod).
test("las tarjetas de mercado no eliden el valor a 375px en Descubrir", async ({ page }) => {
  await expectNoElidedValue(page, "/discover", /hoy en el mercado/i);
});
