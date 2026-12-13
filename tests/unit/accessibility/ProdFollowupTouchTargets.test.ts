import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
const src = (path: string) => readFileSync(path, 'utf8');
describe('production mobile follow-up touch controls', () => {
    it('enlarges remaining standalone links and disclosures locally', () => {
        for (const path of ['components/research/NewsHeadline.tsx', 'components/historical-stress/HistoricalStressView.tsx', 'components/research/CompanyTechnicalChart.tsx', 'app/(root)/cuellos/page.tsx', 'app/(root)/ownership/page.tsx']) {
            expect(src(path)).toContain('min-h-11');
        }
        expect(src('components/insider/InsiderFeed.tsx')).toContain('inline-flex min-h-11 min-w-11 items-center gap-1');
        expect(src('components/markets/LiveMarketsPanel.tsx')).toContain('<Button className="min-w-11" variant="ghost"');
    });
    it('keeps sotp edit inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (valoracion): los inputs del formulario
        // SOTP median 40px de alto. Fix scoped (el Input compartido no se toca).
        const sotp = src('components/research/SotpBreakdownSection.tsx');
        const total = (sotp.match(/<Input /g) || []).length;
        const tactile = (sotp.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps fuentes import/upload inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (vista fuentes): los 4 inputs de los
        // paneles «Subir fuente primaria» e «Importar desde URL» median 40px
        // (w=267 h=40). Fix scoped (el Input compartido no se toca).
        const ficha = src('app/(root)/research/[ticker]/page.tsx');
        const addSource = ficha.split('data-testid="add-source"')[1] ?? '';
        const total = (addSource.match(/<Input /g) || []).length;
        const tactile = (addSource.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps share-capital source links and pager at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (deploy 3, vista finanzas): los enlaces
        // de fuente «SEC · fecha · Presentado» median 14px y los botones del
        // paginador «Anterior»/«Siguiente» 20px.
        const panel = src('components/research/ShareCapitalPanel.tsx');
        expect(panel).toContain('className="inline-flex min-h-11 items-center text-xs text-teal-300"');
        const pagers = panel.match(/<button className="inline-flex min-h-11 min-w-11 items-center justify-center text-teal-300 disabled:text-gray-600"/g) ?? [];
        expect(pagers).toHaveLength(2);
    });
    it('keeps driver-assumptions form inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (deploy 3, vista valoracion): los 5
        // inputs del formulario «nueva version» de supuestos median 40px.
        // Fix scoped (el Input compartido no se toca).
        const section = src('components/research/sections/DriverAssumptionsSection.tsx');
        const total = (section.match(/<Input /g) || []).length;
        const tactile = (section.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps seguimiento panel links at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (vista seguimiento, AAPL). Receta del
        // auditor (NO-FAV de 4be7d48a): enlaces cortos de una linea
        // («Ver Form 4», «Form 4 ->», «Ver PTR», «13F original», «Form 4
        // original»): whitespace-nowrap + before:-inset-y-4 -inset-x-2 =>
        // 14+16+16 = 46px efectivos, sin partir. Enlaces largos («SEC Form
        // N-PORT Data Sets», dataset 13F, «Ver todos los politicos»): linea
        // propia con flex min-h-11 w-fit items-center (caja atomica 44px).
        // Nombres: ancla bloque flex min-h-11 min-w-0 + <span break-words>
        // (patron #6063; break-words desde el 3-dic-2026: truncate cortaba
        // «VANGUARD TOTAL STOCK MARKET INDEX FUND» ~95px a 375px en prod).
        const SHORT = /relative whitespace-nowrap text-teal-300 underline [^"]*before:absolute before:-inset-x-2 before:-inset-y-4 before:content-\[''\]/g;
        const shortExpected: Array<[string, number]> = [
            ['components/research/InsidersSection.tsx', 2],
            ['components/research/PoliticiansSection.tsx', 1],
            ['app/(root)/research/[ticker]/page.tsx', 1], // #7505: el bloque Form 4 vive en InsidersSection (insidersV2); en la pagina queda el 13F original
        ];
        for (const [path, count] of shortExpected) {
            expect(src(path).match(SHORT) ?? []).toHaveLength(count);
        }
        const LONG = /relative flex min-h-11 w-fit items-center text-teal-300 underline /g;
        const longExpected: Array<[string, number]> = [
            ['components/research/PoliticiansSection.tsx', 1],
            ['components/research/FundHoldersPanel.tsx', 1],
            ['components/research/InstitutionalHoldersPanel.tsx', 1],
        ];
        for (const [path, count] of longExpected) {
            expect(src(path).match(LONG) ?? []).toHaveLength(count);
        }
        const NAME = /<a className="flex min-h-11 min-w-0 items-center text-sm font-medium text-teal-300 hover:text-teal-200"[^>]*>\{\/\* break-words[\s\S]*?<span className="break-words">\{(fund|holder)\.name\}<\/span><\/a>/;
        expect(src('components/research/FundHoldersPanel.tsx')).toMatch(NAME);
        expect(src('components/research/InstitutionalHoldersPanel.tsx')).toMatch(NAME);
    });
    it('keeps guide-context news headlines at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (vista seguimiento): los titulares de
        // «Ultimas noticias» del panel de contexto median 36px (multilinea
        // inline). Mismo patron aceptado que NewsHeadline (#6063).
        expect(src('components/research/GuideContextPanel.tsx')).toContain('className="inline-flex min-h-11 min-w-0 max-w-full items-center [overflow-wrap:anywhere] text-teal-300 underline">{news.title}</a>');
    });
    it('keeps management-credibility form inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (vista seguimiento, AAPL): los 6 inputs
        // del formulario «Registrar promesa» (promise_date, expected_period,
        // metric, target_value, unit, source_document_id) y el de explicacion
        // median 40px. Fix scoped (el Input compartido no se toca).
        const section = src('components/research/sections/ManagementCredibilitySection.tsx');
        const total = (section.match(/<Input /g) || []).length;
        const tactile = (section.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps thesis memo citation links at 46px effective touch targets (375px)', () => {
        // Medido en produccion a 375px (vista tesis, AAPL): las citas de
        // procedencia «[n]» median 14px. Receta del auditor para enlaces
        // cortos de una linea: whitespace-nowrap + before:-inset-y-4
        // -inset-x-2 (14+16+16 = 46px efectivos, sin partir).
        // Citas [n] seguidas: caja atomica 44x44 inline-flex (el pseudo de
        // -inset-x-2 se solapaba entre citas contiguas y robaba 4px; NO-FAV
        // del auditor sobre 597ad9e2). Enlace «Fuente» de la narrativa:
        // receta de pseudo 46px (validada).
        const CITE = 'className="ml-1 inline-flex min-h-11 min-w-11 items-center justify-center whitespace-nowrap text-teal-400 underline"';
        expect(src('components/research/ThesisMemo.tsx')).toContain(CITE);
        const NARR = /relative whitespace-nowrap text-teal-400 underline before:absolute before:-inset-x-2 before:-inset-y-4 before:content-\[''\]/g;
        expect(src('components/research/ThesisMemo.tsx').match(NARR) ?? []).toHaveLength(1);
    });
    it('keeps superinvestor holder names tactile in seguimiento (375px)', () => {
        // Medido en produccion a 375px (deploy 4, AAPL ?view=seguimiento):
        // nombres de superinversor («Warren Buffett», «Markel», etc., x8)
        // w=33-199 h=20. Receta auditor para nombres truncables: flex min-h-11
        // min-w-0 items-center + span.truncate (nunca inline-flex+truncate).
        const page = src('app/(root)/research/[ticker]/page.tsx');
        const links = (page.match(/<Link className="[^"]*" href=\{\`\/inversores\//g) || []).length;
        const tactile = (page.match(/<Link className="flex min-h-11 min-w-0 items-center[^"]*" href=\{\`\/inversores\//g) || []).length;
        const spans = (page.match(/<span className="truncate">\{holder\.name\}<\/span>/g) || []).length;
        expect(links).toBeGreaterThan(0);
        expect(tactile).toBe(links);
        expect(spans).toBe(links);
    });
    it('keeps "Volver" back links tactile on insider and corporate-actions (375px)', () => {
        // Medido en produccion a 375px: «Volver a AAPL» w=343 h=20 tanto en
        // /insider?ticker=AAPL como en /corporate-actions?ticker=AAPL.
        // Convencion del repo: inline-flex min-h-11 (tesis page, inversores).
        for (const file of ['app/(root)/insider/page.tsx', 'app/(root)/corporate-actions/page.tsx']) {
            const page = src(file);
            const backs = (page.match(/inline-flex [^"']*gap-2 text-sm text-gray-500/g) || []).length;
            const tactile = (page.match(/inline-flex min-h-11 items-center gap-2 text-sm text-gray-500/g) || []).length;
            expect(backs).toBeGreaterThan(0);
            expect(tactile).toBe(backs);
        }
    });
    it('keeps short source links tactile in fuentes and valoracion (375px)', () => {
        // Medido en produccion a 375px: «Ver tesis vN» (x29, vista fuentes,
        // w=78 h=14), «ver sus 3 escenarios» (valoracion, w=123 h=14) y la
        // accion de panel «Anadir a la biblioteca» (w=148 h=20) quedaban <44px.
        const audit = src('components/research/SourceAuditDetail.tsx');
        const thesisLinks = (audit.match(/view=thesis/g) || []).length;
        const thesisTactile = (audit.match(/relative whitespace-nowrap[^"']*before:-inset-x-2 before:-inset-y-4[^"']*view=thesis/g) || []).length
            + (audit.match(/before:-inset-x-2 before:-inset-y-4/g) || []).length;
        expect(thesisLinks).toBeGreaterThan(0);
        expect(thesisTactile).toBe(thesisLinks);

        const model = src('components/research/FundamentalModelPanels.tsx');
        const noteLinks = (model.match(/view=valuation/g) || []).length;
        const noteTactile = (model.match(/before:-inset-x-2 before:-inset-y-4/g) || []).length;
        expect(noteLinks).toBeGreaterThan(0);
        expect(noteTactile).toBe(noteLinks);

        // app/**: guarda estructural (fuera de cobertura, criterio auditor).
        const page = src('app/(root)/research/[ticker]/page.tsx');
        const panelActions = (page.match(/actions=\{<Link /g) || []).length;
        const tactileActions = (page.match(/actions=\{<Link className="inline-flex min-h-11 items-center/g) || []).length;
        expect(panelActions).toBeGreaterThan(0);
        expect(tactileActions).toBe(panelActions);
    });
    it('keeps terminal form inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (vista finanzas#terminal, AAPL): los
        // inputs «metrics» y «years» del formulario del terminal median 40px
        // (w=309 h=40). Fix scoped (el Input compartido no se toca).
        const section = src('components/research/sections/FinancialTerminalSection.tsx');
        const total = (section.match(/<Input /g) || []).length;
        const tactile = (section.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps portfolio forecast thesis links at 44px touch targets (375px)', () => {
        // Medido a 375px en local (cuenta audit, pestaña Previsión): el enlace
        // «GOOGL» de la posición más pesada medía h=16 w=52. Hermanos del
        // ExcludedList de #6102 (mismo destino view=thesis, misma receta).
        const forecast = src('components/portfolio/PortfolioForecast.tsx');
        const thesis = (forecast.match(/\?view=thesis`\}/g) || []).length;
        const tactile = (forecast.match(/\?view=thesis`\}\s*\n\s*className="inline-flex min-h-11 items-center/g) || []).length;
        expect(thesis).toBeGreaterThan(0);
        expect(tactile).toBe(thesis);
    });
    it('keeps input sizing scoped instead of changing shared input behavior', () => {
        // #6278 cambió el borde base (gray-600 -> gray-700/80); el contrato es la altura compartida h-10 sin tocar,
        // no la cadena exacta del borde. Los 44px van por className en cada sitio (abajo).
        const base = src('components/ui/input.tsx').match(/"([^"]*\bh-10\b[^"]*)"/);
        expect(base).not.toBeNull();
        const baseTokens = (base as RegExpMatchArray)[1].split(/\s+/);
        expect(baseTokens).toContain('h-10');
        expect(baseTokens).not.toContain('h-11');
        expect(baseTokens).not.toContain('min-h-11');
        expect(src('app/(root)/research/news/page.tsx')).toContain('<Input className="min-h-11"');
        expect(src('app/(root)/research/[ticker]/page.tsx')).toContain('<Input className="min-h-11"');
        expect(src('app/(root)/portfolio/intelligence/page.tsx')).toContain('className="min-h-11 w-24"');
    });
});


describe('configuración del modelo del chat: enlace táctil', () => {
    it('el enlace de proveedor y modelo conserva min-h-11 y alineación inline-flex', () => {
        const source = src('components/settings/BrainChatModelForm.tsx');
        const anchor = /<a\s+className="([^"]*)"\s+href="#llm">\s*\{t\('settings\.llm\.chatModelManage'\)\}/.exec(source);
        expect(anchor).not.toBeNull();
        const classes = anchor![1].split(/\s+/);
        expect(classes).toContain('min-h-11');
        expect(classes).toContain('inline-flex');
        expect(classes).toContain('items-center');
    });
});
