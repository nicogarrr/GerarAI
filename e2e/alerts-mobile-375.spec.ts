import { expect, test } from "@playwright/test";

const runUiE2E = process.env.E2E_UI_RUN === "1";

// Revisión 375px de /alerts (iPhone SE/mini): sin desbordamiento horizontal y
// el flujo principal (crear alerta) usable a ese ancho. Gated como el resto
// de e2e UI (E2E_UI_RUN=1). Aviso: la CI de GitHub/Vercel está bloqueada a
// nivel de cuenta (dic-2026), así que este spec no corre en CI hasta que se
// desbloquee; está verificado solo de forma estática.
test.use({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true });
test.skip(!runUiE2E, "Set E2E_UI_RUN=1 to run browser tests.");

test("/alerts a 375px: sin scroll horizontal y sin elementos salidos del viewport", async ({ page }) => {
  await page.goto("/alerts");
  await expect(page.getByRole("heading", { name: "Alertas", level: 1 })).toBeVisible();
  // El manager es cliente: espera a que termine de cargar antes de medir.
  await expect(page.getByText("Cargando alertas...", { exact: true }).filter({ visible: true })).toHaveCount(0, { timeout: 30000 });

  const doc = await page.evaluate(() => ({
    anchoDocumento: document.documentElement.scrollWidth,
    anchoCuerpo: document.body.scrollWidth,
    // En móvil, innerWidth puede crecer con el contenido que desborda.
    viewport: document.documentElement.clientWidth,
  }));
  expect(doc.anchoDocumento).toBeLessThanOrEqual(doc.viewport);
  expect(doc.anchoCuerpo).toBeLessThanOrEqual(doc.viewport);

  // Ningún elemento visible se sale por la derecha ni por la izquierda (1px de
  // tolerancia por redondeo de subpíxeles).
  const salidos = await page.evaluate(() => {
    const mal: string[] = [];
    for (const el of Array.from(document.querySelectorAll("body *"))) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right > document.documentElement.clientWidth + 1 || r.left < -1) {
        const tag = el.tagName.toLowerCase();
        const cls = (el.getAttribute("class") ?? "").slice(0, 60);
        mal.push(`${tag}.${cls} [${Math.round(r.left)}, ${Math.round(r.right)}]`);
      }
    }
    return mal.slice(0, 10);
  });
  expect(salidos).toEqual([]);
});

test("/alerts en inglés: se pueden leer y elegir ambos cruces sin ensanchar la pantalla", async ({ page, baseURL }) => {
  await page.context().addCookies([{ name: "gerarai_locale", value: "en", url: baseURL! }]);
  await page.goto("/alerts");
  const direction = page.locator("#compound-cross-direction");
  await expect(direction).toContainText("Bullish:");
  const checkFit = async () => {
    const sizes = await direction.evaluate((node) => {
      const label = node.querySelector('[data-slot="select-value"]')!;
      return {
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        clipped: label.scrollHeight > label.clientHeight + 1 || label.scrollWidth > label.clientWidth + 1,
      };
    });
    expect(sizes.overflow).toBeLessThanOrEqual(1);
    expect(sizes.clipped).toBe(false);
  };
  await checkFit();
  await direction.tap();
  const bearish = page.getByRole("option", { name: /Bearish:/ });
  await expect(bearish).toBeInViewport({ ratio: 0.99 });
  await bearish.tap();
  await expect(direction).toContainText("Bearish:");
  await checkFit();
});

test("/alerts a 375px: crear alerta abre un diálogo que cabe en el viewport", async ({ page }) => {
  await page.goto("/alerts");
  await expect(page.getByText("Cargando alertas...", { exact: true }).filter({ visible: true })).toHaveCount(0, { timeout: 30000 });

  const trigger = page.getByRole("button", { name: "Nueva alerta" });
  await expect(trigger).toBeVisible();
  await trigger.tap();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  const caja = await dialog.boundingBox();
  expect(caja).not.toBeNull();
  expect(caja!.x).toBeGreaterThanOrEqual(0);
  expect(caja!.x + caja!.width).toBeLessThanOrEqual(375);
  // El formulario es usable: el campo de símbolo está a la vista sin scroll horizontal.
  await expect(dialog.getByLabel(/Símbolo|Ticker/i).first()).toBeVisible();
});
