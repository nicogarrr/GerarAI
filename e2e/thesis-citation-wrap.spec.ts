import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import tailwind from '@tailwindcss/postcss';
import postcss from 'postcss';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import ThesisMarkdown from '../components/research/ThesisMarkdown';

const longLabel = 'ReportIdentifier2026'.repeat(10);
const href = 'https://example.test/source?version=3';
let css: string;

test.beforeAll(async () => {
    const from = resolve('app/globals.css');
    css = (await postcss([tailwind({ base: process.cwd(), optimize: false })])
        .process(readFileSync(from, 'utf8'), { from })).css;
});

for (const [width, locale, shortLabel] of [[390, 'es', 'Informe de referencia'], [1200, 'en', 'Source report']] as const) {
    test(`las citas de tesis y su scroll interno no ensanchan la página a ${width}px`, async ({ page }) => {
        await page.setViewportSize({ width, height: 720 });
        const content = [
            `[${longLabel}](${href})`, `[${shortLabel}](${href})`,
            '| Fecha | Importe | Evidencia |\n| --- | --- | --- |\n| 2026 | EUR 12.34 | Fuente declarada |',
            `\`\`\`text\n${longLabel}\n\`\`\``,
        ].join('\n\n');
        const markup = renderToStaticMarkup(createElement(ThesisMarkdown, { content, locale }));
        await page.setContent(`<!doctype html><html lang="${locale}" class="dark"><meta name="viewport" content="width=device-width,initial-scale=1"><style>${css}</style><body><main class="m-4 max-w-3xl">${markup}</main></body></html>`);
        const long = page.getByRole('link', { name: longLabel });
        const short = page.getByRole('link', { name: shortLabel });
        await expect(long).toBeVisible();
        await expect(short).toBeVisible();
        const main = await page.locator('main').boundingBox();
        if (!main) throw new Error('No thesis document');
        for (const link of [long, short]) {
            await expect(link).toHaveAttribute('href', href);
            await expect(link).toHaveAttribute('target', '_blank');
            await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
            await expect(link).toHaveCSS('text-decoration-line', 'underline');
            const box = await link.boundingBox();
            if (!box) throw new Error('No citation chip');
            expect(box.height).toBeGreaterThanOrEqual(44);
            expect(box.x + box.width).toBeLessThanOrEqual(main.x + main.width);
            expect(await link.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        await page.keyboard.press('Tab');
        await expect(long).toBeFocused();
        await expect(long).toHaveCSS('outline-width', '2px');
        await expect(long).toHaveCSS('outline-style', 'solid');
        await page.keyboard.press('Tab');
        await expect(short).toBeFocused();
        await expect(short).toHaveCSS('outline-width', '2px');
        await expect(short).toHaveCSS('outline-style', 'solid');
        const table = page.getByRole('region').filter({ has: page.getByRole('table') });
        const code = page.locator('pre');
        await expect(table).toHaveAttribute('tabindex', '0');
        for (const region of [table, code]) {
            await expect(region).toHaveCSS('overflow-x', 'auto');
            const measured = await region.evaluate((node) => {
                node.scrollLeft = 60;
                return { width: node.clientWidth, scrollWidth: node.scrollWidth, moved: node.scrollLeft };
            });
            expect(measured.width).toBeLessThan(main.width);
            if (width === 390 || region === code) {
                expect(measured.scrollWidth).toBeGreaterThan(measured.width);
                expect(measured.moved).toBeGreaterThan(0);
            }
        }
    });
}
