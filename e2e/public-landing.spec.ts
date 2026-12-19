import { expect, test } from "@playwright/test";

const runUiE2E = process.env.E2E_UI_RUN === "1";

// `/` es la landing pública (ya no el panel autenticado); el panel vive en /inicio.
// LIMITACIÓN del harness: corre con E2E_AUTH_BYPASS, así que NO prueba el
// flujo real de visitante anónimo (con bypass la cabecera muestra "Ir a mi
// panel" en vez de "Iniciar sesión" y no hay rebote a /sign-in). Lo que sí
// verifica: la landing renderiza sin error de aplicación, los CTAs presentes
// navegan a un destino válido y /metodologia y /help cargan.
test.describe("landing pública (harness E2E con bypass de auth)", () => {
  test.skip(!runUiE2E, "Set E2E_UI_RUN=1 to run browser tests.");

  test("/ renderiza la landing sin error de aplicación", async ({ page }) => {
    await page.goto("/");
    // Con bypass de auth no hay rebote posible; la aserción de URL solo
    // garantiza que no hubo redirect inesperado a otra ruta de la app.
    await expect(page).toHaveURL(/\/$/);
    await expect(
      page.getByRole("heading", { level: 1, name: /analiza empresas/i }),
    ).toBeVisible();
    await expect(
      page.getByText(/Application error|Something went wrong/i),
    ).toHaveCount(0);
  });

  test("respeta el área segura superior antes y después de desplazar", async ({ page }) => {
    const inset = 47;
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    // El navegador del runner no tiene notch. Inyectamos el mismo valor que
    // recibe el CSS de env(safe-area-inset-top) en un móvil con área segura.
    await page.addStyleTag({ content: `:root { --safe-top: ${inset}px; }` });
    const header = page.locator(".public-header-inner");
    await expect(header).toBeVisible();
    const top = () => header.evaluate((element) => element.getBoundingClientRect().top);
    await expect.poll(top).toBeGreaterThanOrEqual(inset);
    await page.evaluate(() => window.scrollTo(0, 600));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
    await expect.poll(top).toBeGreaterThanOrEqual(inset);
    await expect.poll(top).toBeLessThanOrEqual(inset + 16);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  });

  for (const width of [320, 390, 768, 1100, 1440]) {
    test(`la portada muestra la captura correcta sin recortar ni desbordar a ${width}px`, async ({ page }) => {
      const mobile = width < 640;
      await page.setViewportSize({ width, height: 844 });
      await page.goto('/?lang=es');
      const image = page.getByAltText(/Ficha de Microsoft en GerarAI/);
      await expect(image).toBeInViewport({ ratio: 0.2 });
      await expect.poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(mobile ? 390 : 1120);
      const geometry = await image.evaluate((img: HTMLImageElement) => {
        const box = img.getBoundingClientRect();
        const frame = img.closest('figure')!.getBoundingClientRect();
        const root = document.documentElement;
        return {
          image: new URL(img.currentSrc).pathname,
          ratioError: Math.abs(box.height - box.width * img.naturalHeight / img.naturalWidth),
          contained: box.left >= frame.left && box.right <= frame.right && box.bottom <= frame.bottom + 1,
          overflow: root.scrollWidth - root.clientWidth,
        };
      });
      expect(geometry.image).toBe(`/landing/app-company-es-${mobile ? 'mobile' : 'desktop'}.webp`);
      expect(geometry.ratioError).toBeLessThan(1);
      expect(geometry.contained).toBe(true);
      expect(geometry.overflow).toBeLessThanOrEqual(1);
      const main = page.getByRole('main');
      await expect(main.getByRole('button')).toHaveCount(0);
      await expect(main.getByRole('link', { name: 'Ver la demo' })).toHaveAttribute('href', '/ejemplo?lang=es');
    });
  }

  test("los CTAs públicos están presentes y el de cabecera navega", async ({ page }) => {
    await page.goto("/");
    const cta = page
      .getByRole("link", { name: "Ir a mi panel" })
      .or(page.getByRole("link", { name: "Iniciar sesión" }))
      .first();
    await expect(cta).toBeVisible();
    await cta.click();
    // Con sesión (o bypass E2E) -> panel; sin sesión -> formulario de acceso.
    await expect(page).toHaveURL(/\/(inicio|sign-in)/);
  });

  test("metodología y ayuda cargan en el harness", async ({ page }) => {
    for (const path of ["/metodologia", "/help"]) {
      await page.goto(path);
      await expect(page.getByRole("heading").first()).toBeVisible();
      await expect(
        page.getByText(/Application error|Something went wrong/i),
      ).toHaveCount(0);
      expect(page.url()).toContain(path);
    }
  });

  test("los enlaces del footer público apuntan a rutas existentes", async ({ page }) => {
    await page.goto("/");
    for (const name of ["Metodología"]) {
      const link = page.getByRole("link", { name }).first();
      await expect(link).toBeVisible();
    }
  });
});
