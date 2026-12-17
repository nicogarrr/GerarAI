import { describe, expect, it } from 'vitest';
import researchEs from '@/lib/i18n/messages/es/research.json';
import {
  MODULES,
  TABS,
  asView,
  canonicalViewUrl,
  legacyResearchRedirect,
  moduleHref,
  subrouteRedirect,
  tabHref,
  tabOfView,
  viewAnchor,
} from '@/lib/research/research-views';

describe('TABS: una fila de tres pestañas', () => {
    it('son las tres acordadas, en orden, cada una con su módulo de entrada', () => {
        expect(TABS.map((t) => t.key)).toEqual(['resumen', 'valoracion', 'fuentes']);
        // Los nombres visibles viven en el diccionario (research.tabs.*, los pinta
        // CompanyNavigation via TAB_LABEL_KEYS): aquí se fijan esos valores.
        expect(TABS.map((t) => researchEs.tabs[t.key])).toEqual(['Resumen', 'Valoración y finanzas', 'Datos y fuentes']);
        expect(TABS.map((t) => t.entry)).toEqual(['overview', 'valuation', 'documents']);
    });
    it('todo módulo cuelga de una pestaña existente y las entradas no llevan ancla', () => {
        const tabKeys = new Set(TABS.map((t) => t.key));
        for (const m of MODULES) expect(tabKeys.has(m.tab), `${m.key} en pestaña desconocida ${m.tab}`).toBe(true);
        for (const t of TABS) {
            const entry = MODULES.find((m) => m.key === t.entry);
            expect(entry, `entrada ${t.entry} existe`).toBeDefined();
            expect('anchor' in entry!, `entrada ${t.entry} sin ancla`).toBe(false);
            expect(entry!.tab, `entrada ${t.entry} cuelga de ${t.key}`).toBe(t.key);
        }
    });
});

describe('asView', () => {
    it('las claves de pestaña abren su módulo de entrada', () => {
        expect(asView('resumen')).toBe('overview');
        expect(asView('valoracion')).toBe('valuation');
        expect(asView('fuentes')).toBe('documents');
    });
    it('las tres pestañas retiradas (tesis/finanzas/seguimiento) abren la pestaña que contiene su módulo', () => {
        expect(asView('tesis')).toBe('overview');
        expect(asView('finanzas')).toBe('valuation');
        expect(asView('seguimiento')).toBe('documents');
    });
    it('las claves de módulo abren la entrada de su pestaña', () => {
        expect(asView('thesis')).toBe('overview');
        expect(asView('moat')).toBe('overview');
        expect(asView('capital')).toBe('valuation');
        expect(asView('terminal')).toBe('valuation');
        expect(asView('noticias')).toBe('documents');
        expect(asView('holders')).toBe('documents');
        expect(asView('chat')).toBe('documents');
    });
    it('los grupos históricos siguen abriendo su módulo', () => {
        expect(asView('numeros')).toBe('valuation');
        expect(asView('mas')).toBe('documents');
        expect(asView('entender')).toBe('overview');
        expect(asView('valorar')).toBe('valuation');
        expect(asView('seguir')).toBe('documents');
        expect(asView('financieros')).toBe('valuation');
        expect(asView('modelo')).toBe('valuation');
        expect(asView('evidencia')).toBe('documents');
    });
    it('basura o ausente -> overview', () => {
        expect(asView(undefined)).toBe('overview');
        expect(asView('')).toBe('overview');
        expect(asView('__proto__')).toBe('overview');
        expect(asView('constructor')).toBe('overview');
    });
});

describe('tabHref / moduleHref / viewAnchor / tabOfView', () => {
    it('la pestaña Resumen es la ficha desnuda; el resto, ?view=', () => {
        expect(tabHref('AAPL', 'resumen')).toBe('/research/AAPL');
        expect(tabHref('BRK/B', 'valoracion')).toBe('/research/BRK%2FB?view=valoracion');
    });
    it('el módulo apunta a su pestaña, con ancla si es sección', () => {
        const thesis = MODULES.find((m) => m.key === 'thesis')!;
        const moat = MODULES.find((m) => m.key === 'moat')!;
        const capital = MODULES.find((m) => m.key === 'capital')!;
        const overview = MODULES.find((m) => m.key === 'overview')!;
        expect(moduleHref('AAPL', thesis)).toBe('/research/AAPL#tesis-actual');
        expect(moduleHref('AAPL', moat)).toBe('/research/AAPL#foso');
        expect(moduleHref('AAPL', capital)).toBe('/research/AAPL?view=valoracion#dilucion');
        expect(moduleHref('AAPL', overview)).toBe('/research/AAPL');
    });
    it('viewAnchor y tabOfView reflejan el mapa', () => {
        expect(viewAnchor('moat')).toBe('foso');
        expect(viewAnchor('thesis')).toBe('tesis-actual');
        expect(viewAnchor('valoracion')).toBeUndefined();
        expect(tabOfView('moat')).toBe('resumen');
        expect(tabOfView('documents')).toBe('fuentes');
    });
});

describe('canonicalViewUrl: una URL por contenido', () => {
    it('sin parámetro o clave de pestaña ya es canónica', () => {
        expect(canonicalViewUrl('AAPL', undefined)).toBeNull();
        expect(canonicalViewUrl('AAPL', 'valoracion')).toBeNull();
    });
    it('las claves de módulo redirigen a su pestaña con ancla', () => {
        expect(canonicalViewUrl('AAPL', 'moat')).toBe('/research/AAPL#foso');
        expect(canonicalViewUrl('AAPL', 'thesis')).toBe('/research/AAPL#tesis-actual');
        expect(canonicalViewUrl('AAPL', 'overview')).toBe('/research/AAPL');
        expect(canonicalViewUrl('AAPL', 'noticias')).toBe('/research/AAPL?view=fuentes#noticias');
    });
    it('las tres pestañas retiradas redirigen a su pestaña nueva', () => {
        expect(canonicalViewUrl('AAPL', 'tesis')).toBe('/research/AAPL#tesis-actual');
        expect(canonicalViewUrl('AAPL', 'finanzas')).toBe('/research/AAPL?view=valoracion#financieros');
        expect(canonicalViewUrl('AAPL', 'seguimiento')).toBe('/research/AAPL?view=fuentes#cambios');
    });
    it('los grupos históricos redirigen a su pestaña', () => {
        expect(canonicalViewUrl('AAPL', 'numeros')).toBe('/research/AAPL?view=valoracion#financieros');
        expect(canonicalViewUrl('AAPL', 'mas')).toBe('/research/AAPL?view=fuentes#cambios');
        expect(canonicalViewUrl('AAPL', 'valorar')).toBe('/research/AAPL?view=valoracion#modelo');
    });
    it('claves desconocidas no redirigen: caen en la vista general', () => {
        expect(canonicalViewUrl('AAPL', 'no-existe')).toBeNull();
        expect(canonicalViewUrl('AAPL', '__proto__')).toBeNull();
    });
});

describe('subrouteRedirect', () => {
    it('las subrutas históricas llevan a su sección', () => {
        expect(subrouteRedirect('AAPL', 'financial-terminal')).toBe('/research/AAPL?view=valoracion#terminal');
        expect(subrouteRedirect('AAPL', 'share-capital')).toBe('/research/AAPL?view=valoracion#dilucion');
        expect(subrouteRedirect('AAPL', 'driver-assumptions')).toBe('/research/AAPL?view=valoracion#supuestos');
        expect(subrouteRedirect('AAPL', 'management-credibility')).toBe('/research/AAPL?view=fuentes#directiva');
        expect(subrouteRedirect('AAPL', 'decision-lessons')).toBe('/research/AAPL?view=fuentes#lecciones');
        expect(subrouteRedirect('AAPL', 'news')).toBeNull();
    });
});


describe('legacy research middleware routes', () => {
    it.each(['assistant', 'news', 'sources'])('never redirects the static %s route', (route) => {
        expect(legacyResearchRedirect(`/research/${route}`, '?view=thesis')).toBeNull();
        expect(legacyResearchRedirect(`/research/${route}/share-capital`, '?view=terminal')).toBeNull();
    });
    it.each([
        ['tesis', '/research/AAPL?pagina=2&section=tesis-actual'],
        ['finanzas', '/research/AAPL?view=valoracion&pagina=2&section=financieros'],
        ['seguimiento', '/research/AAPL?view=fuentes&pagina=2&section=cambios'],
        ['chat', '/research/AAPL?view=fuentes&pagina=2&section=chat'],
    ])('redirects %s to its section and keeps other query controls', (view, target) => {
        expect(legacyResearchRedirect('/research/AAPL', `?view=${view}&pagina=2`)).toBe(target);
    });
    it('continues redirecting a company legacy view', () => {
        expect(legacyResearchRedirect('/research/AAPL', '?view=thesis')).toBe('/research/AAPL?section=tesis-actual');
    });
});

describe('legacyResearchRedirect con URL mal codificada', () => {
  it('no lanza con un % mal formado (el middleware daría 500)', () => {
    expect(() => legacyResearchRedirect('/research/%E0', '?view=thesis')).not.toThrow();
    expect(legacyResearchRedirect('/research/%E0', '?view=thesis')).toBeNull();
    expect(legacyResearchRedirect('/research/%E0/share-capital', '')).toBeNull();
  });
});

describe('legacyResearchRedirect con clase de acción con barra', () => {
  it('BRK/B sin codificar redirige a la ficha canónica BRK.B', () => {
    expect(legacyResearchRedirect('/research/BRK/B', '')).toBe('/research/BRK.B');
    expect(legacyResearchRedirect('/research/BRK/B', '?view=valoracion')).toBe('/research/BRK.B?view=valoracion');
    expect(legacyResearchRedirect('/research/bf/a', '')).toBe('/research/BF.A');
  });
  it('una subruta de módulo no se confunde con clase', () => {
    expect(legacyResearchRedirect('/research/AAPL/tesis', '')).not.toBe('/research/AAPL.TESIS');
  });
});
