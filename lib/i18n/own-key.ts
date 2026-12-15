/** Solo claves propias del mapa: una clave heredada de Object ('toString',
 * 'constructor', '__proto__'...) no es una etiqueta: debe caer al fallback en
 * vez de llegar al traductor como valor que no es cadena (TypeError en
 * translate.ts lookup, que exige `path.split`). */
export function ownKey<T>(map: Record<string, T>, key: string): T | undefined {
    return Object.hasOwn(map, key) ? map[key] : undefined;
}
