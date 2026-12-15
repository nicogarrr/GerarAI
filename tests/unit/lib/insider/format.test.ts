// @vitest-environment node
import { describe, expect, it } from 'vitest';
import {
    INSIDER_FORMAT_KEY_LITERALS, insiderCodeLabel, insiderName, insiderRole, isInstitutionalInsiderName, issuerDisplayName,
    signalLabel, signalTooltip, sideLabel,
} from '@/lib/insider/format';

describe('insiderName', () => {
    it('pasa «APELLIDO NOMBRE» de la SEC a «Apellido Nombre»', () => {
        expect(insiderName('SMITH JOHN')).toBe('Smith John');
    });
    it('respeta separadores / y guion', () => {
        expect(insiderName('GARCÍA/LÓPEZ ANA-MARÍA')).toBe('García/López Ana-María');
    });
    it('mayúscula tras apóstrofo: O\'BRIEN -> O\'Brien', () => {
        expect(insiderName("O'BRIEN DEIRDRE")).toBe("O'Brien Deirdre");
        expect(insiderName('D’ANGELO MARK')).toBe('D’Angelo Mark');
    });
    it('no toca un nombre que ya viene en minúsculas/mezcla', () => {
        expect(insiderName('John Smith')).toBe('John Smith');
        expect(insiderName('McDonald')).toBe('McDonald');
    });
    it('vacío o ausente: guion', () => {
        expect(insiderName('')).toBe('—');
        expect(insiderName(null)).toBe('—');
        expect(insiderName('   ')).toBe('—');
    });
});

describe('issuerDisplayName: ticker con nombre de empresa', () => {
    it('nombre SEC en mayúsculas pasa a «Nombre Empresa»', () => {
        expect(issuerDisplayName('NVDA', 'NVIDIA CORP')).toBe('Nvidia Corp');
        expect(issuerDisplayName('ASTS', 'AST SpaceMobile, Inc.')).toBe('AST SpaceMobile, Inc.');
    });
    it('vacío, ausente o igual al ticker: null, no se repite', () => {
        expect(issuerDisplayName('NVDA', null)).toBeNull();
        expect(issuerDisplayName('NVDA', '  ')).toBeNull();
        expect(issuerDisplayName('NVDA', 'nvda')).toBeNull();
    });
});

describe('insiderRole: presidencia del consejo', () => {
    it('traduce Executive Chair/Chairman y Chair', () => {
        expect(insiderRole('Officer, Director', 'Executive Chair')).toContain('Presidente ejecutivo');
        expect(insiderRole('Director', 'Executive Chairman')).toContain('Presidente ejecutivo');
        expect(insiderRole('Director', 'Chairman')).toContain('Presidente del consejo');
    });
    it('Vice Chair se queda como el original (no se rebaja ni inventa)', () => {
        expect(insiderRole('Officer', 'Vice Chair')).toContain('Vice Chair');
    });
});

describe('insiderRole', () => {
    it('traduce siglas seguras', () => {
        expect(insiderRole('officer', 'CEO')).toBe('CEO');
        expect(insiderRole('officer', 'CFO')).toBe('CFO');
        expect(insiderRole('officer', 'Chief Financial Officer')).toBe('CFO');
    });
    it('compone cargos múltiples en orden de aparición', () => {
        expect(insiderRole('officer', 'President and CEO')).toBe('Presidente y CEO');
    });
    it('NO traduce siglas ambiguas (CRO puede ser riesgos o ingresos): se muestra cruda', () => {
        expect(insiderRole('officer', 'CRO')).toBe('CRO');
    });
    it('un título con resto sin mapear se muestra original: nunca rebaja el cargo', () => {
        expect(insiderRole('officer', 'Vice President, Global Sales')).toBe('Vice President, Global Sales');
        expect(insiderRole('officer', 'Assistant Secretary')).toBe('Assistant Secretary');
    });
    it('Senior/Executive VP no disparan también Vicepresidente suelto', () => {
        expect(insiderRole('officer', 'Senior Vice President')).toBe('Vicepresidente senior');
        expect(insiderRole('officer', 'Executive Vice President')).toBe('Vicepresidente ejecutivo');
    });
    it('rol director y 10% owner', () => {
        expect(insiderRole('director', null)).toBe('Director');
        expect(insiderRole('10% owner', null)).toBe('Accionista 10 %');
    });
    it('combinación de cargos y roles se une con ·', () => {
        expect(insiderRole('officer, director', 'CEO')).toBe('CEO · Director');
    });
    it('multiple insiders y desconocido', () => {
        expect(insiderRole('multiple insiders', null)).toBe('Varios insiders');
        expect(insiderRole(null, null)).toBe('Insider');
        expect(insiderRole('officer', null)).toBe('Directivo');
    });
});

describe('sideLabel / insiderCodeLabel', () => {
    it('compra/venta y guion', () => {
        expect(sideLabel('compra')).toBe('Compra');
        expect(sideLabel('venta')).toBe('Venta');
        expect(sideLabel('otro')).toBe('—');
    });
    it('con traductor usa las claves i18n (EN: Buy/Sell)', () => {
        const en = ((path: string) =>
            path === 'insider.feed.sideBuyLabel' ? 'Buy' : path === 'insider.feed.sideSellLabel' ? 'Sell' : path) as never;
        expect(sideLabel('compra', en)).toBe('Buy');
        expect(sideLabel('venta', en)).toBe('Sell');
        expect(sideLabel('otro', en)).toBe('—');
        expect(insiderCodeLabel('P', en)).toBe('Buy');
        expect(insiderCodeLabel('S', en)).toBe('Sell');
    });
    it('códigos no P/S con traductor salen de las claves i18n (ES y EN)', () => {
        const es = ((path: string, vars?: Record<string, string>) =>
            path === 'insider.feed.codeLabels.A'
                ? 'Concesión'
                : path === 'insider.feed.codeUnknown'
                  ? `Código ${vars?.code}`
                  : path) as never;
        const en = ((path: string, vars?: Record<string, string>) =>
            path === 'insider.feed.codeLabels.A'
                ? 'Grant or award'
                : path === 'insider.feed.codeLabels.M'
                  ? 'Option exercise'
                  : path === 'insider.feed.codeUnknown'
                    ? `Code ${vars?.code}`
                    : path) as never;
        expect(insiderCodeLabel('A', es)).toBe('Concesión');
        expect(insiderCodeLabel('a', en)).toBe('Grant or award');
        expect(insiderCodeLabel('M', en)).toBe('Option exercise');
        expect(insiderCodeLabel('Z', en)).toBe('insider.feed.codeLabels.Z');
        expect(insiderCodeLabel('Q', es)).toBe('Código Q');
        expect(insiderCodeLabel('', en)).toBe('—');
    });
    it('P y S se tratan como compra/venta; el resto se traduce; desconocido se muestra crudo', () => {
        expect(insiderCodeLabel('P')).toBe('Compra');
        expect(insiderCodeLabel('S')).toBe('Venta');
        expect(insiderCodeLabel('M')).toBe('Ejercicio de opción');
        expect(insiderCodeLabel('f')).toBe('Retención fiscal'); // case-insensitive
        expect(insiderCodeLabel('Z')).toBe('Fideicomiso de voto');
        expect(insiderCodeLabel('L')).toBe('Adquisición menor');
        expect(insiderCodeLabel('V')).toBe('Declaración anticipada voluntaria');
        expect(insiderCodeLabel('F;P')).toBe('Retención fiscal · Compra');
        expect(insiderCodeLabel('P/RP')).toBe('Compra · Código RP');
        expect(insiderCodeLabel('')).toBe('—');
        expect(insiderCodeLabel(null)).toBe('—');
    });
});

describe('isInstitutionalInsiderName', () => {
    it('detecta entidades (Inc, LLC, fondos...) que no son insiders personales', () => {
        expect(isInstitutionalInsiderName('Berkshire Hathaway Inc')).toBe(true);
        expect(isInstitutionalInsiderName('Vanguard Group')).toBe(true);
        expect(isInstitutionalInsiderName('John Smith')).toBe(false);
        expect(isInstitutionalInsiderName(null)).toBe(false);
    });
});

describe('signalLabel / signalTooltip', () => {
    it('etiquetas conocidas y clave desconocida mostrada cruda (nunca inventada)', () => {
        expect(signalLabel('cluster_buy')).toBe('Cluster de compra');
        expect(signalLabel('nueva_clave_backend')).toBe('nueva_clave_backend');
        expect(signalLabel('')).toBe('—');
    });
    it('tooltip con el umbral real; clave desconocida sin tooltip', () => {
        expect(signalTooltip('big_buy')).toBe('Una compra supera 1 M$');
        expect(signalTooltip('nueva_clave_backend')).toBeUndefined();
        expect(signalTooltip(null)).toBeUndefined();
    });
});

describe('insiderRole: cargos compuestos observados en móvil', () => {
    it('traduce el título completo sin perder relaciones gubernamentales', () => {
        expect(insiderRole('Officer', 'SVP, GC and Government Affairs')).toBe('Vicepresidente senior y Asesor jurídico general y Relaciones gubernamentales');
        expect(insiderRole('Officer', 'Officer')).toBe('Directivo');
    });
    it('no inventa la expansión de CLO ni de divisiones desconocidas', () => {
        expect(insiderRole('Officer, Director', 'CFO and CLO')).toBe('CFO and CLO · Director');
        expect(insiderRole('Officer', 'SVP, Government Affairs Europe')).toBe('SVP, Government Affairs Europe');
    });
});

describe('diccionarios de formato insider', () => {
    it('todas las claves consumidas por objeto existen y no están vacías en es y en', async () => {
        const es = (await import('@/lib/i18n/messages/es/insider.json')).default;
        const en = (await import('@/lib/i18n/messages/en/insider.json')).default;
        for (const key of INSIDER_FORMAT_KEY_LITERALS) {
            const path = key.replace(/^insider\./, '').split('.');
            let esNode: unknown = es;
            let enNode: unknown = en;
            for (const part of path) {
                esNode = (esNode as Record<string, unknown>)[part];
                enNode = (enNode as Record<string, unknown>)[part];
            }
            expect(typeof esNode, `es ${key}`).toBe('string');
            expect(typeof enNode, `en ${key}`).toBe('string');
            expect((esNode as string).length, `es ${key}`).toBeGreaterThan(0);
            expect((enNode as string).length, `en ${key}`).toBeGreaterThan(0);
        }
    });
});

describe('textos pegados sin espacios (auditoría insider)', () => {
    it('separa la puntuación pegada en nombres sin tocar apellidos compuestos', () => {
        expect(insiderName('SMITH,JOHN')).toBe('Smith, John');
        expect(insiderName('McDonald')).toBe('McDonald');
        expect(insiderName('DeSantis')).toBe('DeSantis');
    });
    it('reconoce cargos pegados y los traduce', () => {
        expect(insiderRole('officer', 'ChiefExecutiveOfficer')).toBe('CEO');
        expect(insiderRole('officer', 'SeniorVicePresident')).toBe('Vicepresidente senior');
        expect(insiderRole('officer', 'EVP&ChiefFinancialOfficer')).toContain('CFO');
    });
});
