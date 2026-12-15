# Interface languages (ES/EN)

Spanish is the default. `gerarai_locale` selects `es` or `en`, without URL prefixes.
`app/layout.tsx` reads the request cookie and supplies the client locale context.
This makes request routes dynamic. There is no process-global locale.

## Messages

Messages live in `messages/<locale>/<area>.json`. The filename supplies the area
prefix, for example `common.json` contains `actions.save`, not `common.actions.save`.
The central registry is `messages/index.ts`. `TranslationKey` follows Spanish leaves.

Use `await getT()` / `await getFormat()` from `lib/i18n/server` in server components.
Use `useT()` / `useFormat()` from `lib/i18n/client` in client components.
The legacy `t()` export remains Spanish while callers migrate.

Every Spanish area must have an English file with identical leaf keys and
interpolation placeholders; there is no empty-area exemption. The guard also
rejects English values identical to Spanish-looking source text (proper nouns
excepted) and a stale generated `en.compact.json` (never edit it by hand).
When changing dictionaries, run `node scripts/i18n-compact-en.mjs` and commit
`messages/en.compact.json` with the authored ES/EN files. If a change affects
which areas a route loads, run `node scripts/i18n-route-areas.mjs` and include
any change to `route-areas.generated.ts`. Its dedicated unit test checks the
committed map. `npm run prebuild` rewrites both generated files.

Before tests or build, run `node scripts/i18n-compact-en.mjs --check` in a
clean checkout of the exact candidate, after applying it to its target base.
It reports stale areas without writing files. Run
`node scripts/i18n-route-areas.mjs --check` to verify the committed route map
without rewriting it. If the candidate introduced stale output, regenerate on that tree, review and commit the generated diff,
then check the updated candidate. Do not copy generated output from another
base or use a build to make a stale candidate pass. If the base is already
stale and the change is unrelated, keep that repair separate.

`npm run check:i18n` also checks dictionary parity and copy rules. Runtime
fallback to Spanish remains only as a safety net, not a translation state.
Missing keys or interpolation variables throw in development. Production preserves
unresolved keys or placeholders so evidence of missing copy is not hidden.

Formatters accept an explicit locale or can be bound with `createFormatters(locale)`.
Legacy calls preserve Spanish output. Dates retain their market/user timezones.
Number input parsing uses the selected locale and rejects incompatible syntax.

New orphan keys still fail the guard. Temporary migration reservations are a
finite key list, not exemptions for entire areas. Remove reservations when their
consumers land. Backend field names, tickers, source text and accepted financial
terms are not interface copy and must not be silently translated.
