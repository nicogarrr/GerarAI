/**
 * Lote 30 de cobertura frontend: lib/env (validacion zod en import-time).
 * Cada caso importa el modulo fresco con su propio process.env.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { withoutEmptyEnv } from '@/lib/env';

const savedEnv = { ...process.env };
const SECRET = 's'.repeat(48);

function setCleanEnv(extra: Record<string, string | undefined>) {
    for (const k of Object.keys(process.env)) delete process.env[k];
    (process.env as Record<string, string | undefined>).NODE_ENV = 'test';
    Object.assign(process.env, Object.fromEntries(
        Object.entries(extra).filter(([, v]) => v !== undefined)));
}

async function importFreshEnv() {
    vi.resetModules();
    return import('@/lib/env');
}

beforeEach(() => vi.resetModules());
afterEach(() => {
    for (const k of Object.keys(process.env)) delete process.env[k];
    Object.assign(process.env, savedEnv);
    vi.resetModules();
});

describe('withoutEmptyEnv: declarada pero vacia = no configurada', () => {
    it('filtra "" y undefined, conserva valores reales', () => {
        expect(withoutEmptyEnv({ A: '', B: undefined, C: 'x', D: '0' } as unknown as NodeJS.ProcessEnv))
            .toEqual({ C: 'x', D: '0' });
    });
});

describe('lib/env: la casa arranca solo con variables coherentes', () => {
    it('defaults declarados: Finnhub y el modelo LLM tienen su valor sin configurar nada', async () => {
        setCleanEnv({});
        const { env } = await importFreshEnv();
        expect(env.NODE_ENV).toBe('test');
        expect(env.FINNHUB_BASE_URL).toBe('https://finnhub.io/api/v1');
        expect(env.OPENCODE_GO_MODEL).toBe('deepseek-v4.1-flash');
        expect(env.RESEARCH_AUTH_REQUIRED).toBe('true');
        expect(env.BETTER_AUTH_SECRET).toBe('development-only-cavaai-auth-secret-32-chars');
    });
    it('runtime: un valor invalido (secreto corto) aborta el arranque nombrando la variable', async () => {
        setCleanEnv({ BETTER_AUTH_SECRET: 'corto' });
        await expect(importFreshEnv()).rejects.toThrow(/validación de variables de entorno[\s\S]*BETTER_AUTH_SECRET/);
    });
    it('produccion: el secreto de desarrollo por defecto NO puede arrancar en prod', async () => {
        setCleanEnv({ NODE_ENV: 'production', RESEARCH_AUTH_SECRET: SECRET });
        await expect(importFreshEnv()).rejects.toThrow(/valores por defecto inseguros/);
    });
    it('produccion: RESEARCH_AUTH_REQUIRED=true exige RESEARCH_AUTH_SECRET', async () => {
        setCleanEnv({ NODE_ENV: 'production', BETTER_AUTH_SECRET: SECRET });
        await expect(importFreshEnv()).rejects.toThrow(/RESEARCH_AUTH_SECRET es obligatorio/);
        // Con ambos secretos sanos, prod arranca.
        setCleanEnv({ NODE_ENV: 'production', BETTER_AUTH_SECRET: SECRET, RESEARCH_AUTH_SECRET: SECRET });
        const { env } = await importFreshEnv();
        expect(env.NODE_ENV).toBe('production');
    });
    it('build time (NEXT_PHASE): no exige el esquema completo', async () => {
        setCleanEnv({ NEXT_PHASE: 'phase-production-build' });
        const { env } = await importFreshEnv();
        expect(env.NODE_ENV).toBe('test');
    });
    it('build time con valor invalido: avisa por consola y AUN ASI lanza (contrato actual)', async () => {
        // Pin del comportamiento vigente: el catch de build hace warn y
        // re-parsea el mismo origen con el mismo esquema, asi que el aviso
        // «continua el build» es hoy codigo muerto: el build aborta igual.
        setCleanEnv({ NEXT_PHASE: 'phase-production-build', FINNHUB_BASE_URL: 'no-es-url' });
        const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
        await expect(importFreshEnv()).rejects.toThrow();
        expect(warnSpy).toHaveBeenCalledWith(
            expect.stringContaining('faltan durante el build'), expect.any(String));
        warnSpy.mockRestore();
    });
});
