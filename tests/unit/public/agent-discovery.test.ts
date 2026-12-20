// @vitest-environment node
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { renderToString } from 'react-dom/server';

import DemoPage, { metadata as demoMetadata } from '../../../app/(public)/demo/page';
import EnPage, { metadata as enMetadata } from '../../../app/(public)/en/page';
import robots from '../../../app/robots';
import sitemap from '../../../app/sitemap';
import { requiresSession } from '@/lib/auth/session-gate';
import { siteUrl } from '@/lib/config/site';
import { isKnownRoute } from '@/lib/routing/known-routes';
import { buildMcpDiscovery } from '@/lib/security/mcp-discovery';

/**
 * Superficie pública para directorios y agentes: landing en inglés (/en),
 * demo sin cuenta (/demo) y ficheros de descubrimiento (llms.txt,
 * agent-tools.md/json). Si una de estas rutas empezara a exigir sesión o
 * saliera del sitemap/robots, el listado externo apuntaría a un muro.
 */
describe('descubrimiento público: /en, /demo y ficheros para agentes', () => {
    it('/en y /demo existen y no exigen sesión', () => {
        for (const path of ['/en', '/demo']) {
            expect(isKnownRoute(path), path).toBe(true);
            expect(requiresSession(path), path).toBe(false);
        }
        // La demo no abre el Research privado.
        expect(requiresSession('/research/MSFT')).toBe(true);
    });

    it('sitemap anuncia /en y /demo; robots los permite y también los ficheros', () => {
        const urls = sitemap().map((e) => e.url.replace(siteUrl(), ''));
        expect(urls).toContain('/en');
        expect(urls).toContain('/demo');

        const rules = robots().rules;
        const rule = Array.isArray(rules) ? rules[0] : rules;
        for (const path of ['/en', '/demo', '/llms.txt', '/agent-tools.md', '/agent-tools.json']) {
            expect(rule?.allow, path).toContain(path);
        }
    });

    it('llms.txt y agent-tools describen GerarAI sin promesas de rentabilidad', () => {
        const llms = readFileSync('public/llms.txt', 'utf8');
        const toolsMd = readFileSync('public/agent-tools.md', 'utf8');
        const tools = JSON.parse(readFileSync('public/agent-tools.json', 'utf8')) as {
            name: string;
            url: string;
            categories: string[];
            pricing: { model: string; card_required: boolean };
            demo: { account_required: boolean; live_market_data: boolean };
            disclaimer: string;
        };

        for (const raw of [llms, toolsMd]) {
            // Normaliza saltos de línea: las frases clave pueden partirse.
            const text = raw.replace(/\s+/g, ' ').toLowerCase();
            expect(text).toContain('https://gerarai.es/en');
            expect(text).toContain('https://gerarai.es/demo');
            expect(text).toContain('free beta');
            expect(text).toContain('not financial advice');
            expect(text).toContain('no promise of returns');
        }

        expect(tools.name).toBe('GerarAI');
        expect(tools.url).toBe('https://gerarai.es');
        expect(tools.categories.length).toBeGreaterThan(3);
        expect(tools.pricing.model).toBe('free beta');
        expect(tools.pricing.card_required).toBe(false);
        // La demo es muestra etiquetada, nunca datos en vivo fingidos.
        expect(tools.demo.account_required).toBe(false);
        expect(tools.demo.live_market_data).toBe(false);
        expect(tools.disclaimer.toLowerCase()).toContain('not financial advice');
    });

    it('la landing EN lleva a la demo y la demo etiqueta la muestra', () => {
        expect(enMetadata.alternates?.canonical).toBe('/en');
        expect(demoMetadata.alternates?.canonical).toBe('/demo');

        const en = renderToString(EnPage());
        expect(en).toContain('href="/demo?lang=en"');
        expect(en.toLowerCase()).toContain('free beta');
        expect(en.toLowerCase()).toContain('not financial advice');
        expect(en.toLowerCase()).toContain('no promise of returns');

        const demo = renderToString(DemoPage());
        expect(demo).toContain('Microsoft Corporation');
        expect(demo.toLowerCase()).toContain('sample data');
        expect(demo.toLowerCase()).toContain('official');
        expect(demo.toLowerCase()).toContain('calculated');
        // El HTML inicial identifica la muestra y ofrece el aviso ampliado.
        // El texto del InfoTip se comprueba al abrirlo en demo-disclosure.test.tsx.
        expect(demo).toContain('A fixed snapshot, not today');
        expect(demo).toContain('price is not on this page.');
        expect(demo).toMatch(/<button\b[^>]*aria-label="[^"]*What this demo does not show, and why"[^>]*>/);
    });
});

it('discovers a first authorized action for every agent integration', () => {
    const tools = JSON.parse(readFileSync('public/agent-tools.json', 'utf8'));
    const mcp = buildMcpDiscovery();
    const cli = JSON.parse(readFileSync('cli/package.json', 'utf8'));
    const docs = readFileSync('public/agent-tools.md', 'utf8');

    expect(tools.integrations.mcp).toMatchObject({
        discovery: tools.links.mcp_discovery,
        endpoint: mcp.endpoint,
        transport: 'streamable-http',
        read_only: mcp.readOnly,
        first_requests: ['initialize', 'tools/list'],
        tool_visibility: 'authorized_scopes',
    });
    expect(tools.integrations.api).toMatchObject({
        contract: tools.links.openapi,
        first_request: { method: 'GET', url: new URL('/api/v1/me', tools.url).href },
        authentication: 'api_key',
        read_only: true,
    });
    expect(tools.integrations.cli).toMatchObject({
        command: Object.keys(cli.bin)[0],
        installation: 'npm install -g ./cli',
        installation_directory: 'repository_root',
        first_command: ['gerarai', 'whoami', '--json'],
        published_on_npm: false,
    });
    expect(docs).toContain(tools.integrations.cli.first_command.join(' '));
    expect(docs).toContain('Do not treat missing\ndata as zero');
});
