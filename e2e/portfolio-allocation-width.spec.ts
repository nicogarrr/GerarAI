import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import tailwind from '@tailwindcss/postcss';
import postcss from 'postcss';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import PortfolioAllocation from '../components/portfolio/PortfolioAllocation';
import { LocaleProvider } from '../lib/i18n/client';
import type { PortfolioHolding } from '../lib/actions/portfolio.actions';

let css: string;
test.beforeAll(async () => {
    const from = resolve('app/globals.css');
    css = (await postcss([tailwind({ base: process.cwd(), optimize: false })]).process(readFileSync(from, 'utf8'), { from })).css;
});

test.describe('Cartera: las barras usan el ancho disponible sin cortar el porcentaje', () => {
    for (const [width, locale, leveraged] of [[320, 'es', false], [320, 'es', true], [390, 'en', true], [1200, 'en', true]] as const) {
        test(`${width}px, ${locale}, ${leveraged ? 'peso largo sobre neto' : 'solo reparto'}`, async ({ page }) => {
            const known = { symbol: 'AAA', quantity: 1, value: 100_000, cost: 100_000, gain: 0, gainPercent: 0 } as PortfolioHolding;
            const unpriced = { ...known, symbol: 'CCC', value: 0, valueMissing: true };
            const html = renderToStaticMarkup(createElement(LocaleProvider, {
                locale,
                children: createElement(PortfolioAllocation, {
                    holdings: [known, unpriced], baseCurrency: 'EUR', grossExposureValue: 100_000, equityValue: 100_000,
                    cash: leveraged ? -99_999 : 50, marginDebt: leveraged ? 99_999 : 0, netValue: leveraged ? 1 : 100_050,
                }),
            }));
            await page.setViewportSize({ width, height: 540 });
            await page.setContent(`<!doctype html><html lang="${locale}" class="dark"><meta name="viewport" content="width=device-width,initial-scale=1"><style>${css}</style><body><main class="mx-auto my-3 w-[calc(100%-2rem)] max-w-3xl">${html}</main></body></html>`);
            const es = locale === 'es';
            const legend = page.locator('#portfolio-allocation-legend');
            const row = legend.getByRole('listitem');
            await expect(row).toHaveCount(1);
            await expect(row.getByRole('link', { name: 'AAA' })).toBeVisible();
            await expect(page.getByText(es ? /Reparto incompleto/ : /Incomplete allocation/)).toBeVisible();
            await expect(page.getByText(es ? /de tu cartera/ : /of your portfolio/)).toHaveCount(0);
            const ratio = row.getByText(es ? /^100,0\s?%$/ : /^100\.0\s?%$/);
            const net = row.getByTestId('allocation-net-weight-AAA');
            if (leveraged) await expect(net).toHaveText(es ? /^10\.000\.000,0\s?%$/ : /^10,000,000\.0\s?%$/);
            else await expect(net).toHaveCount(0);
            if (process.env.GERARAI_F337_SCREENSHOTS) await page.screenshot({ path: `${process.env.GERARAI_F337_SCREENSHOTS}-${width}-${locale}-${leveraged}.png`, fullPage: true });
            const geometry = await row.evaluate((node) => {
                const rect = node.getBoundingClientRect();
                const rail = node.querySelector<HTMLElement>('[aria-hidden="true"]')!;
                const card = node.closest('.surface-card')!;
                const contentRight = card.getBoundingClientRect().right - parseFloat(getComputedStyle(card).paddingRight);
                return { rectRight: rect.right, contentRight, rectWidth: rect.width, railWidth: rail.getBoundingClientRect().width, scrollWidth: node.scrollWidth, clientWidth: node.clientWidth };
            });
            expect.soft(Math.abs(geometry.rectRight - geometry.contentRight)).toBeLessThanOrEqual(2);
            expect.soft(geometry.scrollWidth).toBeLessThanOrEqual(geometry.clientWidth + 1);
            expect.soft(geometry.railWidth).toBeGreaterThanOrEqual(width >= 1000 ? geometry.rectWidth / 2 : 18);
            for (const value of leveraged ? [ratio, net] : [ratio]) {
                const fit = await value.evaluate((node) => {
                    const range = document.createRange();
                    range.selectNodeContents(node);
                    const boxes = Array.from(range.getClientRects());
                    const row = node.closest('li')!.getBoundingClientRect();
                    return { lines: new Set(boxes.map((box) => box.top)).size, inside: boxes.every((box) => box.left >= row.left && box.right <= row.right + 1) };
                });
                expect.soft(fit).toEqual({ lines: 1, inside: true });
            }
            expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        });
    }
});
