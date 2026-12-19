import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// Zona táctil de los enlaces inline (auditoría móvil 18-nov-2026 sobre prod,
// viewport 390x844): en /watchlist había 169 objetivos <44 px (152 enlaces de
// evidencia «métrica: valor» a SEC a 14 px en ValuationSummaryGrid y 16
// tickers a 20 px en New13fSection), en /temas 23 (gastadores del flujo a
// 16 px y enlace del cuello a 14 px) y en /screener 10 (nombre de empresa a
// 20 px; el ticker ya era min-h-[44px]).
//
// Dos patrones según el paso de la lista:
// - Paso >= ~36 px o tarjeta acolchada: pseudo-elemento before:-inset-3.5
//   (48/44 px efectivos sin tocar el layout), el mismo de DcaLevelBadge y
//   NewsSection.
// - Paso denso (<28 px): 44 px solaparía la fila vecina; se agranda la fila
//   real a 32 px (min-h-8) o el padding propio (-my-1.5/py-1.5): >=24 px de
//   WCAG 2.5.8 sin solapes.

const src = (p: string) => readFileSync(p, 'utf8');

describe('zona táctil de enlaces inline', () => {
    it('los tickers de nuevas posiciones 13F de la watchlist llegan a 32 px de alto y >=29 px de ancho sin cambiar el ritmo', () => {
        // Alto 32 px deliberado (paso de fila 28 px). Ancho: medido en prod a
        // 375px (3-dic-2026) los tickers de 2 letras (BN, CB, KO, MA) quedaban
        // en 17 px, por debajo del mínimo WCAG 2.5.8 (24 px) que el propio
        // comentario del componente cita; -mx-1.5/px-1.5 suma 12 px de zona
        // táctil dentro del gap-3 sin mover el texto.
        const s = src('components/watchlist/New13fSection.tsx');
        expect(s).toContain('className="-mx-1.5 -my-1.5 shrink-0 px-1.5 py-1.5 font-mono text-sm font-bold text-gray-200"');
        expect(s).not.toContain('className="-my-1.5 shrink-0 py-1.5 font-mono text-sm font-bold text-gray-200"');
    });

    it('el ticker de cada fila de la watchlist cruza el mínimo WCAG de 24 px efectivos (23-42 px medidos en prod, 3-dic-2026)', () => {
        // Medido en prod a 375px: el enlace del ticker tenía min-h-11 pero
        // min-w-0: CB 24 px, KO 25, BN 26, MA 28, ADI 32, CPT 34, KKR 37,
        // INTC 42 de ancho. -mr-5/pr-5 NO da 44 px efectivos: medido por el
        // auditor con elementFromPoint, la campana vecina (h-11 w-11,
        // posterior en el DOM) recibe el toque sobre los 20 px de padding.
        // El efecto real: el gap-1 (4 px) deja de ser zona muerta y pasa al
        // enlace (CB 23 -> 26 px): todos los tickers cruzan el mínimo WCAG
        // 2.5.8 de 24 px. Se elige este arreglo porque NO mueve nada:
        // campana en x idéntica en las 12 filas, medido con estilos
        // equivalentes inyectados en prod (capturas antes/después
        // idénticas). z-10 en el enlace descartado: robaría 16 px de la
        // campana.
        const s = src('app/(root)/watchlist/page.tsx');
        // El tamaño de fuente subió (text-lg en móvil); el contrato táctil
        // es min-h-11 + -mr-5/pr-5, no la cadena exacta de clases.
        expect(s).toMatch(/className="flex min-h-11 min-w-0 items-center max-xl:wrap-anywhere xl:truncate text-(?:base|lg) font-bold[^"]*-mr-5 pr-5 xl:-mr-0 xl:pr-0"/);
        expect(s).not.toContain('min-w-11 items-center truncate');
    });

    it('los tickers de las listas de /discover amplían su zona con el pseudo-elemento -inset-3.5 (16 px medidos en prod, 3-dic-2026)', () => {
        // Medido en prod a 375px: los enlaces de ticker de «Hoy en el mercado»
        // (FWRD, BE 20px de ancho, AEHR, SMMT...), ideas y «esta semana»
        // median 16 px de alto (texto 14px). Paso de fila >= ~36 px: patrón
        // documentado antes:-inset-3.5 (48/44 px efectivos sin tocar el
        // layout, mismo de NewsHeadline/ThemeFlow). Vecinos no interactivos
        // (nombre, % cambio, fecha), no hay solape de objetivos.
        // El enlace de los movers vive en la hoja cliente MoverName (el
        // bloque lo compone, sin cambiar el patrón táctil).
        for (const path of ['components/discover/MoverName.tsx', 'components/discover/DiscoverIdeasBlock.tsx', 'components/discover/DiscoverWeekBlock.tsx']) {
            const s = src(path);
            // wrap-anywhere (nombres enteros en móvil, #10632) puede ir
            // entre relative y el tamaño: el contrato es el pseudo -inset-3.5.
            expect(s, path).toMatch(/relative (?:wrap-anywhere )?text-(?:sm|base) font-semibold text-teal-300 hover:text-teal-200 before:absolute before:-inset-3\.5 before:content-\[''\]/);
            expect(s, path).not.toMatch(/<Link className="text-(?:sm|base) font-semibold text-teal-300 hover:text-teal-200"/);
        }
    });

    it('el nombre de empresa del screener amplía su zona con el pseudo-elemento (mismo destino que el ticker)', () => {
        const s = src('app/(root)/screener/page.tsx');
        expect(s).toMatch(/text-gray-300 before:absolute before:-inset-3\.5/);
    });

    it('los enlaces de gastadores del flujo de /temas amplían su zona con el pseudo-elemento', () => {
        expect(src('app/(root)/temas/_components/ThemeFlow.tsx')).toMatch(/text-teal-300 before:absolute before:-inset-3\.5/);
        // El cuello de /temas ya no usa halo: caja atómica de 44 px (#6063), ver el caso de abajo.
    });

    it('los tickers de exposición del flujo de /temas son chips reales de 44 px, SIN pseudo-expansión (Auditoría 18-nov: el halo -inset-x-1.5 solapaba 5,33 px entre tickers seguidos)', () => {
        const s = src('app/(root)/temas/_components/ThemeFlow.tsx');
        // Mismo patrón que HoldingsLines de la propia página: caja real
        // min-h-11 min-w-11, separador fuera del enlace, nada que solapar.
        const chips = s.match(/className="inline-flex min-h-11 min-w-11 items-center justify-center font-semibold text-teal-300 hover:text-teal-200"/g) ?? [];
        expect(chips).toHaveLength(2);
        // Ni la clase antigua sin expandir ni NINGÚN inset horizontal en este archivo.
        expect(s).not.toContain('className="font-semibold text-teal-300 hover:text-teal-200"');
        expect(s).not.toContain('-inset-x-1.5');
        expect(s).not.toContain('before:inset-x-0');
    });

    it('el enlace SEDI del feed insider (24 px medidos en prod, 29-nov) va a 44×44 reales', () => {
        // El aviso canadiense solo se pinta en móvil (span md:hidden): caja real
        // 44×44 inline-flex, sin pseudo-expansión (24 px de texto + inset daba ~30 px).
        const s = src('components/insider/InsiderFeed.tsx');
        expect(s).toContain('className="inline-flex min-h-11 min-w-11 items-center justify-center underline hover:text-teal-300"');
        expect(s).not.toContain('-inset-x-1.5');
    });

    it('los cobradores del flujo de /temas amplían su zona con el pseudo-elemento (20 px medidos en prod, 18-nov)', () => {
        const s = src('app/(root)/temas/_components/ThemeFlow.tsx');
        expect(s).toMatch(/relative text-sm font-semibold text-teal-300 before:absolute before:-inset-3\.5/);
        expect(s).not.toContain('className="text-sm font-semibold text-teal-300 hover:text-teal-200"');
    });

    it('cada evidencia de valoración enlaza a su fuente con la fila entera a 44 px', () => {
        const s = src('components/research/ValuationSummaryGrid.tsx');
        expect(s).toContain('className="-mx-1 flex min-h-11 w-full items-center rounded px-1 underline"');
        // El caso sin URL de fuente mantiene el mismo ritmo de fila (no interactivo).
        expect(s).toContain('className="flex min-h-11 items-center"');
        // Nada de pseudo-expansión en esta lista densa: solaparía la fila vecina.
        expect(s).not.toContain('underline before:-inset');
    });

    it('el botón «Actualizar estado» del aviso de IA va a 44×44 reales en móvil (32 px medidos en prod, 29-nov)', () => {
        const s = src('components/ai/AiAvailabilityNotice.tsx');
        expect(s).toContain('inline-flex min-h-11 min-w-11 items-center underline underline-offset-2');
        expect(s).toContain('sm:min-h-9');
    });

    it('el enlace de cuello de botella de /temas es una caja atómica de 44 px, sin halo (#6063: el halo solo cubría el primer fragmento si partía)', () => {
        const s = src('app/(root)/temas/page.tsx');
        expect(s).toContain('className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href="/cuellos"');
    });

    it('los enlaces de navegación de /settings son 44×44 también con etiquetas cortas («IA» medía 39,7 px de ancho, 29-nov)', () => {
        const s = src('components/settings/SettingsNav.tsx');
        // Estructura, no cadena literal: el rediseño (#6289) cambió borde, fondo y
        // padding de las anclas, pero la zona táctil 44×44 sigue siendo el contrato.
        // Los enlaces son next/link: la clase base vive en un template literal.
        // La clase del enlace es el template que lleva la caja 44x44; hay
        // otros template literals antes (icono desplegable, contenedor).
        const linkClass = [...s.matchAll(/className=\{`([^`]+)`\}/g)].map((m) => m[1]).find((c) => c.includes('min-h-11') && c.includes('min-w-11')) ?? '';
        expect(linkClass.length).toBeGreaterThan(0);
        const tokens = linkClass.split(/\s+/);
        for (const token of ['flex', 'min-h-11', 'min-w-11', 'items-center']) {
            expect(tokens, `enlace de navegación sin ${token}`).toContain(token);
        }
    });

    it('el ticker del screener es 44×44 reales también en anchura (35-43 px medidos en prod, 29-nov)', () => {
        // min-h-[44px] ya estaba; la auditoría rechaza altura sin anchura.
        const s = src('app/(root)/screener/page.tsx');
        expect(s).toMatch(/className="inline-flex min-h-\[44px\] min-w-\[44px\] items-center justify-center[^"]*text-teal-300 hover:text-teal-200"/);
        expect(s).not.toMatch(/className="inline-flex min-h-\[44px\] items-center[^"]*text-teal-300/);
    });

    it('el enlace «política de privacidad» de Ajustes es una caja atómica de 44 px, sin pseudo', () => {
        // Auditoría 375px (30-nov-2026, prod): el inline partía en dos
        // líneas (43,63x14 y 81,69x14) y el ::before -inset-4 solo cubría
        // el primer fragmento. Caja inline-flex min-h-11 atómica, sin pseudo.
        const s = src('components/settings/LlmSettingsForm.tsx');
        // El color pasó a tokens del tema (text-accent-ink); el contrato
        // táctil es la caja atómica inline-flex min-h-11 sin pseudo.
        expect(s).toMatch(/className="inline-flex min-h-11 items-center [^"]*underline underline-offset-4[^"]*" href="\/privacidad"/);
    });

    it('los tickers de las vistas de movers del screener amplían su zona con el pseudo-elemento -inset-3.5 (16 px medidos en prod, 3-dic-2026)', () => {
        // Auditoría 375px (3-dic-2026, prod /screener?vista=subidas y
        // ?vista=bajadas): tickers (FWRD, BE, AEHR, SMMT, MTZ, AGEN, PRGS,
        // VLGEA, RBRK, CNR, ITIC, AMN) a 16 px de alto (texto 12 px de la
        // tabla text-xs), bajo el mínimo WCAG 2.5.8. Paso de fila ~40 px
        // (py-3 + texto): patrón documentado antes:-inset-3.5 (44 px
        // efectivos sin tocar el layout), mismo de DiscoverMarketBlock.
        // Solape vertical 2 px por lado con la fila vecina (mismo tipo de
        // enlace; gana la posterior en DOM), como en las listas de /discover.
        // Vecinos no interactivos (nombre, precio, badges de contexto).
        const s = src('components/market/MoversTable.tsx');
        expect(s).toContain(`className="relative font-semibold text-teal-300 hover:text-teal-200 before:absolute before:-inset-3.5 before:content-['']"`);
    });

    it('el ticker del calendario de dividendos cruza el mínimo WCAG de 24 px de ancho (17 px medidos en prod, 3-dic-2026)', () => {
        // Auditoría 375px (3-dic-2026, prod /calendar/dividendos): los tickers
        // de 2 letras (ZM, GM, XP) medían 17x44 px — min-h-11 sin suelo de
        // ancho. elementFromPoint a ±4 px horizontal del enlace caía en el LI
        // o el DIV vecino (zona muerta no interactiva). Mismo síntoma y mismo
        // arreglo que los tickers 13F de la watchlist: -mx-1.5 px-1.5 suma
        // 12 px de zona táctil dentro del gap-x-3 (12 px) sin mover el texto
        // (29 px efectivos >= 24 px WCAG 2.5.8). El alto ya era 44 px.
        const s = src('components/calendar/DividendCalendarEvents.tsx');
        expect(s).toContain('className="inline-flex min-h-11 items-center -mx-1.5 px-1.5 font-mono font-semibold text-teal-300 hover:text-teal-200 sm:min-h-0"');
        expect(s).not.toContain('className="inline-flex min-h-11 items-center font-mono font-semibold text-teal-300 hover:text-teal-200 sm:min-h-0"');
    });

    it('los enlaces del consentimiento de «Pedir acceso» son cajas atómicas de 44 px, como los del alta', () => {
        // Auditoría 375px (3-dic-2026, prod /precios): «Términos de uso»
        // 105,95x19 y «Política de privacidad» 136x19 dentro del label del
        // checkbox; elementFromPoint a +-2 px vertical caía en el span del
        // label (marca/desmarca el consentimiento en vez de abrir el
        // documento), por debajo del mínimo WCAG 2.5.8 de 24 px. SignUpForm
        // ya tenía el arreglo (inline-flex min-h-11, caja atómica); el
        // formulario de «Pedir acceso» se quedó sin él al divergir los dos
        // bloques de consentimiento.
        const s = src('components/forms/AccessRequestForm.tsx');
        // El destino va por authHref (retorno tras auth) y abre en pestaña
        // nueva; el contrato táctil es la caja atómica de 44 px.
        expect(s).toContain('className="text-teal-300 underline underline-offset-4 hover:text-teal-200 inline-flex min-h-11 items-center" href={authHref(\'/terminos\')}');
        expect(s).toContain('className="text-teal-300 underline underline-offset-4 hover:text-teal-200 inline-flex min-h-11 items-center" href={authHref(\'/privacidad\')}');
    });

    it('el enlace «Ver resultados simulados de la IA» de paper-trading es una caja atómica de 44 px, sin pseudo', () => {
        // Auditoría 375px (30-nov-2026, prod): el enlace partía en dos
        // líneas (fragmentos 22,86x16 y 205,08x16) y el ::before solo
        // cubría el primer fragmento: la segunda línea respondía en 16 px.
        // Solución: caja inline-flex min-h-11 atómica (no fragmenta), sin
        // pseudo-elemento. Geometría hit-testeada en
        // e2e/paper-trading-ai-link-hitarea.spec.ts.
        const s = src('app/(root)/paper-trading/page.tsx');
        expect(s).toContain('href="/propicks?tab=paper" className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200"');
    });

});
