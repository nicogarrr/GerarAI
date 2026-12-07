import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// app/layout.tsx es un server component sin test de render: se fija por texto
// que ServiceWorkerRegister e InstallPromptBanner solo se montan en
// producción (en dev las cachés del SW estorban al hot-reload).
describe('app/layout.tsx monta la PWA solo en producción', () => {
    const src = readFileSync('app/layout.tsx', 'utf8');
    const gate = src.indexOf("process.env.NODE_ENV === 'production'");

    it('existe un único gate NODE_ENV === production', () => {
        expect(gate).toBeGreaterThan(-1);
        expect(src.split("process.env.NODE_ENV === 'production'")).toHaveLength(2);
    });

    it('ServiceWorkerRegister e InstallPromptBanner se montan dentro del gate, con null fuera', () => {
        const tail = src.slice(gate);
        const end = tail.indexOf(': null}');
        expect(end).toBeGreaterThan(-1);
        const gated = tail.slice(0, end);
        expect(gated).toContain('<ServiceWorkerRegister />');
        expect(gated).toContain('<InstallPromptBanner />');
        expect(src.slice(0, gate)).not.toContain('<InstallPromptBanner />');
        expect(src.slice(0, gate)).not.toContain('<ServiceWorkerRegister />');
        expect(src.slice(gate + end)).not.toContain('<InstallPromptBanner />');
    });
});
