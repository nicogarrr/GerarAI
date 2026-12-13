import { backendCall, expect, expectHealthyPage, runUiE2E, stubWatchlistLogos, test, VIEWPORTS, visit } from "./support";
import type { Page } from "@playwright/test";

// Un ticker US, uno de Londres (cotiza en peniques, GBp) y uno de París.
const SYMBOLS = ["AAPL", "VOD.L", "MC.PA"] as const;

async function resetWatchlist() {
  const { json } = await backendCall("GET", "/api/watchlist");
  const items = Array.isArray(json) ? (json as Array<{ symbol: string }>) : [];
  for (const item of items) {
    await backendCall("DELETE", `/api/watchlist/${encodeURIComponent(item.symbol)}`);
  }
}

function rowsFor(page: Page) {
  // Tabla responsiva única (2026-11-14): las filas de membresía son <tr> en
  // TODOS los viewports (antes: <article> en móvil). Solo cuentan las que
  // llevan el botón «Quitar … de la watchlist», como siempre.
  return page
    .locator("main table tbody tr")
    .filter({ has: page.locator("button[aria-label^='Quitar '][aria-label$=' de la watchlist']") });
}

async function removeVodafone(page: Page) {
  // El menú y la confirmación son comunes a las dos anchuras.
  const row = rowsFor(page).filter({ has: page.locator("a[href='/research/VOD.L']") });
  await row.locator("summary").click();
  await row.getByRole("button", { name: "Quitar VOD.L de la watchlist" }).click();
  const confirm = page.getByRole("dialog", { name: "¿Quitar VOD.L de la watchlist?" });
  await confirm.getByRole("button", { name: "Quitar de la watchlist", exact: true }).click();
  await expect(page.getByText("VOD.L eliminado de la watchlist")).toBeVisible({ timeout: 20_000 });
  await expect(rowsFor(page)).toHaveCount(2, { timeout: 20_000 });
}

async function addBySymbol(page: Page, symbol: string, via: "button" | "enter" = "button") {
  await page.getByRole("button", { name: "Añadir empresa" }).first().click();
  const dialog = page.getByRole("dialog", { name: "Añadir a la watchlist" });
  await expect(dialog).toBeVisible();
  const combobox = dialog.getByRole("combobox", { name: "Buscar acciones para añadir a la watchlist" });
  await combobox.fill(symbol);
  if (via === "enter") {
    // La primera visita puede no tener sugerencias; en otra ejecución el
    // catálogo local ya conoce MC.PA. Esperar al resultado de ESTA búsqueda
    // y no elegir por accidente otra acción si cambia el orden.
    // El listbox vive en su propio portal, fuera del diálogo de alta.
    const empty = page.getByText(`Sin resultados para «${symbol}».`, { exact: true });
    const first = page.getByRole("listbox", { name: "Empresas" }).getByRole("option").first()
      .and(page.getByRole("option", { name: new RegExp(`^${symbol.replace(".", "\\.")}\\b`) }));
    await expect(empty.or(first)).toBeVisible({ timeout: 20_000 });
    await combobox.press("Enter");
  } else {
  // Este caso prueba alta manual: salir del buscador cancela su debounce
  // y cierra sugerencias antes de pulsar el botón del símbolo escrito.
  await dialog.getByRole("heading", { name: "Añadir a la watchlist" }).click();
  await dialog.getByRole("button", { name: `Añadir «${symbol}» por su símbolo` }).click();
  }
  await expect(page.getByText(`${symbol} añadido a la watchlist`)).toBeVisible({ timeout: 20_000 });
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  // Success toast precedes router.refresh. The first add replaces the empty
  // state (and its dialog owner) with the table; wait for that server result
  // before opening a dialog that would otherwise be unmounted by the refresh.
  await expect(rowsFor(page).filter({ has: page.locator(`a[href="/research/${symbol}"]`) })).toHaveCount(1, { timeout: 30_000 });
}

for (const vp of VIEWPORTS) {
  test.describe(`watchlist (${vp.name})`, () => {
    test.skip(!runUiE2E, "Set E2E_UI_RUN=1 E2E_USER_FLOWS=1 to run the user-flow suite.");
    test.use(vp.use);
    test.describe.configure({ mode: "serial" });

    test("vacía → añadir US/.L/.PA → ordenar → quitar, incluida una fila ya quitada", { tag: `@watchlist-es-${vp.name}` }, async ({ page }) => {
      await stubWatchlistLogos(page);
      await resetWatchlist();
      await visit(page, "/watchlist");
      await expect(page.locator("html")).toHaveAttribute("lang", "es");
      await expect(page.getByRole("heading", { name: "Mi lista de seguimiento", level: 1, exact: true })).toBeVisible();
      await expect(page.getByText("Tu watchlist está vacía")).toBeVisible();
      await expectHealthyPage(page, "watchlist vacía");

      for (const symbol of SYMBOLS) await addBySymbol(page, symbol, symbol === "MC.PA" ? "enter" : "button");
      await page.reload();
      await page.waitForLoadState("networkidle").catch(() => undefined);
      const rows = rowsFor(page);
      await expect(rows).toHaveCount(SYMBOLS.length, { timeout: 30_000 });
      for (const symbol of SYMBOLS) {
        await expect(page.locator("main").getByRole("link", { name: new RegExp(`^${symbol.replace(".", "\\.")}\\b`) }).first()).toBeVisible();
      }
      await expectHealthyPage(page, "watchlist con 3 valores");

      // El hash solo no garantiza el salto: antes se desplazaba la página y el foco quedaba en BODY.
      const sections = page.getByRole("navigation", { name: "Secciones de la lista de seguimiento" });
      for (const name of ["Detalles", "Análisis"]) {
        await sections.getByRole("link", { name, exact: true }).press("Enter");
        const target = page.getByRole("group", { name, exact: true });
        await expect(target).toBeFocused();
        await expect(target).toBeInViewport();
        await page.keyboard.press("Tab");
        await expect(target.locator(":focus")).toHaveCount(1);
      }

      // ×100: Vodafone cotiza ~1 £ (≈100 peniques). Un importe en GBP/£ por
      // encima de 50 es la cifra en peniques rotulada como libras.
      const vodText = await rows.filter({ has: page.locator("a[href='/research/VOD.L']") }).first().innerText();
      for (const m of vodText.matchAll(/(\d{1,3}(?:\.\d{3})*,\d{2})\s*(?:GBP|£)/g)) {
        expect(Number(m[1].replace(/\./g, "").replace(",", ".")), `VOD.L en libras: ${vodText}`).toBeLessThan(50);
      }

      // Orden por símbolo A→Z y Z→A (enlace en la cabecera o en el menú móvil).
      await visit(page, "/watchlist?sort=symbol&dir=asc");
      const firstLinks = async () =>
        (await rows.evaluateAll((els) =>
          els.map((el) => (el.querySelector("a[href^='/research/']")?.getAttribute("href") ?? "").replace("/research/", "")),
        )).map(decodeURIComponent);
      expect(await firstLinks()).toEqual(["AAPL", "MC.PA", "VOD.L"]);
      await visit(page, "/watchlist?sort=symbol&dir=desc");
      expect(await firstLinks()).toEqual(["VOD.L", "MC.PA", "AAPL"]);
      await expectHealthyPage(page, "watchlist ordenada");

      // Ir a las fichas sin recorrer las cabeceras, conservando el orden solicitado.
      await page.locator('a.skip-link[href="#content"]').press("Enter");
      await page.keyboard.press("Tab");
      const skip = page.getByRole("link", { name: "Saltar a las fichas", exact: true });
      await expect(skip).toBeFocused();
      await expect(skip).toBeInViewport();
      await page.keyboard.press("Enter");
      await expect(page.locator("#watchlist-fichas")).toBeFocused();
      await page.keyboard.press("Tab");
      const firstLink = rows.first().locator("a[href='/research/VOD.L']").first();
      await expect(firstLink).toBeFocused();
      await expect(firstLink).toBeInViewport();

      // Una segunda pestaña se queda con la lista vieja.
      const stale = await page.context().newPage();
      await visit(stale, "/watchlist?sort=symbol&dir=desc");

      // Quitar VOD.L en la primera pestaña.
      await removeVodafone(page);

      // Quitarlo otra vez desde la pestaña vieja: ya no está, así que el
      // resultado tiene que ser "fuera de la watchlist", no un error.
      await removeVodafone(stale);
      await expect(stale.getByText(/No se pudo eliminar/)).toHaveCount(0);
      await stale.close();

      await expectHealthyPage(page, "tras quitar");
    });
  });
}
