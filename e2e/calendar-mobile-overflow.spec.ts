import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI fixture required');
test.use({ hasTouch: true, isMobile: true });

const destinations = [
    '/calendar', '/calendar/resultados', '/calendar/dividendos', '/calendar/ipos',
    '/macro-calendar', '/corporate-actions', '/calendar/suscripcion',
];

for (const locale of ['es', 'en']) {
    for (const path of ['/calendar', '/corporate-actions']) {
        test(`${path} (${locale}): only the calendar rail can scroll horizontally`, async ({ page, context, baseURL }) => {
            await context.addCookies([{ name: 'gerarai_locale', value: locale, url: baseURL! }]);
            await page.setViewportSize({ width: 320, height: 760 });
            await page.goto(path);
            const nav = page.getByRole('navigation').filter({ has: page.locator('a[href="/calendar/suscripcion"]') });
            const links = nav.getByRole('link');
            await expect(links).toHaveCount(destinations.length);
            expect(await links.evaluateAll(nodes => nodes.map(node => node.getAttribute('href')))).toEqual(destinations);
            await expect(nav.locator('[aria-current="page"]')).toHaveAttribute('href', path);

            for (const width of [320, 390, 1200]) {
                await page.setViewportSize({ width, height: 760 });
                const geometry = await nav.evaluate(el => {
                    const doc = document.documentElement;
                    const { left, right } = el.getBoundingClientRect();
                    return { excess: doc.scrollWidth - doc.clientWidth, left, right, viewport: doc.clientWidth,
                        railExcess: el.scrollWidth - el.clientWidth, railOverflow: getComputedStyle(el).overflowX };
                });
                expect.soft(geometry.excess, `${width}px: document overflow`).toBe(0);
                expect.soft(geometry.left, `${width}px: rail left edge`).toBeGreaterThanOrEqual(0);
                expect.soft(geometry.right, `${width}px: rail right edge`).toBeLessThanOrEqual(geometry.viewport);
                expect(geometry.railOverflow).toBe('auto');
                if (width < 400) expect(geometry.railExcess).toBeGreaterThan(0);
            }

            await page.setViewportSize({ width: 320, height: 760 });
            await links.first().focus();
            for (let i = 1; i < destinations.length; i++) await page.keyboard.press('Tab');
            await expect(links.last()).toBeFocused();
            const lastTab = await links.last().evaluate(el => {
                const { left, right } = el.getBoundingClientRect();
                const rail = el.closest('nav')!.getBoundingClientRect();
                return { left, right, railLeft: rail.left, railRight: rail.right, documentOffset: window.scrollX };
            });
            expect(lastTab.left).toBeGreaterThanOrEqual(lastTab.railLeft);
            expect(lastTab.right).toBeLessThanOrEqual(lastTab.railRight);
            expect(lastTab.documentOffset).toBe(0);
        });
    }
}
