import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { flattenNavItems, NAV_SECTIONS } from '../lib/constants.ts';

test("research uses the shared menu and is searchable as Empresas", () => {
    const page = readFileSync("app/(root)/research/page.tsx", "utf8");
    assert.doesNotMatch(page, /dentro del grupo Research|title="Herramientas de research"|const TOOLS =|title="Contexto de cartera"/);
    const menu = flattenNavItems(NAV_SECTIONS);
    const catalog = flattenNavItems();
    assert.ok(![...menu, ...catalog].some((item) => item.href === "/research/workflows"));
    const research = catalog.find((item) => item.href === "/research");
    assert.equal(research?.labelKey, "nav.research");
    assert.equal(research?.searchAliasKey, "nav.items.empresas");
    assert.equal(JSON.parse(readFileSync("lib/i18n/messages/es/nav.json", "utf8")).items.empresas, "Empresas");
    const search = readFileSync("components/SearchCommandDialog.tsx", "utf8");
    assert.match(search, /const aliases = \[\s*\.\.\.\(item\.searchAliasKey \? \[t\(item\.searchAliasKey\)\] : \[\]\)/);
    assert.match(search, /exactHaystacks: \[[^\]]*\.\.\.aliases\]/);
});
