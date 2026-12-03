import { expect, test } from "@playwright/test";

const runUiE2E = process.env.E2E_UI_RUN === "1";
// Skip before the page fixture launches: the API-only job has no browser.
test.skip(!runUiE2E, "Set E2E_UI_RUN=1 to run browser tests.");

// Tarjetas de mercado del Inicio a 375px: «24.689,01 ptos.» (Nasdaq) medía
// ~138px en una caja útil de ~136px y se elidía («24.689,01 pto…», medido en
// prod el 3 dic 2026). El valor baja a text-sm en <sm; truncate queda de
// guarda. Con truncate, scrollWidth > clientWidth significa ellipsis visible.
test.use({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true });

test("las tarjetas de mercado no eliden el valor a 375px", async ({ page }) => {
  await page.goto("/inicio");
  const region = page.getByRole("region", { name: /mercado/i });
  await expect(region).toBeVisible();
  const values = region.locator("li p.font-mono.text-base");
  const count = await values.count();
  expect(count, "sin tarjetas de mercado en Inicio").toBeGreaterThan(0);
  for (let i = 0; i < count; i++) {
    const m = await values.nth(i).evaluate((el) => ({
      client: el.clientWidth,
      scroll: el.scrollWidth,
      text: (el.textContent ?? "").trim(),
    }));
    expect(
      m.scroll,
      `valor elidido a 375px: "${m.text}" (${m.scroll}>${m.client})`,
    ).toBeLessThanOrEqual(m.client + 1);
  }
});
