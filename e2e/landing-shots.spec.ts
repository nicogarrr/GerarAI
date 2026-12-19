import { expect, test } from "@playwright/test";

// Capturas REALES de la app para los mockups de la landing (hero multi-dispositivo),
// y verificacion visual de la propia landing. Se apoya en el fixture E2E determinista
// (misma semilla que company-header-quote): la cabecera de la ficha SIEMPRE llega a
// 336,56 US$; esperar un timeout fijo capturaba estados a medio cargar (N/D), asi que
// cada captura espera el dato, no el reloj.
test.skip(!process.env.E2E_UI_RUN, "Set E2E_UI_RUN=1 to run browser tests.");

const header = (page: import("@playwright/test").Page) => page.getByTestId("company-header-quote");

async function fichaLista(page: import("@playwright/test").Page, width: number, height: number) {
  await page.setViewportSize({ width, height });
  await page.goto("/research/MSFT");
  await expect(page.getByRole("heading", { name: "MSFT", level: 1 })).toBeVisible();
  // Dato determinista del fixture: si no llega, la captura no es valida.
  await expect(header(page).getByText(/^336,56\sUS\$$/)).toBeVisible();
  await expect(page.getByTestId("company-technical-chart").getByRole("figure", { name: /Evolución del precio/ })).toBeVisible();
  // Sin desbordamiento horizontal: el layout debe caber en su viewport.
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

test("landing shots: ficha MSFT desktop", async ({ page }) => {
  await fichaLista(page, 1440, 900);
  await page.goto("/research/MSFT?view=thesis");
  await expect(header(page).getByText(/^336,56\sUS\$$/)).toBeVisible();
  await arribaYAsentada(page);
  await page.screenshot({ path: "test-results/landing-desktop.png" });
});

test("landing shots: ficha MSFT tablet", async ({ page }) => {
  await fichaLista(page, 834, 1112);
  await arribaYAsentada(page);
  await page.screenshot({ path: "test-results/landing-tablet.png" });
});

test("landing shots: ficha MSFT movil", async ({ page }) => {
  await fichaLista(page, 390, 844);
  await arribaYAsentada(page);
  await page.screenshot({ path: "test-results/landing-mobile.png" });
});

// Las capturas fullPage salen desde arriba: tras recorrer el selector de
// dispositivo el scroll queda a media pagina y en la captura el header fijo
// se pinta sobre el titular/subtitulo. Volver a (0,0) y esperar a que scroll
// y layout asienten (dos frames: uno aplica el scroll, otro re-posiciona el
// header fijo) antes de capturar.
async function arribaYAsentada(page: import("@playwright/test").Page) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForFunction(() => window.scrollY === 0 && window.scrollX === 0);
  await page.evaluate(
    () => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))),
  );
}

for (const [kind, width, height] of [['desktop', 1440, 900], ['mobile', 390, 844]] as const) {
  test(`landing shots: portada ${kind}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto('/?lang=es');
    const image = page.locator('[data-landing-product-preview] img');
    await expect(image).toBeInViewport({ ratio: 0.2 });
    await expect.poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(kind === 'mobile' ? 390 : 1120);
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    await arribaYAsentada(page);
    await page.screenshot({ path: `test-results/landing-page-${kind}.png`, fullPage: true });
  });
}
