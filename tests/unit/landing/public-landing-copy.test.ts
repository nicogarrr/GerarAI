import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/landing.json';
import es from '@/lib/i18n/messages/es/landing.json';

/** Valores del inglés en el orden de claves del castellano (como el compacto). */
function valuesInOrder(reference: unknown, translated: unknown): (string | null)[] {
    if (typeof reference === 'string') return [typeof translated === 'string' ? translated : null];
    const record = reference as Record<string, unknown>;
    const translatedRecord = (translated ?? {}) as Record<string, unknown>;
    return Object.entries(record).flatMap(([key, value]) => valuesInOrder(value, translatedRecord[key]));
}

describe('copy de acceso de la landing', () => {
    it('sitúa la elección de nivel en el perfil y no promete un paso que no tiene el alta', () => {
        expect(es.whatsNew.features.levels.body).toContain('tu perfil');
        expect(en.whatsNew.features.levels.body).toContain('your profile');
        expect(es.whatsNew.features.levels.body).not.toMatch(/al crear|durante el registro/i);
        expect(en.whatsNew.features.levels.body).not.toMatch(/create your account|sign[ -]?up/i);
    });

    it('el CTA de alta abierta no promete tesis, precio ni aprobación', () => {
        expect(es.hero.ctaStart).toBe('Crear mi cuenta');
        expect(en.hero.ctaStart).toBe('Create my account');
        for (const cta of [es.hero.ctaStart, en.hero.ctaStart]) {
            expect(cta).not.toMatch(/tesis|thesis|precio|price|invitación|invite|aprobación|approval/i);
        }
    });

    it('la nota de acceso declara la aprobación real sin condiciones inventadas', () => {
        // QA 15-dic-2026: la portada debe decir lo mismo que /sign-up (alta
        // manual por tandas, sin plazo). Lo que sigue prohibido es prometer
        // condiciones no verificadas (precio, invitación, cobro).
        // La nota vive en hero.accessNote (misma declaración, extendida con
        // «cuando tu cuenta esté lista. Sin tarjeta.»).
        expect(es.hero.accessNote).toBe('El alta se aprueba manualmente, por tandas y sin plazo garantizado: te avisamos por email cuando tu cuenta esté lista. Sin tarjeta.');
        expect(en.hero.accessNote).toBe('Accounts are approved manually, in batches and with no guaranteed timeframe: we email you when your account is ready. No card required.');
        for (const note of [es.hero.accessNote, en.hero.accessNote]) {
            expect(note).not.toMatch(/precio|price|cobro|charge|invitación|invite-only/i);
        }
    });

    it('el hero dice en el primer pantallazo que no es bróker ni asesoramiento', () => {
        expect(es.hero.notBroker).toMatch(/No es un bróker ni asesoramiento financiero/);
        expect(es.hero.notBroker).toMatch(/no ejecuta órdenes/);
        expect(en.hero.notBroker).toMatch(/Not a broker and not financial advice/);
        expect(en.hero.notBroker).toMatch(/places no orders/);
        // Y se pinta bajo el CTA del hero, no solo en el pie.
        const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        const cta = landing.indexOf("t('landing.hero.ctaMethodology')");
        const line = landing.indexOf("t('landing.hero.notBroker')");
        const mockup = landing.indexOf('<LandingMockup />');
        expect(cta).toBeGreaterThan(-1);
        expect(line).toBeGreaterThan(cta);
        expect(line).toBeLessThan(mockup);
        expect(landing).not.toContain('landing-tour-title');
        expect(es.hero.accessNote).toMatch(/cuenta esté lista/);
        expect(en.hero.accessNote).toMatch(/account is ready/);
    });

    it('precios sin cobro en beta: app final no open source, sin planes ni cifras', () => {
        // /precios responde la beta gratuita (agent-tools: «Free beta»):
        // decisión del dueño (15-dic-2026): no cobrar durante la beta y
        // la app final tampoco será open source; sin planes ni
        // importes.
        expect(es.precios.beta.eyebrow).toBe('Beta gratuita');
        expect(en.precios.beta.eyebrow).toBe('Free beta');
        for (const beta of [es.precios.beta, en.precios.beta]) {
            expect(JSON.stringify(beta)).not.toMatch(/€|9,99|19,99|Núcleo|Core plan|Pro plan/);
        }
        expect(es.precios.beta.noChargeBody).toMatch(/no cobraremos por usar la beta/);
        expect(es.precios.beta.noChargeBody).toMatch(/app final tampoco será open source/);
        expect(es.precios.beta.noChargeBody).not.toMatch(/tampoco cobraremos|será open source\./);
        expect(en.precios.beta.noChargeBody).toMatch(/will not charge for using the beta/);
        expect(en.precios.beta.noChargeBody).toMatch(/final app launches it will not be open source either/);
        expect(en.precios.beta.noChargeBody).not.toMatch(/will not charge either/);
    });

    it('el inglés compacto conserva el CTA y la nota (paridad)', () => {
        const compact = JSON.parse(readFileSync('lib/i18n/messages/en.compact.json', 'utf8')) as Record<string, (string | null)[]>;
        expect(compact.landing).toEqual(valuesInOrder(es, en));
        expect(compact.landing).toContain('Create my account');
        expect(compact.landing).toContain('Accounts are approved manually, in batches and with no guaranteed timeframe: we email you when your account is ready. No card required.');
    });

    it('principiante: sin códigos crudos ni jerga sin explicar en portada y ejemplo', () => {
        // Auditoría principiante/móvil/públicas 15-dic-2026: la portada
        // pintaba «SIN_DATOS» y la ficha de ejemplo repetía el concepto
        // XBRL crudo en cada tarjeta; las tarjetas de producto soltaban
        // FIFO/DCA/13F/screeners sin explicarlos.
        expect(es.demoExample.noDataTag).toBe('Sin datos');
        expect(en.demoExample.noDataTag).toBe('No data');
        const features = JSON.stringify(es.product.features);
        expect(features).not.toMatch(/FIFO|13F|Screeners|insiders/);
        expect(es.product.features.plan.body).toMatch(/cada mes \(eso es el DCA\)/);
        expect(es.demoExample.dcfNote).not.toMatch(/WACC|FCF_n/);
        const ejemplo = readFileSync('app/(public)/ejemplo/page.tsx', 'utf8');
        expect(ejemplo).toContain('landing.demoExample.conceptDetails');
        expect(ejemplo).toContain('<details');
        expect(ejemplo).not.toContain('text-[11px]');
    });

    it('novedades: comunidad, cartera pública, niveles, Cerebro, API/MCP/CLI y demo, sin jerga interna', () => {
        const esNew = JSON.stringify(es.whatsNew);
        const enNew = JSON.stringify(en.whatsNew);
        // Comunidad de tesis: privada o pública, adopción, copia, social.
        expect(es.whatsNew.features.community.body).toMatch(/privada o pública/);
        expect(es.whatsNew.features.community.body).toMatch(/Adopta tesis/);
        expect(es.whatsNew.features.community.body).toMatch(/copia propia, comenta, marca «me gusta» y sigue/);
        expect(en.whatsNew.features.community.body).toMatch(/private or public/);
        // Cartera pública opt-in: solo pesos, nunca importes, apagada por defecto.
        expect(es.whatsNew.features.publicPortfolio.body).toMatch(/solo el peso/);
        expect(es.whatsNew.features.publicPortfolio.body).toMatch(/nunca los importes/);
        expect(es.whatsNew.features.publicPortfolio.body).toMatch(/desactivada por defecto/);
        // Niveles y letra.
        expect(es.whatsNew.features.levels.body).toMatch(/Simple, Intermedio o Experto/);
        expect(es.whatsNew.features.levels.body).toMatch(/tamaño de letra/);
        // Cerebro con fuentes y dominio; el proveedor de IA es detalle de
        // metodología/privacidad, no argumento de portada (retest 2026-12-15:
        // «Cerebro usa Gemini como proveedor» y los «todavía no» sobraban).
        expect(es.whatsNew.features.brain.title).toMatch(/Cerebro con fuentes/);
        expect(esNew).toMatch(/gerarai\.es/);
        expect(en.whatsNew.features.brain.title).toMatch(/Brain with sources/);
        // Claves propias opcionales: OpenRouter 1 clic + fuentes personales.
        expect(es.whatsNew.features.brain.body).toMatch(/conecta OpenRouter con un clic/);
        expect(es.whatsNew.features.brain.body).toMatch(/claves de fuentes de datos/);
        expect(en.whatsNew.features.brain.body).toMatch(/connect OpenRouter in one click/);
        expect(en.whatsNew.features.brain.body).toMatch(/data-source keys/);
        for (const copy of [esNew, JSON.stringify(es.product.features)]) {
            expect(copy).not.toMatch(/Gemini|todavía|aún no/);
        }
        for (const copy of [enNew, JSON.stringify(en.product.features)]) {
            expect(copy).not.toMatch(/Gemini|\byet\b/);
        }
        // API/MCP/CLI: 39 herramientas (registro MCP) y CLI desde el repositorio.
        expect(es.whatsNew.features.developers.body).toMatch(/39 herramientas/);
        expect(es.whatsNew.features.developers.body).toMatch(/se instala desde el repositorio/);
        expect(en.whatsNew.features.developers.body).toMatch(/39 tools/);
        expect(en.whatsNew.features.developers.body).toMatch(/installs from the repository/);
        // Demo pública enlazada desde el hero y desde novedades.
        expect(es.hero.ctaDemo).toBe('Ver la demo pública');
        expect(en.hero.ctaDemo).toBe('See the public demo');
        const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        expect(landing).toContain('id="landing-whats-new"');
        expect(landing).toContain("href: '/developers'");
        // La demo en el idioma de la portada: en español /ejemplo, no la
        // versión inglesa /demo (auditoría 2026-12-16).
        expect(landing).toContain('href: demoPath');
        expect(landing).toContain('href={demoPath}');
        expect(landing).not.toContain('href="/demo"');
        expect(landing).not.toContain("href: '/demo'");
        // Alertas: dentro de la app, sin prometer canal externo ni email.
        expect(es.product.features.alerts.body).toMatch(/dentro de la app/);
        expect(es.product.features.alerts.body).not.toMatch(/por email/);
        expect(en.product.features.alerts.body).toMatch(/inside the app/);
        // La página /en dice lo mismo.
        const enPage = readFileSync('app/(public)/en/page.tsx', 'utf8');
        expect(enPage).toContain('39 tools');
        expect(enPage).toContain('installs from the repository');
        expect(enPage).not.toContain('Gemini');
        expect(enPage).not.toContain('yet');
    });

    it('rampa principiante/50 años: dos caminos y selector Simple/letra antes del login', () => {
        // Auditoría principiante 5,7 / 50 años 5,4: Simple y la letra
        // llegaban tras el login y API/MCP/CLI competían con empezar.
        expect(es.hero.paths.beginner.title).toBe('Nunca he invertido');
        expect(es.hero.paths.investor.title).toBe('Ya invierto');
        expect(en.hero.paths.beginner.title).toBe('I have never invested');
        expect(en.hero.paths.investor.title).toBe('I already invest');
        expect(es.hero.paths.beginner.body).toMatch(/ejemplo guiado y sin cuenta/);
        // Primer pantallazo sin jerga de desarrollador ni de comunidad.
        const hero = [es.hero.kicker, es.hero.titlePre, es.hero.titleHighlight, es.hero.subtitle].join(' ');
        expect(hero).not.toMatch(/API|MCP|CLI|comunidad/i);
        const heroEn = [en.hero.kicker, en.hero.titlePre, en.hero.titleHighlight, en.hero.subtitle].join(' ');
        expect(heroEn).not.toMatch(/API|MCP|CLI|community/i);
        // Tesis definida en su primera mención, en el subtítulo.
        expect(es.hero.subtitle).toMatch(/tu tesis: tu idea de por qué una empresa puede ir bien o mal/);
        expect(en.hero.subtitle).toMatch(/your thesis: your idea of why a company may do well or badly/);
        // DCA definido en su primera mención de la portada.
        expect(es.product.features.plan.body).toMatch(/misma cantidad cada mes \(eso es el DCA\)/);
        expect(en.product.features.plan.body).toMatch(/same amount every month \(that is DCA\)/);
        // El selector público se pinta en portada (antes del mockup) y
        // al principio del ejemplo, y el camino principiante va al
        // ejemplo guiado.
        const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        expect(landing).toContain('<PublicReadingPrefs');
        expect(landing.indexOf('<PublicReadingPrefs')).toBeLessThan(landing.indexOf('<LandingMockup />'));
        expect(landing).not.toContain('href="/ejemplo"');
        expect(landing).toContain("t('landing.hero.paths.beginner.title')");
        const ejemplo = readFileSync('app/(public)/ejemplo/page.tsx', 'utf8');
        expect(ejemplo).toContain('<PublicReadingPrefs');
        expect(ejemplo.indexOf('<PublicReadingPrefs')).toBeLessThan(ejemplo.indexOf('landing.demoExample.figuresTitle'));
        // La herencia a la cuenta está cableada en el layout de la app.
        const layout = readFileSync('app/(root)/layout.tsx', 'utf8');
        expect(layout).toContain('inheritedReadingPrefs');
        expect(layout).toContain('<InheritReadingPrefs');
    });

    it('paridad landing/README: finanzas personales, demo MSFT, beta y sin canales apagados', () => {
        // Finanzas personales (gastos/ahorro/Sankey) en la tarjeta de Plan,
        // sin tarjeta nueva; la demo de novedades nombra MSFT/SEC.
        expect(es.product.features.plan.title).toMatch(/finanzas personales/);
        expect(es.product.features.plan.body).toMatch(/gastos y tu ahorro/);
        expect(es.product.features.plan.body).toMatch(/Sankey/);
        expect(en.product.features.plan.body).toMatch(/expenses and savings/);
        expect(en.product.features.plan.body).toMatch(/Sankey/);
        expect(es.whatsNew.features.demo.body).toMatch(/Microsoft \(MSFT\).*SEC/);
        expect(en.whatsNew.features.demo.body).toMatch(/Microsoft \(MSFT\).*SEC/);
        // Transparencia: la inferencia desde datos reales se rotula; no se
        // promete «sin datos» en lugar de una estimación declarada.
        expect(es.product.transparency.body).toMatch(/inferida desde datos reales/);
        expect(es.product.transparency.body).not.toMatch(/en lugar de rellenarlo/);
        expect(en.product.transparency.body).toMatch(/inferred from real data/);
        // Planes previstos sin canal externo apagado (email/Telegram) y sin
        // «biblioteca pública»: las tesis públicas son para miembros.
        const precios = JSON.stringify(es.precios) + JSON.stringify(en.precios);
        expect(precios).not.toMatch(/Telegram|por email|Email and/);
        expect(es.precios.free.features.f2).toMatch(/de la comunidad/);
        // README es/en cuentan lo mismo: finanzas, demo MSFT, beta sin
        // cobro, app final no open source y CLI fuera de npm.
        const readme = readFileSync('README.md', 'utf8');
        const readmeEn = readFileSync('README.en.md', 'utf8');
        for (const doc of [readme, readmeEn]) {
            expect(doc).toMatch(/Sankey/);
            expect(doc).toMatch(/MSFT/);
            expect(doc).toMatch(/39/);
            expect(doc).not.toMatch(/sin humo|sin inventarse/i);
        }
        expect(readme).toMatch(/no cobraremos durante la beta/);
        expect(readme).toMatch(/tampoco será open source/);
        expect(readme).toMatch(/no promete gratuidad eterna/);
        expect(readmeEn).toMatch(/will not charge during the beta/);
        expect(readmeEn).toMatch(/will not be open source either/);
        expect(readmeEn).toMatch(/does not promise free access forever/);
        // Nada tras flag apagada se vende como destacado en el README en.
        expect(readmeEn).not.toMatch(/behind flags that ship off/);
    });
});
