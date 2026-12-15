import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

/**
 * Guard de los hallazgos QA de la ficha (Nico, 2026-10-19):
 *  (4) "Leer la tesis" con la ultima version en borrador llevaba a
 *      /research/T/tesis vacia (callejon sin salida) y el copy mezclaba
 *      «draft» con "borrador".
 *  (6) En movil el enlace de accion del panel "Calidad financiera segun la
 *      empresa" se pintaba encima del titulo.
 * (10) A 1280px la barra de modulos desbordaba con scrollbar horizontal.
 */

describe('QA ficha: tesis en borrador sin callejon sin salida (4)', () => {
    const tesis = readFileSync('app/(root)/research/[ticker]/tesis/page.tsx', 'utf8');
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).thesisDoc;
    it('el estado se muestra traducido, nunca en crudo («draft»)', () => {
        assert.ok(!tesis.includes('«${latest.status}»'), 'no se interpola el status crudo');
        assert.match(tesis, /draft: 'borrador'/, 'mapa de estados con draft traducido');
        assert.ok(tesis.includes('statusLabel(latest.status, t, locale)'), 'la descripcion usa statusLabel');
    });
    it('el estado vacio ofrece volver a la ficha (no es un callejon)', () => {
        assert.ok(tesis.includes('EmptyLink'), 'usa EmptyLink');
        assert.ok(tesis.includes("?view=thesis`}>{t('research.thesisDoc.reviewVersion'") && es.reviewVersion.startsWith('Revisar la v'), 'accion al borrador en la ficha');
    });
    it('una version datos insuficientes nunca muestra texto: la retencion se anticipa (contrato publicado-only)', () => {
        // canShowThesisText (components/research/ThesisSummary.tsx) exige
        // thesisIsPublic(status) && model.publishable, y thesisIsPublic
        // (lib/research/thesis-publication.ts) solo admite 'published': la
        // rama de retencion se anticipa a cualquier variante no publicada.
        assert.ok(tesis.includes('!canShowThesisText(displayedVersion'), 'la puerta de retencion existe');
        assert.ok(tesis.indexOf('!canShowThesisText(displayedVersion') < tesis.indexOf('!published ? ('), 'la retencion se anticipa al estado vacio');
        // La antigua variante «provisional» era inalcanzable y se elimino:
        // ningun rastro del badge provisional ni del copy del borrador.
        assert.ok(!tesis.includes('provisionalBadge') && !tesis.includes('draftNoFigures'), 'sin variante provisional');
        // El estado sigue traducido para el lector (nunca «insufficient_data» en crudo).
        assert.ok(tesis.includes("insufficient_data: 'datos insuficientes'"), 'estado traducido en statusLabel');
        // Rechazada/sustituida/obsoleta/borrador/datos insuficientes: caen
        // a la retencion o al estado vacio honesto con salida a la ficha;
        // nunca se presentan como publicada valida.
        assert.ok(tesis.includes("t('research.thesisDoc.withheldNote')"), 'nota de retencion explicita');
    });
    it('un tenant nuevo lee la tesis publicada compartida sin generar', () => {
        assert.ok(tesis.includes("latest?.shared && latest.status === 'published'"), 'fallback a la tesis compartida de /latest');
        assert.ok(tesis.includes("research.thesisDoc.sharedReadOnly"), 'aviso de solo lectura');
    });
    it('los botones de exportacion se ocultan sin version publicada (eran un 404)', () => {
        assert.ok(tesis.includes('{published && !isSharedThesis ? ('), 'exportacion condicionada a publicada propia');
    });
    it('el PDF de la ficha siempre se ofrece: publicada o borrador marcado', () => {
        const menu = readFileSync('components/research/ThesisExportMenu.tsx', 'utf8');
        assert.ok(menu.includes('hasPublished'), 'recibe hasPublished');
        assert.ok(menu.includes('pdf?draft=1&draft_version='), 'sin publicada baja el borrador anunciado');
        const pdfRoute = readFileSync('app/api/thesis/[ticker]/pdf/route.ts', 'utf8');
        assert.ok(pdfRoute.includes("'draft=1&pdf=1'"), 'el borrador lo compone el backend (lista blanca, sin veredicto ni cifras)');
        assert.ok(pdfRoute.includes("search.get('draft') === '1'"), 'el borrador solo con draft=1 explicito');
        assert.ok(pdfRoute.includes('memo.draftVersion !== String(draftVersion)'), 'no convierte un memo sin constancia de la versión pedida');
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        assert.ok(page.includes("hasPublished={data.historyDetail.history.some((entry) => entry.status === 'published')}"), 'la ficha lo alimenta');
    });
});

describe('QA ficha: cabecera de panel sin solape en movil (6)', () => {
    it('la cabecera del Panel envuelve las acciones bajo el titulo', () => {
        const panel = readFileSync('components/ui/panel.tsx', 'utf8');
        assert.ok(panel.includes('flex flex-wrap items-start'), 'cabecera con flex-wrap');
    });
    it('el enlace de accion del panel de documentos tiene caja tactil de 44px (375px)', () => {
        const ficha = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        // Medido en produccion a 375px: «Informe frente al año anterior» ~20px de alto.
        assert.ok(ficha.includes('actions={<Link className="inline-flex min-h-11 items-center text-sm text-teal-300" href={`/research/${encodeURIComponent(ticker)}/filings`}>{t(\'research.fichaYearOverYearReport\')}</Link>}'), 'enlace del panel con inline-flex min-h-11 items-center');
    });
    it('los anclas del sumario local tienen 44px de alto Y ancho en movil (375px)', () => {
        const ficha = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        // Medido en produccion a 375px: el ancla «Foso» media 32px de ancho.
        assert.ok(ficha.includes('inline-flex min-h-[44px] min-w-11 items-center text-gray-500 hover:text-teal-300 sm:min-h-0 sm:min-w-0'), 'anclas del sumario con min-h y min-w de 44px en movil');
    });
});

describe('QA ficha: navegación sin scrollbar ni niveles extra (10, revisado 29-oct-2026)', () => {
    it('una sola fila de seis pestañas; sin barra de módulos', () => {
        const nav = readFileSync('components/research/CompanyNavigation.tsx', 'utf8')
            + readFileSync('components/research/CompanyNavigationTabs.tsx', 'utf8');
        // Seis pestañas a un toque alimentadas por TABS; desde #8346 una sola
        // fila deslizable en móvil con pista de fade (mask) y sin scrollbar
        // visible: envolver partía la cabecera en dos filas.
        assert.ok(nav.includes('tabs.map'), 'la fila sale del mapa de pestañas');
        // Contrato vigente (rediseño documentado en CompanyNavigationTabs):
        // barra sticky con pestañas flex-1 de 48px que SÍ envuelven, sin
        // scroll horizontal ni etiquetas recortadas.
        assert.ok(nav.includes('sticky top-[var(--shell-top)]'), 'índice fijo también en móvil');
        assert.ok(nav.includes('flex flex-wrap'), 'las pestañas envuelven, sin scroll');
        assert.ok(!nav.includes('overflow-x-auto'), 'sin scroll horizontal');
        assert.ok(nav.includes('flex-1') && nav.includes('min-h-12'), 'objetivo de 48px repartiendo el ancho');
        assert.ok(nav.includes('whitespace-nowrap'), 'ninguna pestaña se corta a media palabra');
        assert.ok(!nav.includes('Módulos de'), 'sin barra de módulos: son secciones ancladas');
    });
});
