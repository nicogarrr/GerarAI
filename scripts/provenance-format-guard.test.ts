/**
 * Inputs inferidos: el formato lo manda la unidad declarada, nunca la clave ni la magnitud.
 * Ejecución: node --experimental-strip-types --test scripts/provenance-format-guard.test.ts
 */
// Los importes esperados van con ESPACIO NORMAL: formatMoney/formatPercent
// pasan por visibleIntlSpaces (#9200), que convierte el NBSP de Intl a propósito.

import { describe, it } from "node:test"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { capitalizeLabel, formatProvenanceValue } from "../lib/research/provenance-format.ts"

describe("formatProvenanceValue", () => {
    it("unidad decimal/ratio: fracción a porcentaje, incluido más de 100 %", () => {
        assert.match(formatProvenanceValue(0.1442999, "decimal"), /^14,4\s?%$/)
        assert.match(formatProvenanceValue(1.5, "decimal"), /^150,0\s?%$/)
        assert.match(formatProvenanceValue(1, "ratio"), /^100,0\s?%$/)
    })
    it("unidad %: ya es porcentaje, no se multiplica", () => {
        assert.match(formatProvenanceValue(25, "%"), /^25,0\s?%$/)
        assert.match(formatProvenanceValue(1.5, "%"), /^1,5\s?%$/)
    })
    it("importe en la divisa declarada (USD y no USD)", () => {
        assert.equal(formatProvenanceValue(4869930000, "USD"), "4,87 mil M US$")
        assert.equal(formatProvenanceValue(14.4, "USD"), "14,40 US$")
        assert.match(formatProvenanceValue(2500000000, "EUR"), /^2,50 mil M €$/)
    })
    it("sin unidad declarada: número sin símbolo ni %, también para shares_* y penetration", () => {
        const shares = formatProvenanceValue(255982592, null)
        assert.ok(!shares.includes("%") && !shares.includes("$"), shares)
        for (const v of [1, 1.2, 25, 0.5]) {
            const out = formatProvenanceValue(v, undefined)
            assert.ok(!/[%$€]/.test(out), out)
        }
    })
    it("otra unidad: número + unidad", () => {
        assert.equal(formatProvenanceValue(45, "shares"), "45 acciones")
        assert.equal(formatProvenanceValue(12, "satélites"), "12 satélites")
    })
    it("pure y unidades adimensionales: sin sufijo técnico", () => {
        for (const unit of ["pure", "unitless", "dimensionless"]) assert.equal(formatProvenanceValue(1.25, unit), "1,25")
    })
    it("sin dato es N/D", () => {
        assert.equal(formatProvenanceValue(null, "USD"), "N/D")
    })
    it("no adivina por el nombre de la clave: la firma no recibe la clave", () => {
        const src = readFileSync("lib/research/provenance-format.ts", "utf8")
        assert.doesNotMatch(src, /_HINT|test\(key\)/)
    })
    it("capitalizeLabel", () => {
        assert.equal(capitalizeLabel("suscriptores direccionables"), "Suscriptores direccionables")
    })
})

describe("ThesisMemo", () => {
    const src = readFileSync("components/research/ThesisMemo.tsx", "utf8")
    it("pinta la etiqueta en español, no item.key crudo", () => {
        assert.match(src, /metricLabel\(item\.key, locale\)/)
        assert.doesNotMatch(src, />\{item\.key\}</)
    })
    it("formatea con el valor y la unidad del input", () => {
        assert.match(src, /formatProvenanceValue\(item\.value, item\.unit, locale\)/)
    })
})

describe("códigos internos de unidad nunca visibles", () => {
    it("escala monetaria legible conservando la cifra ($m, USD_millions)", () => {
        assert.equal(formatProvenanceValue(2723.8, "$m"), "2.723,8 M US$")
        assert.equal(formatProvenanceValue(4870, "USD_millions"), "4.870 M US$")
        assert.equal(formatProvenanceValue(4870, "USD_millions", "en"), "4,870 M USD")
        assert.equal(formatProvenanceValue(12.5, "€bn"), "12,5 mil M €")
    })
    it("acciones con escala y divisa por acción", () => {
        assert.equal(formatProvenanceValue(255.9, "millionsOfShares"), "255,9 M acciones")
        assert.equal(formatProvenanceValue(255.9, "millionsOfShares", "en"), "255.9 M shares")
        assert.match(formatProvenanceValue(3.1, "USD/share"), /\/acción$/)
        assert.match(formatProvenanceValue(3.1, "USD_per_share", "en"), /USD\/share$/)
    })
    it("peniques y centavos con símbolo, no GBp/USC crudos", () => {
        for (const unit of ["GBp", "GBX", "GBx", "GBPENCE"]) {
            assert.equal(formatProvenanceValue(118.25, unit, "es"), "118,25 p", unit)
            assert.equal(formatProvenanceValue(118.25, unit, "en"), "p118.25", unit)
        }
        assert.equal(formatProvenanceValue(250.75, "USC", "es"), "250,75 ¢")
        assert.equal(formatProvenanceValue(250.75, "USC", "en"), "250.75 ¢")
        assert.equal(formatProvenanceValue(250, "USC"), "250 ¢")
    })
    it("no cambia GBP/USD normales, escala declarada o ausencia de valor", () => {
        assert.equal(formatProvenanceValue(12.34, "GBP", "es"), "12,34 GBP")
        assert.equal(formatProvenanceValue(12.34, "GBP", "en"), "£12.34")
        assert.equal(formatProvenanceValue(12.34, "USD", "es"), "12,34 US$")
        assert.equal(formatProvenanceValue(12.34, "USD", "en"), "$12.34")
        assert.equal(formatProvenanceValue(null, "GBp", "es"), "N/D")
        assert.equal(formatProvenanceValue(null, "USC", "en"), "N/A")
    })
    it("código desconocido se omite; unidad humana se conserva", () => {
        for (const unit of ["future_unit", "PC_ACT", "CLV_PCH_PRE", "unknown", "index"]) {
            assert.equal(formatProvenanceValue(2, unit), "2", unit)
            assert.equal(formatProvenanceValue(2, unit, "en"), "2", unit)
        }
        assert.equal(formatProvenanceValue(12, "satélites"), "12 satélites")
        assert.match(formatProvenanceValue(14.4, "usd"), /US\$/)
    })
})
describe('unidades en inglés', () => { it('count y USD_per_unit nunca se pintan crudas', () => {
  assert.equal(formatProvenanceValue(9, 'count'), '9');
  assert.match(formatProvenanceValue(12.5, 'USD_per_unit'), /USD por unidad$/);
}); })
