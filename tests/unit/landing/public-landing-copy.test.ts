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
    it('describe los niveles en el perfil y ofrece el ajuste en el ejemplo, no como paso de alta', () => {
        expect(readFileSync('README.md', 'utf8')).toMatch(/Niveles de experiencia.*ajustables desde el perfil/);
        expect(readFileSync('README.en.md', 'utf8')).toMatch(/experience levels.*adjustable in your profile/);
        expect(readFileSync('app/(public)/ejemplo/page.tsx', 'utf8')).toContain('<PublicReadingPrefs');
        expect(readFileSync('app/(auth)/sign-up/page.tsx', 'utf8')).not.toContain('PublicReadingPrefs');
    });

    it('el CTA de alta abierta no promete tesis, precio ni aprobación', () => {
        expect(es.hero.ctaStart).toBe('Crear mi cuenta');
        expect(en.hero.ctaStart).toBe('Create my account');
        for (const cta of [es.hero.ctaStart, en.hero.ctaStart]) {
            expect(cta).not.toMatch(/tesis|thesis|precio|price|invitación|invite|aprobación|approval/i);
        }
    });

    it('la nota de acceso visible declara la aprobación real sin precios inventados', () => {
        expect(readFileSync('components/landing/PublicLanding.tsx', 'utf8')).toContain("t('landing.hero.productAccessNote')");
        for (const note of [es.hero.productAccessNote, en.hero.productAccessNote]) {
            expect(note).not.toMatch(/precio|price|cobro|charge|invitación|invite-only/i);
        }
    });

    it('la portada conserva la información legal sin convertirla en un bloque del hero', () => {
        expect(es.hero.productDisclaimer).toMatch(/no es un bróker.*no ejecuta órdenes.*asesoramiento financiero.*ni promete rentabilidad/);
        expect(en.hero.productDisclaimer).toMatch(/not a broker.*places no orders.*no financial advice.*promise of returns/);
        expect(es.hero.productAccessNote).toMatch(/manual, sin plazo garantizado y no requiere tarjeta/);
        expect(en.hero.productAccessNote).toMatch(/manually, with no guaranteed timeframe. No card required/);
    });

    it('precios sin cobro en beta: app final no open source, sin planes ni cifras', () => {
        // /precios responde la beta gratuita (agent-tools: «Free beta»):
        // decisión del dueño (15-dic-2026): no cobrar durante la beta y
        // la app final tampoco será open source; sin planes ni
        // importes.
        expect(es.precios.beta.h1).toBe('Beta gratuita');
        expect(en.precios.beta.h1).toBe('Free beta');
        for (const beta of [es.precios.beta, en.precios.beta]) {
            expect(JSON.stringify(beta)).not.toMatch(/€|9,99|19,99|Núcleo|Core plan|Pro plan/);
        }
        expect(es.precios.beta.noChargeBody).toMatch(/no cobraremos por usar la beta/);
        expect(es.precios.beta.noChargeBody).toMatch(/app final tampoco será open source/);
        expect(es.precios.beta.noChargeBody).not.toMatch(/tampoco cobraremos|(?<!tampoco )será open source\./);
        expect(en.precios.beta.noChargeBody).toMatch(/will not charge for using the beta/);
        expect(en.precios.beta.noChargeBody).toMatch(/final app launches it will not be open source either/);
        expect(en.precios.beta.noChargeBody).not.toMatch(/will not charge either/);
    });

    it('el inglés compacto conserva el CTA y la nota (paridad)', () => {
        const compact = JSON.parse(readFileSync('lib/i18n/messages/en.compact.json', 'utf8')) as Record<string, (string | null)[]>;
        expect(compact.landing).toEqual(valuesInOrder(es, en));
        expect(compact.landing).toContain('Create my account');
        expect(compact.landing).toContain(en.hero.productAccessNote);
    });

    it('principiante: sin códigos crudos ni jerga sin explicar en portada y ejemplo', () => {
        // Auditoría principiante/móvil/públicas 15-dic-2026: la portada
        // pintaba «SIN_DATOS» y la ficha de ejemplo repetía el concepto
        // XBRL crudo en cada tarjeta; las tarjetas de producto soltaban
        // FIFO/DCA/13F/screeners sin explicarlos.
        expect(es.demoExample.noDataTag).toBe('Sin datos');
        expect(en.demoExample.noDataTag).toBe('No data');
        const activeHero = [es.hero.productTitle, es.hero.productSubtitle, es.hero.productDemo].join(' ');
        expect(activeHero).not.toMatch(/SIN_DATOS|FIFO|13F|Screeners|insiders/);
        expect(es.demoExample.dcfNote).not.toMatch(/WACC|FCF_n/);
        const ejemplo = readFileSync('app/(public)/ejemplo/page.tsx', 'utf8');
        expect(ejemplo).toContain('landing.demoExample.conceptDetails');
        expect(ejemplo).toContain('<details');
        expect(ejemplo).not.toContain('text-[11px]');
    });

    it('explica las funciones en la portada inglesa y la comunidad en su página propia', () => {
        const enPage = readFileSync('app/(public)/en/page.tsx', 'utf8');
        expect(enPage).toMatch(/private or public.*Adopt other authors.*copy, comment, like and follow/);
        expect(enPage).toMatch(/only if you turn it on.*only position weights, never amounts/);
        expect(enPage).toMatch(/Simple, Intermediate or Expert.*adjust the text size/);
        expect(enPage).toMatch(/Optionally connect OpenRouter in one click.*data-source keys/);
        expect(enPage).toMatch(/39 tools depending on your permissions.*installs from the repository/);
        expect(enPage).toMatch(/alerts inside the app/);
        expect(enPage).not.toMatch(/Gemini|\byet\b/);
        expect(es.communityPage.howPublishBody).toMatch(/privada.*pública/);
        expect(es.communityPage.howAdoptBody).toMatch(/biblioteca/);
        expect(es.communityPage.howDebateBody).toMatch(/coment/i);
        expect(readFileSync('README.md', 'utf8')).toMatch(/cartera pública es opt-in.*solo pesos.*nunca importes/);
    });

    it('el ajuste de lectura sigue disponible en el ejemplo sin cuenta y se hereda', () => {
        const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
        expect(landing).not.toContain('PublicReadingPrefs');
        expect(landing).not.toContain('landing.whatsNew.features.levels');
        const ejemplo = readFileSync('app/(public)/ejemplo/page.tsx', 'utf8');
        expect(ejemplo).toContain('<PublicReadingPrefs');
        expect(ejemplo.indexOf('<PublicReadingPrefs')).toBeLessThan(ejemplo.indexOf('landing.demoExample.figuresTitle'));
        // La herencia a la cuenta sigue cableada en el layout de la app.
        const layout = readFileSync('app/(root)/layout.tsx', 'utf8');
        expect(layout).toContain('inheritedReadingPrefs');
        expect(layout).toContain('<InheritReadingPrefs');
    });

    it('paridad landing/README: finanzas personales, demo MSFT, beta y sin canales apagados', () => {
        const enPage = readFileSync('app/(public)/en/page.tsx', 'utf8');
        expect(enPage).toMatch(/expenses and savings.*Sankey/);
        const demo = readFileSync('app/(public)/demo/page.tsx', 'utf8');
        expect(demo).toMatch(/Microsoft.*MSFT/);
        expect(demo).toMatch(/SEC filings/);
        expect(es.metodologia.layers.evidenceText).toMatch(/fuente primaria.*con su fecha.*no disponible/);
        expect(en.metodologia.layers.evidenceText).toMatch(/primary source.*date.*unavailable/);
        // Planes previstos sin canal externo apagado (email/Telegram) y sin
        // «biblioteca pública»: las tesis públicas son para miembros.
        const precios = JSON.stringify(es.precios.beta) + JSON.stringify(en.precios.beta);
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
