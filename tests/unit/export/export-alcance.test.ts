import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import enExport from '@/lib/i18n/messages/en/export.json';
import esExport from '@/lib/i18n/messages/es/export.json';
import enSecurity from '@/lib/i18n/messages/en/security.json';
import esSecurity from '@/lib/i18n/messages/es/security.json';

/**
 * Auditoría visual equipo 4: /export titulaba «Exportación» pero solo da el
 * diario de un año y las tesis Obsidian; la copia completa vive en
 * Seguridad sin enlace cruzado, y nadie avisaba de la sensibilidad del
 * fichero descargado.
 */
describe('/export declara su alcance y enlaza la copia completa', () => {
    const exportPage = readFileSync('app/(root)/export/page.tsx', 'utf8');
    const securityPage = readFileSync('app/(root)/security/page.tsx', 'utf8');

    it('título y alcance dicen diario+tesis, no «todo»', () => {
        expect(esExport.header.title).toBe('Exportación de diario y tesis');
        expect(esExport.header.scope).toMatch(/solo tu diario de decisiones de un año/);
        expect(esExport.header.scope).toMatch(/No es la copia completa/);
        expect(enExport.header.title).toBe('Journal and thesis export');
        expect(enExport.header.scope).toMatch(/not the full copy/);
    });

    it('enlace cruzado en ambos sentidos', () => {
        expect(exportPage).toContain('href="/security"');
        expect(exportPage).toContain("t('export.header.scopeLink')");
        expect(securityPage).toContain('href="/export"');
        expect(securityPage).toContain("t('security.page.journalExportLink')");
        expect(esSecurity.page.journalExportLink).toMatch(/Exportación de diario y tesis/);
        expect(enSecurity.page.journalExportLink).toMatch(/Journal and thesis export/);
    });

    it('aviso de sensibilidad del fichero en ambos idiomas', () => {
        expect(esExport.header.sensitivity).toMatch(/contienen tu cartera/);
        expect(esExport.header.sensitivity).toMatch(/extracto bancario/);
        expect(enExport.header.sensitivity).toMatch(/contain your portfolio/);
        expect(enExport.header.sensitivity).toMatch(/bank statement/);
        expect(exportPage).toContain("t('export.header.sensitivity')");
    });
});
