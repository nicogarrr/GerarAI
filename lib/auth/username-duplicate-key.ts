import { APIError } from 'better-auth';

/**
 * Carrera de unicidad del username (fase 3): el plugin comprueba antes de
 * escribir, pero dos altas o cambios simultáneos con el mismo nombre pasan
 * ambos el chequeo y chocan en el índice único sparse de Mongo
 * (user_username_unique). Ese duplicate-key (11000) llegaba como 500
 * genérico; aquí se traduce al mismo contrato del plugin
 * (400 USERNAME_IS_ALREADY_TAKEN), así el que pierde la carrera ve el mismo
 * mensaje que si hubiera llegado segundo. No corrompe: gana uno.
 */

/** Mensaje idéntico al del plugin (error-codes de better-auth 1.7). */
export const USERNAME_TAKEN_MESSAGE = 'Username is already taken. Please try another.';
export const USERNAME_TAKEN_CODE = 'USERNAME_IS_ALREADY_TAKEN';

type MongoishError = {
    code?: unknown;
    keyPattern?: unknown;
    message?: unknown;
} | null | undefined;

/** Solo true si el duplicate-key es del índice del username: un 11000 de
 * otro índice (email, etc.) NO se reinterpreta. */
export function isUsernameDuplicateKey(error: unknown): boolean {
    const e = error as MongoishError;
    if (!e || e.code !== 11000) return false;
    const keyPattern = e.keyPattern;
    if (keyPattern !== null && typeof keyPattern === 'object' && 'username' in (keyPattern as Record<string, unknown>)) {
        return true;
    }
    return typeof e.message === 'string' && e.message.includes('user_username_unique');
}

/** Convierte el duplicate-key del username en el contrato del plugin; el
 * resto de errores pasa intacto (misma referencia). */
export function asUsernameTaken(error: unknown): unknown {
    if (isUsernameDuplicateKey(error)) {
        return new APIError(400, { code: USERNAME_TAKEN_CODE, message: USERNAME_TAKEN_MESSAGE });
    }
    return error;
}

type MaybeAsyncMethod = ((...args: never[]) => Promise<unknown>) | undefined;
type AdapterLike = Record<string, unknown> & { create?: MaybeAsyncMethod; update?: MaybeAsyncMethod };
type AdapterFactoryLike<T> = (options: never) => T;

/** Envuelve la factoría del adaptador: create/update relanzan el
 * duplicate-key del username como USERNAME_IS_ALREADY_TAKEN. Solo se tocan
 * create y update (las escrituras simples); el resto pasa por referencia. */
export function withUsernameDuplicateKey<T>(factory: AdapterFactoryLike<T>): AdapterFactoryLike<T> {
    return ((options: never) => {
        const adapter = factory(options) as AdapterLike;
        for (const method of ['create', 'update'] as const) {
            const original = adapter[method];
            if (typeof original !== 'function') continue;
            adapter[method] = (async (...args: unknown[]) => {
                try {
                    return await (original as (...a: unknown[]) => Promise<unknown>)(...args);
                } catch (error) {
                    throw asUsernameTaken(error);
                }
            }) as MaybeAsyncMethod;
        }
        return adapter as T;
    }) as AdapterFactoryLike<T>;
}
