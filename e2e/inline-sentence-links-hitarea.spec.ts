import { readFileSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';
test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI fixture required');

// Regresión (Auditoría 30-nov-2026, Chrome 375px, prod): tres enlaces inline
// dentro de una frase PARTÍAN en dos líneas y el halo before:-inset-N solo
// envolvía el primer fragmento — la segunda línea respondía en 14-16 px:
// - /settings «política de privacidad»: 43,63x14 + 81,69x14 (#6052).
// - /security «restablecer contraseña»: 78,89x16 + 78,33x16.
// - /risk «Inteligencia de cartera»: 103,38x16 + 50,48x16.
//
// Solución: cada enlace es una caja inline-flex min-h-11 ATÓMICA (una caja
// flex no se fragmenta entre líneas) y SIN pseudo-elemento.
//
// Este spec no se fía de las clases: extrae la clase real de cada fuente,
// monta la frase real con el CSS real de la app y hit-testea en navegador
// a 320 y 375 px. Cada caso lleva un control con la clase antigua que DEBE
// fragmentarse: si no discrimina, no vale.

type Case = {
    name: string;
    file: string;
    sentenceCls: string;
    pre: string;
    label: string;
    post: string;
    href: string;
    oldCls: string;
};

const CASES: Case[] = [
    {
        name: 'privacidad de Ajustes',
        file: 'components/settings/LlmSettingsForm.tsx',
        sentenceCls: 'text-xs text-gray-500',
        pre: 'Los proveedores de pago los paga el usuario; GerarAI no asume ese coste. Consulta la',
        label: 'política de privacidad',
        post: '.',
        href: '/privacidad',
        oldCls: "relative text-teal-300 underline underline-offset-4 before:absolute before:-inset-4 before:content-[''] hover:text-teal-200",
    },
    {
        name: 'restablecer contraseña de /security',
        file: 'app/(root)/security/page.tsx',
        sentenceCls: 'text-sm text-gray-400',
        pre: '¿Has olvidado la contraseña? Cierra sesión y solicita un enlace en',
        label: 'restablecer contraseña',
        post: '.',
        href: '/forgot-password',
        oldCls: "relative text-teal-300 before:absolute before:-inset-x-1 before:-inset-y-2 before:content-[''] hover:underline",
    },
    {
        name: 'Inteligencia de cartera de /risk',
        file: 'app/(root)/risk/page.tsx',
        sentenceCls: 'text-sm text-gray-400',
        pre: 'Para el detalle por posición, ver la cartera. Para volatilidad, drawdown, VaR y rendimiento medidos,',
        label: 'Inteligencia de cartera',
        post: '.',
        href: '/portfolio/intelligence',
        oldCls: "relative text-teal-300 before:absolute before:-inset-x-1 before:-inset-y-2 before:content-[''] hover:text-teal-200",
    },
];

async function realAppCss(page: Page): Promise<string> {
    await page.goto('/temas', { waitUntil: 'domcontentloaded' });
    const sheets = await page.locator('link[rel=stylesheet]').evaluateAll(nodes => nodes.map(node => (node as HTMLLinkElement).href));
    expect(sheets.length).toBeGreaterThan(0);
    const css: string[] = [];
    for (const href of sheets) {
        const response = await page.request.get(href);
        expect(response.ok(), href).toBeTruthy();
        css.push(await response.text());
    }
    return css.join('\n');
}

type Geom = { fragments: number; fragHeights: number[]; height: number; centerHit: boolean };

async function measure(page: Page, testid: string): Promise<Geom> {
    return page.evaluate((id) => {
        const a = document.querySelector<HTMLAnchorElement>(`a[data-testid="${id}"]`);
        if (!a) return { fragments: 0, fragHeights: [], height: 0, centerHit: false };
        a.scrollIntoView({ block: 'center' });
        const r = a.getBoundingClientRect();
        const el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return {
            fragments: a.getClientRects().length,
            fragHeights: Array.from(a.getClientRects()).map(fr => Math.round(fr.height * 100) / 100),
            height: Math.round(r.height * 100) / 100,
            centerHit: el ? el.closest('a') === a : false,
        };
    }, testid);
}

for (const width of [320, 375]) {
    for (const c of CASES) {
        test(`${c.name}: caja atómica >=44 px sin fragmentar a ${width}px`, async ({ page, browser }) => {
            const source = readFileSync(c.file, 'utf8');
            const newCls = source.match(/className="(inline-flex min-h-11[^"]*text-teal-300[^"]*)"/)?.[1];
            expect(newCls, `clase del enlace extraída de ${c.file}`).toBeTruthy();
            expect(newCls, 'la solución no puede depender de un pseudo-elemento').not.toContain('before:');
            const css = await realAppCss(page);
            const context = await browser.newContext({ viewport: { width, height: 812 }, javaScriptEnabled: false });
            const fixture = await context.newPage();
            await fixture.setContent(`<style>${css}</style><main class="mx-auto w-full max-w-7xl px-4 py-6">
                <div data-testid="nuevo">
                    <p class="${c.sentenceCls}">${c.pre}</p>
                    <p class="mt-1 ${c.sentenceCls}"><a data-testid="n-link" class="${newCls ?? ''}" href="${c.href}">${c.label}</a>${c.post}</p>
                </div>
                <div data-testid="viejo" class="mt-6">
                    <p class="${c.sentenceCls}" style="width:120px">${c.pre} <a data-testid="v-link" class="${c.oldCls}" href="${c.href}">${c.label}</a>${c.post}</p>
                </div>
            </main>`);
            try {
                const nuevo = await measure(fixture, 'n-link');
                expect(nuevo.fragments, 'el enlace no debe partirse en fragmentos inline').toBe(1);
                expect(nuevo.height).toBeGreaterThanOrEqual(44);
                expect(nuevo.centerHit).toBe(true);

                // Control determinista: contenedor de 120 px, más estrecho
                // que cualquier palabra del enlace, así que el inline viejo
                // se parte SIEMPRE; si no lo hace, el fixture no discrimina.
                // La señal del fallo es por fragmento (cada línea responde
                // en 14-16 px), no la caja unión.
                const viejo = await measure(fixture, 'v-link');
                expect(viejo.fragments, 'el control con la clase antigua debe fragmentarse').toBeGreaterThan(1);
                expect(Math.max(...viejo.fragHeights), 'cada fragmento del control queda por debajo de 44 px').toBeLessThan(44);
            } finally {
                await context.close();
            }
        });
    }
}
