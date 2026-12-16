import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { safeHttpUrl } from '@/lib/safe-http-url';

/**
 * FICHA-09/RM-04 (auditoría maestra 2026-12-15): ninguna URL externa del
 * backend o de otro usuario llega a un href sin validar protocolo. La
 * ficha y la comunidad enlazaban source_url/evidence_url crudos
 * (javascript:/data: ejecutables al clic).
 */
describe('safeHttpUrl', () => {
    it('acepta solo http(s) absoluto con hostname', () => {
        expect(safeHttpUrl('https://www.sec.gov/Archives/x.htm')).toBe('https://www.sec.gov/Archives/x.htm');
        expect(safeHttpUrl('http://example.com/a?b=1')).toBe('http://example.com/a?b=1');
    });

    it('rechaza esquemas ejecutables, protocol-relative y malformadas', () => {
        for (const bad of [
            'javascript:alert(1)',
            'JaVaScRiPt:alert(1)',
            'data:text/html,<script>alert(1)</script>',
            'vbscript:msgbox(1)',
            '//evil.example/phish',
            '/research/AAPL',
            'https://',
            'not a url',
            '',
            null,
            undefined,
        ]) {
            expect(safeHttpUrl(bad)).toBeNull();
        }
    });

    it('ningún <a> de ficha/comunidad enlaza una URL externa cruda', () => {
        const roots = ['components/research', 'app/(root)/inversores', 'components/PersonalizedOverview.tsx'];
        const files: string[] = [];
        const walk = (path: string) => {
            if (statSync(path).isDirectory()) {
                for (const entry of readdirSync(path)) walk(join(path, entry));
            } else if (path.endsWith('.tsx')) {
                files.push(path);
            }
        };
        roots.forEach(walk);
        const rawExternalHref = /<a\b[^>]*\bhref=\{(?![^}]*\b(?:safeHttpUrl|safeAssistantSourceUrl|evidenceUrl|secLink)\b)[^}]*\b(?:_url|sourceUrl|evidence_url|\.url)\b/;
        const offenders = files.filter((file) => rawExternalHref.test(readFileSync(file, 'utf8')));
        expect(offenders).toEqual([]);
    });
});
