// Resolución SOLO para el arnés de guards (node --test): la app compila con
// bundler (tsconfig sin allowImportingTsExtensions), así que alias '@/...' y
// relativos sin extensión no los tocamos en el código de producto; los
// resuelve este hook cuando un guard importa el módulo real.
export async function resolve(specifier, context, nextResolve) {
    if (specifier.startsWith('@/')) {
        return nextResolve(new URL(`../${specifier.slice(2)}.ts`, import.meta.url).href, context);
    }
    try {
        return await nextResolve(specifier, context);
    } catch (error) {
        if (error?.code === 'ERR_MODULE_NOT_FOUND' && specifier.startsWith('.') && !/\.[a-z]+$/.test(specifier)) {
            return nextResolve(`${specifier}.ts`, context);
        }
        throw error;
    }
}
