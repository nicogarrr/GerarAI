# THIRD_PARTY_NOTICES.md — GerarAI

Inventario de licencias de las dependencias de terceros de GerarAI.

- **Proyecto:** GerarAI — Research OS de inversión personal (Next.js + FastAPI).
- **Licencia del proyecto:** GNU Affero General Public License v3.0 (AGPL-3.0), ver `LICENSE`.
- **Código fuente:** <https://github.com/nicogarrr/GerarAI>
- **Servicio desplegado:** <https://gerarai.duckdns.org> (Oracle Cloud, `docker-compose.prod.yml`).
- **Generado:** 2026-12-07, a partir de `main` en `26820ba`.
- **Fuentes de datos:** `package-lock.json` (lockfileVersion 3) y `data-engine/uv.lock`.

> **Estado de este inventario:** parcial pero verificado contra los lockfiles.
> La parte JavaScript/TypeScript tiene licencia leída del `package-lock.json` para
> 760 de 819 paquetes únicos (nombre@versión). La parte Python tiene **versiones** leídas de `uv.lock`
> (278 paquetes), pero `uv.lock` **no incluye el campo de licencia**: esas licencias
> quedan marcadas como pendientes y deben completarse con `pip-licenses`
> (ver «Cómo regenerar este fichero»). No se ha inventado ninguna licencia:
> todo lo que no pudo leerse de un metadato real aparece como pendiente.

## 1. Obligación AGPL del servicio desplegado

GerarAI es AGPL-3.0. El artículo 13 de la AGPL-3.0 («Remote Network
Interaction») obliga a que quien use una versión modificada de este programa
a través de una red de ordenadores ofrezca a los usuarios la posibilidad de
recibir el código fuente correspondiente (Corresponding Source) del servicio
que están usando.

Por eso:

- El código fuente del servicio desplegado en <https://gerarai.duckdns.org> es
  <https://github.com/nicogarrr/GerarAI> (rama `main`).
- El pie de las páginas públicas de la app enlaza al repositorio
  («Código fuente», `app/(public)/layout.tsx`).
- Este fichero documenta las licencias de las dependencias que el servicio
  incorpora, para que quien reciba el código fuente pueda cumplir a su vez
  con las obligaciones de esas licencias (atribución, avisos, copyleft).

## 2. Cómo regenerar este fichero

No editar las tablas a mano: regenerar desde los lockfiles y revisar el diff.

### JavaScript / TypeScript (frontend, raíz del repo)

```sh
# Desde la raíz del repo, con las dependencias instaladas:
npx license-checker --production --json --out /tmp/licenses-prod.json
npx license-checker --json --out /tmp/licenses-all.json   # incluye devDependencies
```

`license-checker` lee la licencia de cada paquete instalado (campo `license`
de su `package.json`) y es la fuente que debe sustituir a los paquetes
marcados abajo como «sin campo license en el lockfile». El `package-lock.json`
ya incluye el campo `license` de la mayoría de paquetes, pero no de todos.

### Python (data-engine)

```sh
# Con el entorno del data-engine activo (uv):
uv pip install pip-licenses          # solo herramienta, no es dependencia del proyecto
pip-licenses --format=markdown --output-file=THIRD_PARTY_NOTICES-python.md
pip-licenses --format=json --output-file=/tmp/licenses-python.json
```

`uv.lock` fija nombre y versión de cada paquete, pero **no guarda su licencia**;
`pip-licenses` la lee del metadato instalado de cada paquete y es la única
fuente válida para completar la sección 4. Hasta que se regenere con
`pip-licenses`, las licencias Python de este fichero quedan como pendientes.

## 3. Frontend — dependencias npm

Lockfile: `package-lock.json` (lockfileVersion 3), 819 paquetes únicos nombre@versión
(828 entradas en el lockfile; 9 son la misma versión instalada en varias rutas).
(directas + transitivas). Licencia leída del campo `license` del lockfile:
760 con licencia, 59 sin ese campo.

### 3.1 Dependencias directas (runtime)

| Paquete | Versión resuelta | Licencia (lockfile) |
|---|---|---|
| `@radix-ui/react-avatar` | 1.3.1 | MIT |
| `@radix-ui/react-dialog` | 1.3.1 | MIT |
| `@radix-ui/react-dropdown-menu` | 2.2.1 | MIT |
| `@radix-ui/react-label` | 2.1.17 | MIT |
| `@radix-ui/react-popover` | 1.3.1 | MIT |
| `@radix-ui/react-select` | 2.4.1 | MIT |
| `@radix-ui/react-slider` | 1.6.1 | MIT |
| `@radix-ui/react-slot` | 1.5.0 | MIT |
| `@radix-ui/react-tabs` | 1.2.1 | MIT |
| `@radix-ui/react-tooltip` | 1.4.1 | MIT |
| `better-auth` | 1.7.28 | MIT |
| `class-variance-authority` | 0.7.1 | Apache-2.0 |
| `clsx` | 2.1.1 | MIT |
| `cmdk` | 1.1.1 | MIT |
| `lightweight-charts` | 5.3.0 | Apache-2.0 |
| `lucide-react` | 1.82.0 | ISC |
| `mongoose` | 9.13.1 | MIT |
| `next` | 16.4.6 | MIT |
| `nodemailer` | 10.6.1 | MIT-0 |
| `pdfkit` | 0.21.0 | MIT |
| `qrcode.react` | 4.2.0 | ISC |
| `react` | 19.3.1 | **pendiente** — sin campo `license` en el lockfile |
| `react-dom` | 19.3.1 | **pendiente** — sin campo `license` en el lockfile |
| `react-hook-form` | 7.92.0 | MIT |
| `react-markdown` | 10.1.0 | MIT |
| `react-select-country-list` | 2.2.4 | MIT |
| `recharts` | 3.11.1 | MIT |
| `remark-gfm` | 4.0.1 | MIT |
| `sonner` | 2.0.8 | MIT |
| `tailwind-merge` | 3.7.1 | MIT |
| `zod` | 4.6.7 | MIT |

### 3.2 Dependencias directas (desarrollo)

| Paquete | Versión resuelta | Licencia (lockfile) |
|---|---|---|
| `@axe-core/playwright` | 4.14.1 | MPL-2.0 |
| `@playwright/test` | 1.65.1 | Apache-2.0 |
| `@tailwindcss/postcss` | 4.3.5 | MIT |
| `@testing-library/dom` | 10.4.2 | **pendiente** — sin campo `license` en el lockfile |
| `@testing-library/jest-dom` | 7.0.1 | MIT |
| `@testing-library/react` | 16.3.3 | **pendiente** — sin campo `license` en el lockfile |
| `@types/node` | 26.6.11 | MIT |
| `@types/nodemailer` | 8.0.2 | MIT |
| `@types/pdfkit` | 0.17.7 | **pendiente** — sin campo `license` en el lockfile |
| `@types/react` | 19.3.3 | MIT |
| `@types/react-dom` | 19.3.0 | MIT |
| `@types/react-select-country-list` | 2.2.3 | MIT |
| `@vitest/coverage-v8` | 5.1.2 | MIT |
| `axe-core` | 4.14.1 | MPL-2.0 |
| `dotenv` | 18.0.10 | BSD-2-Clause |
| `eslint` | 10.15.0 | MIT |
| `eslint-config-next` | 16.4.6 | MIT |
| `fast-check` | 4.11.0 | MIT |
| `jsdom` | 31.0.1 | MIT |
| `mongodb-memory-server` | 11.4.0 | MIT |
| `openapi-typescript` | 7.13.0 | MIT |
| `tailwindcss` | 4.3.5 | MIT |
| `tw-animate-css` | 1.4.0 | MIT |
| `typescript` | 5.9.3 | Apache-2.0 |
| `vite` | 8.4.0 | MIT |
| `vitest` | 5.1.2 | MIT |

### 3.3 Resumen transitivo por licencia

| Licencia | Nº de paquetes |
|---|---:|
| MIT | 628 |
| SIN LICENCIA EN EL LOCKFILE | 59 |
| Apache-2.0 | 51 |
| ISC | 29 |
| MPL-2.0 | 14 |
| LGPL-3.0-or-later | 10 |
| BSD-2-Clause | 10 |
| Apache-2.0 AND LGPL-3.0-or-later | 3 |
| BlueOak-1.0.0 | 3 |
| BSD-3-Clause | 3 |
| 0BSD | 2 |
| Apache-2.0 AND LGPL-3.0-or-later AND MIT | 1 |
| Python-2.0 | 1 |
| CC-BY-4.0 | 1 |
| CC0-1.0 | 1 |
| MIT-0 | 1 |
| (MIT OR CC0-1.0) | 1 |
| MIT AND ISC | 1 |

### 3.4 Listado transitivo completo, agrupado por licencia

Versiones resueltas en `package-lock.json`. Los paquetes sin licencia en el
lockfile están en el último grupo y deben verificarse con `license-checker`.

#### MIT (628)

`@alloc/quick-lru@5.2.0`, `@babel/code-frame@7.29.7`, `@babel/compat-data@7.29.7`, `@babel/core@7.29.7`, `@babel/generator@7.29.8`, `@babel/helper-compilation-targets@7.29.7`, `@babel/helper-globals@7.29.7`, `@babel/helper-module-imports@7.29.7`, `@babel/helper-module-transforms@7.29.7`, `@babel/helper-string-parser@7.29.7`, `@babel/helper-validator-identifier@7.29.7`, `@babel/helper-validator-option@7.29.7`, `@babel/helpers@7.29.10`, `@babel/parser@7.29.9`, `@babel/template@7.29.7`, `@babel/traverse@7.29.10`, `@babel/types@7.29.8`, `@better-auth/core@1.7.28`, `@better-auth/drizzle-adapter@1.7.28`, `@better-auth/kysely-adapter@1.7.28`, `@better-auth/memory-adapter@1.7.28`, `@better-auth/mongo-adapter@1.7.28`, `@better-auth/prisma-adapter@1.7.28`, `@better-auth/telemetry@1.7.28`, `@better-auth/utils@0.5.1`, `@better-fetch/fetch@1.3.3`, `@cacheable/memory@2.2.0`, `@cacheable/utils@2.5.0`, `@emnapi/core@1.10.0`, `@emnapi/core@1.11.3`, `@emnapi/runtime@1.10.0`, `@emnapi/runtime@1.11.3`, `@emnapi/wasi-threads@1.2.1`, `@emnapi/wasi-threads@1.2.3`, `@eslint-community/eslint-utils@4.9.1`, `@eslint-community/regexpp@4.12.2`, `@floating-ui/core@1.8.0`, `@floating-ui/dom@1.8.0`, `@floating-ui/react-dom@2.1.9`, `@floating-ui/utils@0.2.12`, `@img/colour@1.1.0`, `@jridgewell/gen-mapping@0.3.13`, `@jridgewell/remapping@2.3.5`, `@jridgewell/resolve-uri@3.1.2`, `@jridgewell/trace-mapping@0.3.31`, `@keyv/bigmap@1.3.1`, `@keyv/serialize@1.1.1`, `@mongodb-js/saslprep@1.5.4`, `@napi-rs/wasm-runtime@1.2.2`, `@napi-rs/wasm-runtime@1.2.6`, `@next/env@16.4.6`, `@next/eslint-plugin-next@16.4.6`, `@next/swc-darwin-arm64@16.4.6`, `@next/swc-darwin-x64@16.4.6`, `@next/swc-linux-arm64-gnu@16.4.6`, `@next/swc-linux-arm64-musl@16.4.6`, `@next/swc-linux-x64-gnu@16.4.6`, `@next/swc-linux-x64-musl@16.4.6`, `@next/swc-win32-arm64-msvc@16.4.6`, `@next/swc-win32-x64-msvc@16.4.6`, `@noble/ciphers@2.4.0`, `@noble/hashes@2.4.0`, `@nodelib/fs.scandir@2.1.5`, `@nodelib/fs.stat@2.0.5`, `@nodelib/fs.walk@1.2.8`, `@nolyfill/is-core-module@1.0.39`, `@oxc-project/types@0.160.0`, `@radix-ui/number@1.1.3`, `@radix-ui/primitive@1.2.0`, `@radix-ui/react-arrow@1.1.17`, `@radix-ui/react-avatar@1.3.1`, `@radix-ui/react-collection@1.2.0`, `@radix-ui/react-compose-refs@1.1.5`, `@radix-ui/react-context@1.3.0`, `@radix-ui/react-dialog@1.3.1`, `@radix-ui/react-direction@1.2.0`, `@radix-ui/react-dismissable-layer@1.2.1`, `@radix-ui/react-dropdown-menu@2.2.1`, `@radix-ui/react-focus-guards@1.2.0`, `@radix-ui/react-focus-scope@1.3.1`, `@radix-ui/react-id@1.1.4`, `@radix-ui/react-label@2.1.17`, `@radix-ui/react-menu@2.2.1`, `@radix-ui/react-popover@1.3.1`, `@radix-ui/react-popper@1.4.0`, `@radix-ui/react-portal@1.2.0`, `@radix-ui/react-presence@1.1.11`, `@radix-ui/react-primitive@2.2.0`, `@radix-ui/react-roving-focus@1.2.1`, `@radix-ui/react-select@2.4.1`, `@radix-ui/react-slider@1.6.1`, `@radix-ui/react-slot@1.5.0`, `@radix-ui/react-tabs@1.2.1`, `@radix-ui/react-tooltip@1.4.1`, `@radix-ui/react-use-callback-ref@1.1.5`, `@radix-ui/react-use-controllable-state@1.3.0`, `@radix-ui/react-use-effect-event@0.0.5`, `@radix-ui/react-use-is-hydrated@0.1.3`, `@radix-ui/react-use-layout-effect@1.1.4`, `@radix-ui/react-use-rect@1.1.4`, `@radix-ui/react-use-size@1.1.5`, `@radix-ui/react-visually-hidden@1.2.13`, `@radix-ui/rect@1.1.3`, `@redocly/ajv@8.11.2`, `@redocly/config@0.22.0`, `@redocly/openapi-core@1.34.20`, `@reduxjs/toolkit@2.9.2`, `@rolldown/binding-android-arm-eabi@1.3.4`, `@rolldown/binding-android-arm64@1.3.4`, `@rolldown/binding-darwin-arm64@1.3.4`, `@rolldown/binding-darwin-x64@1.3.4`, `@rolldown/binding-freebsd-x64@1.3.4`, `@rolldown/binding-linux-arm-gnueabihf@1.3.4`, `@rolldown/binding-linux-arm64-gnu@1.3.4`, `@rolldown/binding-linux-arm64-musl@1.3.4`, `@rolldown/binding-linux-ppc64-gnu@1.3.4`, `@rolldown/binding-linux-s390x-gnu@1.3.4`, `@rolldown/binding-linux-x64-gnu@1.3.4`, `@rolldown/binding-linux-x64-musl@1.3.4`, `@rolldown/binding-openharmony-arm64@1.3.4`, `@rolldown/binding-wasm32-wasi@1.3.4`, `@rolldown/binding-win32-arm64-msvc@1.3.4`, `@rolldown/binding-win32-x64-msvc@1.3.4`, `@rolldown/pluginutils@1.1.1`, `@rtsao/scc@1.1.0`, `@standard-schema/spec@1.1.0`, `@standard-schema/utils@0.3.0`, `@tailwindcss/node@4.3.5`, `@tailwindcss/oxide-android-arm64@4.3.5`, `@tailwindcss/oxide-darwin-arm64@4.3.5`, `@tailwindcss/oxide-darwin-x64@4.3.5`, `@tailwindcss/oxide-freebsd-x64@4.3.5`, `@tailwindcss/oxide-linux-arm-gnueabihf@4.3.5`, `@tailwindcss/oxide-linux-arm64-gnu@4.3.5`, `@tailwindcss/oxide-linux-arm64-musl@4.3.5`, `@tailwindcss/oxide-linux-x64-gnu@4.3.5`, `@tailwindcss/oxide-linux-x64-musl@4.3.5`, `@tailwindcss/oxide-wasm32-wasi@4.3.5`, `@tailwindcss/oxide-win32-arm64-msvc@4.3.5`, `@tailwindcss/oxide-win32-x64-msvc@4.3.5`, `@tailwindcss/oxide@4.3.5`, `@tailwindcss/postcss@4.3.5`, `@testing-library/jest-dom@7.0.1`, `@tybys/wasm-util@0.10.3`, `@tybys/wasm-util@0.10.4`, `@types/d3-array@3.2.2`, `@types/d3-color@3.1.3`, `@types/d3-ease@3.0.2`, `@types/d3-interpolate@3.0.4`, `@types/d3-path@3.1.1`, `@types/d3-scale@4.0.9`, `@types/d3-shape@3.1.7`, `@types/d3-time@3.0.4`, `@types/d3-timer@3.0.2`, `@types/debug@4.1.12`, `@types/esrecurse@4.3.1`, `@types/estree-jsx@1.0.5`, `@types/estree@1.0.8`, `@types/hast@3.0.4`, `@types/json-schema@7.0.15`, `@types/json5@0.0.29`, `@types/mdast@4.0.4`, `@types/ms@2.1.0`, `@types/node@26.6.11`, `@types/nodemailer@8.0.2`, `@types/react-dom@19.3.0`, `@types/react-select-country-list@2.2.3`, `@types/react@19.3.3`, `@types/unist@2.0.11`, `@types/unist@3.0.3`, `@types/use-sync-external-store@0.0.6`, `@types/webidl-conversions@7.0.3`, `@types/whatwg-url@13.0.0`, `@typescript-eslint/eslint-plugin@8.72.1`, `@typescript-eslint/parser@8.72.1`, `@typescript-eslint/project-service@8.72.1`, `@typescript-eslint/scope-manager@8.72.1`, `@typescript-eslint/tsconfig-utils@8.72.1`, `@typescript-eslint/type-utils@8.72.1`, `@typescript-eslint/types@8.72.1`, `@typescript-eslint/typescript-estree@8.72.1`, `@typescript-eslint/utils@8.72.1`, `@typescript-eslint/visitor-keys@8.72.1`, `@unrs/resolver-binding-android-arm-eabi@1.12.2`, `@unrs/resolver-binding-android-arm64@1.12.2`, `@unrs/resolver-binding-darwin-arm64@1.12.2`, `@unrs/resolver-binding-darwin-x64@1.12.2`, `@unrs/resolver-binding-freebsd-x64@1.12.2`, `@unrs/resolver-binding-linux-arm-gnueabihf@1.12.2`, `@unrs/resolver-binding-linux-arm-musleabihf@1.12.2`, `@unrs/resolver-binding-linux-arm64-gnu@1.12.2`, `@unrs/resolver-binding-linux-arm64-musl@1.12.2`, `@unrs/resolver-binding-linux-loong64-gnu@1.12.2`, `@unrs/resolver-binding-linux-loong64-musl@1.12.2`, `@unrs/resolver-binding-linux-ppc64-gnu@1.12.2`, `@unrs/resolver-binding-linux-riscv64-gnu@1.12.2`, `@unrs/resolver-binding-linux-riscv64-musl@1.12.2`, `@unrs/resolver-binding-linux-s390x-gnu@1.12.2`, `@unrs/resolver-binding-linux-x64-gnu@1.12.2`, `@unrs/resolver-binding-linux-x64-musl@1.12.2`, `@unrs/resolver-binding-openharmony-arm64@1.12.2`, `@unrs/resolver-binding-wasm32-wasi@1.12.2`, `@unrs/resolver-binding-win32-arm64-msvc@1.12.2`, `@unrs/resolver-binding-win32-ia32-msvc@1.12.2`, `@unrs/resolver-binding-win32-x64-msvc@1.12.2`, `@vitest/coverage-v8@5.1.2`, `@vitest/istanbul-lib-coverage@2.1.1`, `@vitest/istanbul-lib-report@2.1.1`, `@vitest/mocker@5.1.2`, `@vitest/spy@5.1.2`, `acorn-jsx@5.3.2`, `acorn@8.19.0`, `agent-base@7.1.4`, `ajv@6.15.0`, `ansi-colors@4.1.3`, `aria-hidden@1.2.6`, `array-buffer-byte-length@1.0.2`, `array-includes@3.1.9`, `array.prototype.findlast@1.2.5`, `array.prototype.findlastindex@1.2.6`, `array.prototype.flat@1.3.3`, `array.prototype.flatmap@1.3.3`, `array.prototype.tosorted@1.1.4`, `arraybuffer.prototype.slice@1.0.4`, `ast-types-flow@0.0.8`, `ast-v8-to-istanbul@1.0.8`, `async-function@1.0.0`, `async-mutex@0.5.0`, `available-typed-arrays@1.0.7`, `bail@2.0.2`, `balanced-match@4.0.4`, `base64-js@1.5.1`, `bcp-47-match@2.0.3`, `bcp-47@2.1.2`, `better-auth@1.7.28`, `better-call@1.4.6`, `brace-expansion@5.0.12`, `braces@3.0.3`, `brotli@2.1.0`, `browserslist@4.29.3`, `cacheable@2.5.0`, `call-bind-apply-helpers@1.0.2`, `call-bind@1.0.9`, `call-bound@1.0.4`, `camelcase@6.3.0`, `ccount@2.0.1`, `change-case@5.4.4`, `character-entities-html4@2.1.0`, `character-entities-legacy@3.0.0`, `character-entities@2.0.2`, `character-reference-invalid@2.0.1`, `client-only@0.0.1`, `clsx@2.1.1`, `cmdk@1.1.1`, `colorette@1.4.0`, `comma-separated-tokens@2.0.3`, `commondir@1.0.1`, `convert-source-map@2.0.0`, `cross-spawn@7.1.2`, `csstype@3.2.3`, `data-view-buffer@1.0.2`, `data-view-byte-length@1.0.2`, `data-view-byte-offset@1.0.1`, `debug@3.2.7`, `debug@4.4.3`, `decimal.js-light@2.5.1`, `decode-named-character-reference@1.2.0`, `deep-is@0.1.4`, `define-data-property@1.1.4`, `define-properties@1.2.1`, `defu@6.1.7`, `dequal@2.0.3`, `detect-node-es@1.1.0`, `devlop@1.1.0`, `dfa@2.0.0`, `dunder-proto@1.0.1`, `emoji-regex@9.2.2`, `enhanced-resolve@5.27.0`, `es-abstract@1.24.2`, `es-define-property@1.0.1`, `es-errors@1.3.0`, `es-iterator-helpers@1.4.0`, `es-object-atoms@1.1.2`, `es-set-tostringtag@2.1.0`, `es-shim-unscopables@1.1.0`, `es-to-primitive@1.3.0`, `es-toolkit@1.41.0`, `escalade@3.2.0`, `escape-string-regexp@4.0.0`, `escape-string-regexp@5.0.0`, `eslint-config-next@16.4.6`, `eslint-import-resolver-node@0.3.9`, `eslint-module-utils@2.14.0`, `eslint-plugin-import@2.32.0`, `eslint-plugin-jsx-a11y@6.10.2`, `eslint-plugin-react-hooks@7.1.1`, `eslint-plugin-react@7.37.5`, `eslint@10.15.0`, `estree-util-is-identifier-name@3.0.0`, `estree-walker@3.0.3`, `eventemitter3@5.0.1`, `extend@3.0.2`, `fancy-canvas@2.1.0`, `fast-check@4.11.0`, `fast-deep-equal@3.1.3`, `fast-fifo@1.3.2`, `fast-glob@3.3.1`, `fast-json-stable-stringify@2.1.0`, `fast-levenshtein@2.0.6`, `fdir@6.5.0`, `fflate@0.8.3`, `file-entry-cache@11.1.5`, `fill-range@7.1.1`, `find-cache-dir@3.3.2`, `find-up@4.1.0`, `find-up@5.0.0`, `flat-cache@6.1.23`, `follow-redirects@1.16.3`, `fontkit@3.0.0`, `for-each@0.3.5`, `function-bind@1.1.2`, `function.prototype.name@1.1.8`, `functions-have-names@1.2.3`, `generator-function@2.0.1`, `gensync@1.0.0-beta.2`, `get-intrinsic@1.3.0`, `get-nonce@1.0.1`, `get-proto@1.0.1`, `get-symbol-description@1.1.0`, `get-tsconfig@4.14.3`, `globals@16.4.0`, `globalthis@1.0.4`, `gopd@1.2.0`, `has-bigints@1.1.0`, `has-property-descriptors@1.0.2`, `has-proto@1.2.0`, `has-symbols@1.1.0`, `has-tostringtag@1.0.2`, `hashery@1.5.1`, `hasown@2.0.4`, `hast-util-to-jsx-runtime@2.3.6`, `hast-util-whitespace@3.0.0`, `hermes-estree@0.25.1`, `hermes-parser@0.25.1`, `hookified@1.15.1`, `hookified@2.2.0`, `html-url-attributes@3.0.1`, `https-proxy-agent@7.0.6`, `ignore@5.3.2`, `ignore@7.0.14`, `immer@10.2.0`, `immer@11.1.21`, `imurmurhash@0.1.4`, `index-to-position@1.2.0`, `inline-style-parser@0.2.6`, `internal-slot@1.1.0`, `is-alphabetical@2.0.1`, `is-alphanumerical@2.0.1`, `is-array-buffer@3.0.5`, `is-async-function@2.1.1`, `is-bigint@1.1.0`, `is-boolean-object@1.2.2`, `is-bun-module@2.0.0`, `is-callable@1.2.7`, `is-core-module@2.17.0`, `is-data-view@1.0.2`, `is-date-object@1.1.0`, `is-decimal@2.0.1`, `is-extglob@2.1.1`, `is-finalizationregistry@1.1.1`, `is-generator-function@1.1.2`, `is-glob@4.0.3`, `is-hexadecimal@2.0.1`, `is-map@2.0.3`, `is-negative-zero@2.0.3`, `is-number-object@1.1.1`, `is-number@7.0.0`, `is-plain-obj@4.1.0`, `is-potential-custom-element-name@1.0.1`, `is-regex@1.2.1`, `is-set@2.0.3`, `is-shared-array-buffer@1.0.4`, `is-string@1.1.1`, `is-symbol@1.1.1`, `is-typed-array@1.1.15`, `is-weakmap@2.0.2`, `is-weakref@1.1.1`, `is-weakset@2.0.4`, `isarray@2.0.5`, `iterator.prototype@1.1.5`, `jiti@2.7.0`, `jose@6.2.18`, `js-levenshtein@1.1.6`, `js-tokens@10.0.2`, `js-tokens@4.0.0`, `js-yaml@4.3.2`, `jsdom@31.0.1`, `jsesc@3.1.0`, `json-schema-traverse@0.4.1`, `json-schema-traverse@1.0.0`, `json-stable-stringify-without-jsonify@1.0.1`, `json5@1.0.2`, `json5@2.2.3`, `jsx-ast-utils@3.3.5`, `keyv@5.6.0`, `kysely@0.29.9`, `language-tags@1.0.9`, `levn@0.4.1`, `linebreak@2.0.0`, `locate-path@5.0.0`, `locate-path@6.0.0`, `longest-streak@3.1.0`, `loose-envify@1.4.0`, `magic-string@1.4.5`, `make-dir@3.1.0`, `markdown-table@3.0.4`, `math-intrinsics@1.1.0`, `mdast-util-find-and-replace@3.0.3`, `mdast-util-from-markdown@2.0.2`, `mdast-util-gfm-autolink-literal@2.0.1`, `mdast-util-gfm-footnote@2.1.0`, `mdast-util-gfm-strikethrough@2.0.1`, `mdast-util-gfm-table@2.0.0`, `mdast-util-gfm-task-list-item@2.0.0`, `mdast-util-gfm@3.1.0`, `mdast-util-mdx-expression@2.0.1`, `mdast-util-mdx-jsx@3.2.0`, `mdast-util-mdxjs-esm@2.0.1`, `mdast-util-phrasing@4.1.0`, `mdast-util-to-hast@13.2.1`, `mdast-util-to-markdown@2.1.2`, `mdast-util-to-string@4.0.0`, `memory-pager@1.5.0`, `merge2@1.4.1`, `micromark-core-commonmark@2.0.3`, `micromark-extension-gfm-autolink-literal@2.1.0`, `micromark-extension-gfm-footnote@2.1.0`, `micromark-extension-gfm-strikethrough@2.1.0`, `micromark-extension-gfm-table@2.1.2`, `micromark-extension-gfm-tagfilter@2.0.0`, `micromark-extension-gfm-task-list-item@2.1.0`, `micromark-extension-gfm@3.0.0`, `micromark-factory-destination@2.0.1`, `micromark-factory-label@2.0.1`, `micromark-factory-space@2.0.1`, `micromark-factory-title@2.0.1`, `micromark-factory-whitespace@2.0.1`, `micromark-util-character@2.1.1`, `micromark-util-chunked@2.0.1`, `micromark-util-classify-character@2.0.1`, `micromark-util-combine-extensions@2.0.1`, `micromark-util-decode-numeric-character-reference@2.0.2`, `micromark-util-decode-string@2.0.1`, `micromark-util-encode@2.0.1`, `micromark-util-html-tag-name@2.0.1`, `micromark-util-normalize-identifier@2.0.1`, `micromark-util-resolve-all@2.0.1`, `micromark-util-sanitize-uri@2.0.1`, `micromark-util-subtokenize@2.1.0`, `micromark-util-symbol@2.0.1`, `micromark-util-types@2.0.2`, `micromark@4.0.2`, `micromatch@4.0.8`, `minimist@1.2.8`, `mongodb-memory-server-core@11.4.0`, `mongodb-memory-server@11.4.0`, `mongoose@9.13.1`, `mpath@0.9.0`, `ms@2.1.3`, `nanostores@1.5.5`, `napi-postinstall@0.3.7`, `napi-windows-process-start-time@0.1.0`, `natural-compare@1.4.0`, `new-find-package-json@2.0.0`, `next@16.4.6`, `node-exports-info@1.6.2`, `node-releases@2.0.58`, `object-assign@4.1.1`, `object-inspect@1.13.4`, `object-keys@1.1.1`, `object.assign@4.1.7`, `object.entries@1.1.9`, `object.fromentries@2.0.8`, `object.groupby@1.0.3`, `object.values@1.2.1`, `openapi-typescript@7.13.0`, `optionator@0.9.4`, `own-keys@1.0.1`, `p-limit@2.3.0`, `p-limit@3.1.0`, `p-locate@4.1.0`, `p-locate@5.0.0`, `p-try@2.2.0`, `parse-entities@4.0.2`, `parse-json@8.3.0`, `parse5-parser-stream@8.1.0`, `parse5@8.1.0`, `path-exists@4.0.0`, `path-key@3.1.1`, `path-parse@1.0.7`, `pdfkit@0.21.0`, `pend@1.2.0`, `picomatch@2.3.2`, `picomatch@4.0.5`, `pkg-dir@4.2.0`, `pluralize@8.0.0`, `png-js@3.0.0`, `possible-typed-array-names@1.1.0`, `prelude-ls@1.2.1`, `prop-types@15.8.1`, `property-information@7.1.0`, `punycode@2.3.1`, `pure-rand@8.4.2`, `qified@0.10.1`, `queue-microtask@1.2.3`, `react-hook-form@7.92.0`, `react-is@16.13.1`, `react-is@19.2.0`, `react-markdown@10.1.0`, `react-redux@9.2.0`, `react-remove-scroll-bar@2.3.8`, `react-remove-scroll@2.7.2`, `react-select-country-list@2.2.4`, `react-style-singleton@2.2.3`, `recharts@3.11.1`, `redux-thunk@3.1.0`, `redux@5.0.1`, `reflect.getprototypeof@1.0.10`, `regexp.prototype.flags@1.5.4`, `remark-gfm@4.0.1`, `remark-parse@11.0.0`, `remark-rehype@11.1.2`, `remark-stringify@11.0.0`, `require-from-string@2.0.2`, `reselect@5.2.0`, `resolve-pkg-maps@1.0.0`, `resolve@1.22.11`, `resolve@2.0.0-next.7`, `restructure@3.0.2`, `reusify@1.1.0`, `rolldown@1.3.4`, `rou3@0.9.2`, `run-parallel@1.2.0`, `safe-array-concat@1.1.3`, `safe-push-apply@1.0.0`, `safe-regex-test@1.1.0`, `scheduler@0.28.0`, `set-cookie-parser@3.2.3`, `set-function-length@1.2.2`, `set-function-name@2.0.2`, `set-proto@1.0.0`, `shebang-command@2.0.0`, `shebang-regex@3.0.0`, `side-channel-list@1.0.1`, `side-channel-map@1.0.1`, `side-channel-weakmap@1.0.2`, `side-channel@1.1.1`, `sift@17.1.4`, `sonner@2.0.8`, `space-separated-tokens@2.0.2`, `sparse-bitfield@3.0.3`, `stable-hash@0.0.5`, `stop-iteration-iterator@1.1.0`, `streamx@2.28.1`, `string.prototype.includes@2.0.1`, `string.prototype.matchall@4.1.0`, `string.prototype.repeat@1.0.0`, `string.prototype.trim@1.2.10`, `string.prototype.trimend@1.0.9`, `string.prototype.trimstart@1.0.8`, `stringify-entities@4.0.4`, `strip-bom@3.0.0`, `style-to-js@1.1.19`, `style-to-object@1.0.12`, `styled-jsx@5.1.6`, `supports-color@10.2.2`, `supports-preserve-symlinks-flag@1.0.0`, `tailwind-merge@3.7.1`, `tailwindcss@4.3.5`, `tapable@2.3.3`, `tar-stream@3.3.0`, `teex@1.0.1`, `tiny-invariant@1.3.3`, `tinybench@6.2.5`, `to-regex-range@5.0.1`, `tr46@5.1.1`, `trim-lines@3.0.1`, `trough@2.2.0`, `ts-api-utils@2.5.0`, `tsconfig-paths@3.15.0`, `tw-animate-css@1.4.0`, `type-check@0.4.0`, `typed-array-buffer@1.0.3`, `typed-array-byte-length@1.0.3`, `typed-array-byte-offset@1.0.4`, `typed-array-length@1.0.7`, `typescript-eslint@8.72.1`, `unbox-primitive@1.1.0`, `undici-types@8.9.0`, `unicode-properties@2.0.2`, `unicode-trie@3.0.0`, `unified@11.0.5`, `unist-util-is@6.0.1`, `unist-util-position@5.0.0`, `unist-util-stringify-position@4.0.0`, `unist-util-visit-parents@6.0.2`, `unist-util-visit@5.0.0`, `unrs-resolver@1.12.2`, `update-browserslist-db@1.3.4`, `uri-js-replace@1.0.1`, `use-callback-ref@1.3.3`, `use-sidecar@1.1.3`, `use-sync-external-store@1.6.0`, `vfile-message@4.0.3`, `vfile@6.0.3`, `vite@8.4.0`, `vitest@5.1.2`, `whatwg-url@14.2.0`, `which-boxed-primitive@1.1.1`, `which-builtin-type@1.2.1`, `which-collection@1.0.2`, `which-typed-array@1.1.19`, `word-wrap@1.2.5`, `yauzl@3.4.0`, `yocto-queue@0.1.0`, `zod-validation-error@4.0.2`, `zod@4.6.7`, `zwitch@2.0.4`

#### Apache-2.0 (51)

`@eslint/config-array@0.23.6`, `@eslint/config-helpers@0.7.0`, `@eslint/core@1.2.1`, `@eslint/object-schema@3.0.5`, `@eslint/plugin-kit@0.7.3`, `@humanfs/core@0.19.2`, `@humanfs/node@0.16.8`, `@humanfs/types@0.15.0`, `@humanwhocodes/module-importer@1.0.1`, `@humanwhocodes/retry@0.4.3`, `@img/sharp-darwin-arm64@0.35.5`, `@img/sharp-darwin-x64@0.35.5`, `@img/sharp-freebsd-wasm32@0.35.5`, `@img/sharp-linux-arm64@0.35.5`, `@img/sharp-linux-arm@0.35.5`, `@img/sharp-linux-ppc64@0.35.5`, `@img/sharp-linux-riscv64@0.35.5`, `@img/sharp-linux-s390x@0.35.5`, `@img/sharp-linux-x64@0.35.5`, `@img/sharp-linuxmusl-arm64@0.35.5`, `@img/sharp-linuxmusl-x64@0.35.5`, `@img/sharp-webcontainers-wasm32@0.35.5`, `@playwright/test@1.65.1`, `aria-query@5.3.2`, `axobject-query@4.1.0`, `b4a@1.9.0`, `bare-buffer@3.7.3`, `bare-events@2.9.2`, `bare-fs@4.8.7`, `bare-path@3.1.3`, `bare-stream@2.13.4`, `bare-url@2.5.8`, `baseline-browser-mapping@2.11.28`, `bson@7.3.3`, `class-variance-authority@0.7.1`, `detect-libc@2.1.2`, `doctrine@2.1.0`, `eslint-visitor-keys@3.4.3`, `eslint-visitor-keys@5.0.1`, `events-universal@1.0.1`, `kareem@3.4.1`, `lightweight-charts@5.3.0`, `mongodb-connection-string-url@7.0.2`, `mongodb@7.5.0`, `mongodb@7.9.1`, `playwright-core@1.65.1`, `playwright@1.65.1`, `sharp@0.35.5`, `text-decoder@1.2.7`, `typescript@5.9.3`, `yaml-ast-parser@0.0.43`

#### ISC (29)

`@ungap/structured-clone@1.3.0`, `d3-array@3.2.4`, `d3-color@3.1.0`, `d3-format@3.1.0`, `d3-interpolate@3.0.1`, `d3-path@3.1.0`, `d3-scale@4.0.2`, `d3-shape@3.2.0`, `d3-time-format@4.1.0`, `d3-time@3.1.0`, `d3-timer@3.0.1`, `electron-to-chromium@1.5.453`, `eslint-import-resolver-typescript@3.10.1`, `fastq@1.20.3`, `flatted@3.4.4`, `glob-parent@5.1.2`, `glob-parent@6.0.2`, `internmap@2.0.3`, `isexe@2.0.0`, `lru-cache@5.1.1`, `lucide-react@1.82.0`, `picocolors@1.1.1`, `qrcode.react@4.2.0`, `semver@6.3.1`, `semver@7.8.5`, `semver@7.8.6`, `which@2.0.2`, `yallist@3.1.1`, `yargs-parser@21.1.1`

#### MPL-2.0 (14)

`@axe-core/playwright@4.14.1`, `axe-core@4.14.1`, `lightningcss-android-arm64@1.33.0`, `lightningcss-darwin-arm64@1.33.0`, `lightningcss-darwin-x64@1.33.0`, `lightningcss-freebsd-x64@1.33.0`, `lightningcss-linux-arm-gnueabihf@1.33.0`, `lightningcss-linux-arm64-gnu@1.33.0`, `lightningcss-linux-arm64-musl@1.33.0`, `lightningcss-linux-x64-gnu@1.33.0`, `lightningcss-linux-x64-musl@1.33.0`, `lightningcss-win32-arm64-msvc@1.33.0`, `lightningcss-win32-x64-msvc@1.33.0`, `lightningcss@1.33.0`

#### BSD-2-Clause (10)

`damerau-levenshtein@1.0.8`, `dotenv@18.0.10`, `entities@9.0.0`, `eslint-scope@9.1.2`, `espree@11.2.0`, `esrecurse@4.3.0`, `estraverse@5.3.0`, `esutils@2.0.3`, `uri-js@4.4.1`, `webidl-conversions@7.0.0`

#### LGPL-3.0-or-later (10)

`@img/sharp-libvips-darwin-arm64@1.3.4`, `@img/sharp-libvips-darwin-x64@1.3.4`, `@img/sharp-libvips-linux-arm64@1.3.4`, `@img/sharp-libvips-linux-arm@1.3.4`, `@img/sharp-libvips-linux-ppc64@1.3.4`, `@img/sharp-libvips-linux-riscv64@1.3.4`, `@img/sharp-libvips-linux-s390x@1.3.4`, `@img/sharp-libvips-linux-x64@1.3.4`, `@img/sharp-libvips-linuxmusl-arm64@1.3.4`, `@img/sharp-libvips-linuxmusl-x64@1.3.4`

#### Apache-2.0 AND LGPL-3.0-or-later (3)

`@img/sharp-win32-arm64@0.35.5`, `@img/sharp-win32-ia32@0.35.5`, `@img/sharp-win32-x64@0.35.5`

#### BSD-3-Clause (3)

`d3-ease@3.0.1`, `esquery@1.7.0`, `source-map-js@1.2.2`

#### BlueOak-1.0.0 (3)

`@isaacs/nonrecursive-glob-match@1.0.3`, `graceful-fs@4.2.12`, `minimatch@11.0.1`

#### 0BSD (2)

`tslib@2.8.1`, `tslib@2.9.1`

#### (MIT OR CC0-1.0) (1)

`type-fest@4.41.0`

#### Apache-2.0 AND LGPL-3.0-or-later AND MIT (1)

`@img/sharp-wasm32@0.35.5`

#### CC-BY-4.0 (1)

`caniuse-lite@1.0.30001815`

#### CC0-1.0 (1)

`language-subtag-registry@0.3.23`

#### MIT AND ISC (1)

`victory-vendor@37.3.6`

#### MIT-0 (1)

`nodemailer@10.6.1`

#### Python-2.0 (1)

`argparse@2.0.1`

#### SIN LICENCIA EN EL LOCKFILE (59) — pendiente de verificar con `license-checker`

`@adobe/css-tools@4.5.0`, `@babel/runtime@7.29.10`, `@bcoe/v8-coverage@1.0.2`, `@exodus/bytes@1.16.0`, `@jridgewell/sourcemap-codec@1.6.0`, `@swc/helpers@0.5.23`, `@testing-library/dom@10.4.2`, `@testing-library/react@16.3.3`, `@types/aria-query@5.0.4`, `@types/chai@5.2.3`, `@types/deep-eql@4.0.2`, `@types/pdfkit@0.17.7`, `ansi-regex@5.0.1`, `ansi-styles@5.2.0`, `aria-query@5.3.0`, `assertion-error@2.0.1`, `chai@6.3.0`, `css.escape@1.5.1`, `data-urls@8.0.0`, `decimal.js@10.6.0`, `dom-accessibility-api@0.5.16`, `dom-accessibility-api@0.6.3`, `es-module-lexer@2.3.2`, `expect-type@1.4.0`, `fsevents@2.3.3`, `html-encoding-sniffer@7.0.0`, `indent-string@4.0.0`, `lru-cache@11.5.3`, `lz-string@1.5.0`, `magicast@0.5.5`, `min-indent@1.0.1`, `mquery@6.0.1`, `nanoid@3.3.18`, `obug@3.0.0`, `picomatch@4.0.7`, `postcss@8.5.26`, `pretty-format@27.5.1`, `react-dom@19.3.1`, `react-is@17.0.2`, `react@19.3.1`, `redent@3.0.0`, `saxes@6.0.0`, `std-env@4.3.0`, `strip-indent@3.0.0`, `tinyexec@1.3.1`, `tinyglobby@0.2.17`, `tinyrainbow@3.2.0`, `tldts-core@7.4.19`, `tldts@7.4.19`, `tough-cookie@6.0.2`, `tr46@7.0.0`, `undici@8.12.3`, `w3c-xmlserializer@6.0.0`, `webidl-conversions@8.0.1`, `whatwg-mimetype@5.0.0`, `whatwg-url@17.3.0`, `why-is-node-running@3.2.1`, `xml-name-validator@5.0.0`, `xmlchars@2.2.0`

## 4. Backend — dependencias Python (data-engine)

Lockfile: `data-engine/uv.lock`, 278 paquetes resueltos.
**Licencias pendientes:** `uv.lock` no incluye el campo de licencia de ningún
paquete. Las licencias de esta sección deben completarse regenerando con
`pip-licenses` (ver sección 2). La tabla siguiente da el nombre, el rango
declarado en `data-engine/pyproject.toml` y la versión resuelta en `uv.lock`.

### 4.1 Dependencias directas

| Paquete | Rango declarado (`pyproject.toml`) | Versión resuelta (`uv.lock`) | Licencia |
|---|---|---|---|
| `fastapi` | `fastapi>=0.139.0,<0.166` | 0.165.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `opentelemetry-api` | `opentelemetry-api>=1.45.2,!=1.46.0,<1.47` | 1.46.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `opentelemetry-sdk` | `opentelemetry-sdk==1.46.1` | 1.46.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `opentelemetry-exporter-otlp-proto-http` | `opentelemetry-exporter-otlp-proto-http==1.46.1` | 1.46.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `starlette` | `starlette>=1.3.1,<1.11` | 1.10.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `uvicorn` | `uvicorn[standard]>=0.29.0,<0.55` | 0.54.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `python-dotenv` | `python-dotenv>=1.0.0,<2` | 1.2.4 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `python-multipart` | `python-multipart>=0.0.9,<0.1` | 0.0.34 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `pydantic` | `pydantic==2.14.4` | 2.14.4 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `pydantic-settings` | `pydantic-settings>=2.4.0,<3` | 2.16.3 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `cryptography` | `cryptography>=46.0,<51` | 50.0.2 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `httpx` | `httpx>=0.27.0,<0.29` | 0.28.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `yfinance` | `yfinance>=0.2.40,<2` | 1.8.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `edgartools` | `edgartools>=5.59.1,<6` | 5.62.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `pandas` | `pandas>=2.0.0,<4` | 3.1.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `lxml` | `lxml>=6.1.1,<7` | 6.1.3 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `defusedxml` | `defusedxml>=0.7.1,<0.9` | 0.7.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `scipy` | `scipy>=1.11.0,<2` | 1.18.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `pyxirr` | `pyxirr>=0.10.8,<0.11` | 0.10.8 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `exchange-calendars` | `exchange-calendars>=4.13.2,<5` | 4.13.4 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `tenacity` | `tenacity>=9.1.4,<10` | 9.2.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `hmmlearn` | `hmmlearn>=0.3.3,<0.4` | 0.3.3 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `numpy` | `numpy>=1.24.0,<3` | 2.5.5 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `matplotlib` | `matplotlib>=3.7.0,<4` | 3.11.2 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `seaborn` | `seaborn>=0.13.0,<0.14` | 0.13.2 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `tabulate` | `tabulate>=0.9.0,<0.11` | 0.10.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `python-dateutil` | `python-dateutil>=2.8.0,<5` | 4.0.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `arch` | `arch>=6.0,<9` | 8.0.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `qdrant-client` | `qdrant-client>=1.16.0,<2` | 1.20.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `redis` | `redis>=5.0.0,<9` | 8.2.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `torch` | `torch>=2.5` | 2.14.1+cpu | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `sentence-transformers` | `sentence-transformers>=5.6.0,<7` | 6.3.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `transformers` | `transformers>=5.13.1,<6` | 5.24.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `fastembed` | `fastembed>=0.8.1,<1` | 0.9.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `onnxruntime` | `onnxruntime>=1.20.1,<2` | 1.32.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `pypdf` | `pypdf>=6.21.4,<7` | 6.21.4 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `openpyxl` | `openpyxl>=3.1.0,<4` | 3.1.5 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `python-docx` | `python-docx>=1.1.0,<2` | 1.2.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `docling` | `docling>=2.132.0,<3` | 2.154.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `markitdown` | `markitdown[pdf]>=0.1.8,<1` | 0.1.8 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `llama-index-core` | `llama-index-core>=0.14.25,<0.15` | 0.14.26 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `EbookLib` | `EbookLib>=0.20,<1` | — | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `agent-framework-core` | `agent-framework-core==1.26.0` | 1.26.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `agent-framework-openai` | `agent-framework-openai==1.18.2` | 1.18.2 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `agent-framework-orchestrations` | `agent-framework-orchestrations==1.4.2` | 1.4.2 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `sqlalchemy` | `sqlalchemy>=2.0.32,<2.2` | 2.1.9 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `alembic` | `alembic>=1.13.2,<1.21` | 1.20.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `psycopg` | `psycopg[binary]>=3.2.1,<4` | 3.3.6 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `minio` | `minio>=7.2.7,<8` | 7.2.20 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `pywebpush` | `pywebpush>=2.0.0,<3` | 2.5.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `dramatiq` | `dramatiq[redis]>=1.17.0,<3` | 2.2.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `apscheduler` | `apscheduler>=3.10.4,<4` | 3.11.3 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `langfuse` | `langfuse>=3.0.0,<6` | 5.2.0 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `langgraph` | `langgraph>=1.2.11,<2` | 1.2.24 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `langgraph-checkpoint-sqlite` | `langgraph-checkpoint-sqlite>=3.1,<4` | 3.1.3 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `langgraph-checkpoint-postgres` | `langgraph-checkpoint-postgres>=3.1.2,<4` | 3.2.1 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |
| `httpcore` | `httpcore>=1.0.0,<2.0` | 1.0.9 | **pendiente** — `uv.lock` no incluye licencias; completar con `pip-licenses` |

### 4.2 Listado completo resuelto en `uv.lock` (278 paquetes)

Nombre y versión resuelta. Licencias pendientes de `pip-licenses` para todos ellos.

`accelerate==1.15.0`, `agent-framework-core==1.26.0`, `agent-framework-openai==1.18.2`, `agent-framework-orchestrations==1.4.2`, `aiofiles==25.1.0`, `aiohappyeyeballs==2.7.1`, `aiohttp==3.14.4`, `aiosignal==1.4.0`, `aiosqlite==0.22.1`, `alembic==1.20.1`, `annotated-doc==0.0.5`, `annotated-types==0.8.0`, `antlr4-python3-runtime==4.9.3`, `anyio==4.15.1`, `apscheduler==3.11.3`, `arch==8.0.0`, `argon2-cffi==25.1.0`, `argon2-cffi-bindings==26.1.0`, `attrs==26.1.0`, `backoff==2.2.1`, `banks==2.5.1`, `beautifulsoup4==4.15.0`, `cavaai-data-engine==0.6.0`, `certifi==2026.10.23`, `cffi==2.1.1`, `charset-normalizer==3.5.2`, `click==8.5.0`, `cloudpickle==3.1.2`, `colorama==0.4.6`, `colorlog==6.12.0`, `contourpy==1.4.0`, `coverage==7.16.2`, `cryptography==50.0.2`, `curl-cffi==0.17.0`, `cycler==0.12.1`, `dataclasses-json==0.6.7`, `defusedxml==0.7.1`, `deprecated==3.0.0`, `dill==0.4.1`, `dirtyjson==1.0.8`, `distro==1.9.0`, `doclang==0.10.1`, `docling==2.154.0`, `docling-core==2.108.0`, `docling-ibm-models==4.0.3`, `docling-parse==7.28.0`, `docling-slim==2.154.0`, `dramatiq==2.2.1`, `ebooklib==0.21`, `edgartools==5.62.1`, `et-xmlfile==2.0.0`, `exchange-calendars==4.13.4`, `execnet==2.1.2`, `faker==40.40.0`, `fakeredis==2.41.0`, `fastapi==0.165.0`, `fastembed==0.9.1`, `filelock==4.2.4`, `filetype==1.2.0`, `flatbuffers==25.12.19`, `fonttools==4.66.1`, `formulaic==1.2.2`, `frozenlist==1.8.0`, `fsspec==2026.9.0`, `googleapis-common-protos==1.75.5`, `greenlet==3.5.6`, `griffe==2.3.2`, `griffecli==2.3.2`, `griffelib==2.3.2`, `grpcio==1.84.0`, `h11==0.16.0`, `h2==4.4.1`, `hf-xet==1.6.0`, `hmmlearn==0.3.3`, `hpack==4.2.0`, `http-ece==1.2.1`, `httpcore==1.0.9`, `httpcore2==2.13.1`, `httptools==0.8.0`, `httpx==0.28.1`, `httpx2==2.13.1`, `httpx2-jsfetch==1.0`, `httpxthrottlecache==0.6.1`, `huggingface-hub==1.33.0`, `humanize==4.16.0`, `hyperframe==6.1.0`, `hypothesis==6.170.24`, `idna==3.20`, `iniconfig==2.3.0`, `interface-meta==2.0.1`, `jinja2==3.1.6`, `jiter==0.17.0`, `joblib==1.6.0`, `jsonpatch==1.33`, `jsonpointer==3.1.1`, `jsonref==1.1.0`, `jsonschema==4.26.0`, `jsonschema-specifications==2025.9.1`, `kiwisolver==1.5.1`, `korean-lunar-calendar==0.4.0`, `langchain-core==1.6.6`, `langchain-protocol==0.0.19`, `langcodes==3.5.1`, `langfuse==5.2.0`, `langgraph==1.2.24`, `langgraph-checkpoint==4.3.1`, `langgraph-checkpoint-postgres==3.2.1`, `langgraph-checkpoint-sqlite==3.1.3`, `langgraph-prebuilt==1.1.3`, `langgraph-sdk==0.4.10`, `langsmith==0.14.3`, `latex2mathml==3.81.1`, `llama-index-core==0.14.26`, `llama-index-instrumentation==0.6.0`, `llama-index-workflows==2.25.0`, `loguru==0.7.3`, `lupa==2.8`, `lxml==6.1.3`, `magika==0.6.2`, `magika==0.6.3`, `mail-parser==4.8.0`, `mako==1.4.3`, `markdown-it-py==4.2.0`, `markdownify==1.2.3`, `markitdown==0.1.8`, `marko==2.2.4`, `markupsafe==3.0.3`, `marshmallow==3.26.2`, `matplotlib==3.11.2`, `mdurl==0.1.2`, `minio==7.2.20`, `mmh3==5.3.1`, `mpire==2.10.2`, `mpmath==1.3.0`, `msgspec==0.21.1`, `multidict==6.9.1`, `multiprocess==0.70.19`, `mypy-extensions==1.1.0`, `narwhals==2.26.0`, `nest-asyncio==1.6.0`, `networkx==3.7`, `nltk==3.10.4`, `nodeenv==1.11.0`, `numpy==2.5.5`, `olefile==0.47`, `omegaconf==2.3.1`, `onnxruntime==1.32.0`, `openai==2.54.0`, `opencv-python==5.0.0.93`, `openpyxl==3.1.5`, `opentelemetry-api==1.46.1`, `opentelemetry-exporter-http-transport==0.67b1`, `opentelemetry-exporter-otlp-common==0.67b1`, `opentelemetry-exporter-otlp-proto-common==1.46.1`, `opentelemetry-exporter-otlp-proto-http==1.46.1`, `opentelemetry-proto==1.46.1`, `opentelemetry-sdk==1.46.1`, `opentelemetry-semantic-conventions==0.67b1`, `orjson==3.12.0`, `ormsgpack==1.12.2`, `packaging==25.0`, `pandas==3.1.1`, `patsy==1.0.3`, `pdfminer-six==20260107`, `pdfplumber==0.11.10`, `peewee==4.5.2`, `pillow==13.0.0`, `platformdirs==4.12.2`, `pluggy==1.6.0`, `polyfactory==3.3.0`, `portalocker==2.10.1`, `propcache==0.5.4`, `protobuf==7.36.2`, `psutil==7.2.2`, `psycopg==3.3.6`, `psycopg-binary==3.3.6`, `psycopg-pool==3.3.3`, `py-rust-stemmers==0.1.8`, `py-vapid==1.9.6`, `pyarrow==25.0.1`, `pyclipper==1.4.0`, `pycparser==3.0`, `pycryptodome==3.23.0`, `pydantic==2.14.4`, `pydantic-core==2.50.5`, `pydantic-settings==2.16.3`, `pygments==2.21.0`, `pylatexenc==2.11`, `pyluach==2.3.0`, `pyparsing==3.3.3`, `pypdf==6.21.4`, `pypdfium2==5.13.0`, `pyrate-limiter==4.5.0`, `pyright==1.1.414`, `pytest==9.2.0`, `pytest-cov==7.1.0`, `pytest-xdist==3.8.0`, `python-dateutil==4.0.0`, `python-docx==1.2.0`, `python-dotenv==1.2.4`, `python-multipart==0.0.34`, `python-oxmsg==0.0.2`, `python-pptx==1.0.2`, `pytz==2026.4`, `pywebpush==2.5.0`, `pywin32==312`, `pyxirr==0.10.8`, `pyyaml==6.0.3`, `qdrant-client==1.20.0`, `rank-bm25==0.2.2`, `rapidfuzz==3.14.6`, `rapidocr==3.9.2`, `redis==8.2.0`, `referencing==0.37.0`, `regex==2026.9.29`, `requests==2.34.2`, `requests-toolbelt==1.0.0`, `rich==15.0.0`, `rpds-py==2026.6.3`, `rtree==1.4.1`, `ruff==0.17.6`, `safetensors==0.8.0`, `scikit-learn==1.9.1`, `scipy==1.18.1`, `seaborn==0.13.2`, `semchunk==3.2.5`, `sentence-transformers==6.3.0`, `setuptools==84.2.1`, `shapely==2.1.2`, `shellingham==1.5.4`, `six==1.17.0`, `sniffio==1.3.1`, `sortedcontainers==2.4.0`, `soupsieve==4.0`, `sqlalchemy==2.1.9`, `sqlite-vec==0.1.9`, `stamina==26.1.0`, `starlette==1.10.0`, `statsmodels==0.15.0`, `sympy==1.14.0`, `tabulate==0.10.0`, `tenacity==9.2.1`, `textdistance==4.6.3`, `threadpoolctl==3.7.0`, `tiktoken==0.14.0`, `tinytag==2.3.2`, `tokenizers==0.23.2`, `toolz==1.2.0`, `torch==2.14.1+cpu`, `torchvision==0.29.1+cpu`, `tqdm==4.70.1`, `transformers==5.24.1`, `tree-sitter==0.26.0`, `tree-sitter-c==0.24.2`, `tree-sitter-javascript==0.25.0`, `tree-sitter-python==0.25.0`, `tree-sitter-typescript==0.23.2`, `truststore==0.10.4`, `typer==0.26.8`, `typing-extensions==4.16.0`, `typing-inspect==0.9.0`, `typing-inspection==0.4.4`, `tzdata==2026.4`, `tzlocal==5.4.4`, `unidecode==1.4.0`, `urllib3==2.8.0`, `uuid-utils==0.17.1`, `uvicorn==0.54.0`, `uvloop==0.23.0`, `watchfiles==1.3.0`, `websockets==16.1.1`, `win32-setctime==1.2.0`, `wrapt==1.17.3`, `xlsxwriter==3.2.9`, `xxhash==4.0.1`, `yarl==1.25.1`, `yfinance==1.8.0`, `zstandard==0.25.0`

## 5. Notas

- Este fichero cubre las dependencias de **código** (npm + Python). No cubre
  activos de datos (snapshots SEC/ESEF, datos de mercado) ni modelos, que no
  son dependencias de software y se rigen por sus propias condiciones de uso.
- `data-engine/quantstats/` es código vendorizado en el repo (no aparece como
  paquete en `uv.lock`); su licencia debe comprobarse en ese directorio.
- Si una licencia de esta lista es copyleft fuerte (p. ej. GPL/LGPL) y el
  paquete se distribuye con el servicio, revisa sus obligaciones antes de
  desplegar: en el resumen 3.3 hay paquetes LGPL-3.0 (10 + combinadas).
