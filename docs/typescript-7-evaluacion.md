# Evaluación de TypeScript 7 — incompatible hoy, no hacer el bump

Fecha: 2026-12-14. Base evaluada: `main` en `04647ba7d7d2a791969364048c60577f211247ea`.
Versión actual en `package.json`: `typescript: ^5.9.3`.
Última versión publicada en npm al evaluar: `typescript@7.0.2` (`latest`).

## Veredicto

**No subir a TypeScript 7 todavía.** Hay tres bloqueos independientes, cada uno
suficiente por sí solo. Esta PR es solo el registro de la evaluación: **no**
contiene el bump de `package.json` ni de `package-lock.json`, y no debe
fusionarse ningún bump a TS 7 hasta que desaparezcan los bloqueos de abajo.

## Bloqueos verificados

### 1. Peer dependency de `eslint-config-next` (última versión)

`eslint-config-next@16.5.1` (la instalada y también la última en npm) declara:

```json
"peerDependencies": { "eslint": ">=9.0.0", "typescript": ">=4.8.4 <6.1.0" }
```

TS 7.0.2 queda fuera del rango: `npm install` fallaría con conflicto de peers
(o exigiría `--legacy-peer-deps`, inaceptable). El repo usa además
`eslint-config-next/typescript` en `eslint.config.mjs`, es decir, el parser de
TypeScript de ESLint, que es justo la parte atada a la API clásica.

### 2. Peer dependency de `openapi-typescript` (última versión)

`openapi-typescript@7.13.0` (la instalada y también la última en npm) declara
`"typescript": "^5.x"`. El script `generate:openapi` depende de esta herramienta
para generar `lib/research/openapi.generated.ts`.

### 3. La API JS clásica de `typescript` desaparece en TS 7

En TS 7.0.2 el export raíz del paquete es solo `./lib/version.cjs`. Verificado
instalando `typescript@7.0.2` en un directorio aislado:

```text
$ tsc --version
Version 7.0.2
$ node -e "import('typescript').then(m => console.log(Object.keys(m.default || m)))"
exports: [ 'version', 'versionMajorMinor' ]
```

La API programática queda relegada a subrutas `typescript/unstable/*`
(`unstable/ast`, `unstable/sync`, `unstable/async`, …) y ya no hay binario
`tsserver` (solo `tsc`).

Esto rompe directamente `scripts/typecheck.mjs` (el script `npm run typecheck`),
que importa la API clásica y usa, entre otros: `ts.sys.readFile`,
`ts.createSourceFile`, `ts.isExternalModule`, `ts.isModuleDeclaration`,
`ts.NodeFlags.GlobalAugmentation`, `ts.forEachChild`, `ts.readConfigFile`,
`ts.parseJsonConfigFileContent`, `ts.formatDiagnosticsWithColorAndContext` y
`ts.createProgram`. Con TS 7 todos esos símbolos serían `undefined`.

## Lo que sí sería compatible

- El binario `tsc` sigue existiendo y `bin/tsc` sigue siendo un lanzador JS,
  así que invocaciones tipo `node node_modules/typescript/bin/tsc -p
  tsconfig.tests.json --noEmit` (script `typecheck:tests`) no se rompen por la
  forma de invocación.
- `engines` de TS 7: `node >=16.20.0`; el entorno usa Node 24.
- `next@16.5.1`, `vitest@5.0.5`, `vite@8.4.2` y `@playwright/test@1.65.2` no
  declaran peer dependency sobre `typescript`.
- `tsconfig.json` / `tsconfig.tests.json` usan opciones estándar
  (`moduleResolution: bundler`, `jsx: react-jsx`, `strict`, paths `@/*`); nada
  en la configuración es, en principio, un bloqueo propio.

## Alcance de las pruebas de esta evaluación

No se ejecutó `npm install` ni la suite del repo con TS 7: la instalación ya
está bloqueada por los conflictos de peer dependencies de los puntos 1 y 2, y
el punto 3 demuestra que `npm run typecheck` se rompería aunque se forzara la
instalación. Forzar con `--legacy-peer-deps` solo enmascararía los tres
bloqueos. La evidencia de arriba es de registro npm (peer ranges de las
versiones exactas instaladas y de las últimas publicadas) más la sonda aislada
de la API de `typescript@7.0.2`.

## Criterios para reevaluar

Reabrir el bump cuando se cumplan **todos**:

1. `eslint-config-next` (o su parser) declare peer de `typescript` que incluya
   la 7.x.
2. `openapi-typescript` declare peer que incluya la 7.x, o se sustituya la
   generación de tipos OpenAPI por otra herramienta compatible.
3. `scripts/typecheck.mjs` se reescriba sobre la API `typescript/unstable/*`
   (cuando deje de ser inestable) o se mantenga una copia alias de TS 5.x solo
   para las herramientas que consumen la API clásica, con `tsc` 7 para el
   chequeo de tipos.

Y entonces, antes de fusionar el bump, ejecutar como mínimo:

```bash
npm install
npm run typecheck
npm run typecheck:tests
npm run lint
npm run test:unit
npm run build
npm run generate:openapi   # y comprobar que no hay diff inesperado
```

Hasta entonces, quedarse en `typescript: ^5.9.3`.
