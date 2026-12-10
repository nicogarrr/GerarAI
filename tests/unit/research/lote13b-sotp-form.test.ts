// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { sotpModelFromForm } from '@/lib/research/sotp';

const tr = (key: string, vars?: Record<string, string | number>) =>
    vars ? `${key}[${Object.values(vars).join('|')}]` : key;

const base = {
    base_year: '2026', valuation_year: '2030', discount_rate: '10', shares_current: '100',
};
const get = (map: Record<string, string>) => (key: string) => map[key] ?? '';
const counts = { parts: 1, dilution: 1, scenarios: 1 };
const parteOperativa = {
    part_name_0: 'Nucleo', part_kind_0: 'operating', part_revenue_0: '50',
    part_ebitda_0: '10', part_ebitda_margin_0: '20', part_multiple_0: '8', part_probability_0: '50',
};

describe('lote 13b: sotpModelFromForm', () => {
    it('formulario completo: porcentajes a ratio, grupo y nota, dilucion y escenario', () => {
        const r = sotpModelFromForm(get({
            ...base, ...parteOperativa,
            part_group_0: 'Satelites', part_note_0: 'nota',
            dil_label_0: 'Opciones', dil_shares_0: '25',
            sc_label_0: 'Alcista', sc_key_0: 'bull', sc_revenue_factor_0: '1.5',
            sc_discount_rate_0: '12', stated_value_per_share: '42',
            currency: 'usd', author: ' Nico ', source: '',
        }), counts, tr);
        expect(r.ok).toBe(true);
        if (!r.ok) return;
        expect(r.model.discount_rate).toBeCloseTo(0.1);
        expect(r.model.currency).toBe('USD');
        expect(r.model.author).toBe('Nico');
        expect(r.model.source).toBeNull();
        expect(r.model.parts[0]).toMatchObject({
            name: 'Nucleo', kind: 'operating', group: 'Satelites', note: 'nota',
            revenue: 50, ebitda: 10, ebitda_margin: 0.2, multiple: 8, probability: 0.5,
        });
        expect(r.model.dilution).toEqual([{ label: 'Opciones', shares: 25 }]);
        expect(r.model.scenarios[0]).toMatchObject({ key: 'bull', label: 'Alcista', revenue_factor: 1.5, discount_rate: 0.12 });
        expect(r.model.stated_value_per_share).toBe(42);
    });

    it('parte tipo asset exige value y respeta discounted=no', () => {
        const sinValor = sotpModelFromForm(get({ ...base, part_name_0: 'Solar', part_kind_0: 'asset' }), counts, tr);
        expect(sinValor).toMatchObject({ ok: false, field: 'part_value_0' });
        const conValor = sotpModelFromForm(get({ ...base, part_name_0: 'Solar', part_kind_0: 'asset', part_value_0: '200', part_discounted_0: 'no' }), counts, tr);
        expect(conValor.ok).toBe(true);
        if (conValor.ok) expect(conValor.model.parts[0]).toMatchObject({ kind: 'asset', value: 200, discounted: false });
    });

    it('parte operativa sin multiplo o sin ebitda ni margen: error con su campo', () => {
        const sinMultiple = sotpModelFromForm(get({ ...base, part_name_0: 'N', part_ebitda_0: '10' }), counts, tr);
        expect(sinMultiple).toMatchObject({ ok: false, field: 'part_multiple_0' });
        const sinEbitda = sotpModelFromForm(get({ ...base, part_name_0: 'N', part_multiple_0: '8' }), counts, tr);
        expect(sinEbitda).toMatchObject({ ok: false, field: 'part_ebitda_0' });
        const conMargen = sotpModelFromForm(get({ ...base, part_name_0: 'N', part_multiple_0: '8', part_ebitda_margin_0: '25' }), counts, tr);
        expect(conMargen.ok).toBe(true);
        if (conMargen.ok) expect(conMargen.model.parts[0].ebitda_margin).toBeCloseTo(0.25);
    });

    it('sin ninguna parte con nombre: error en part_name_0', () => {
        const r = sotpModelFromForm(get({ ...base }), counts, tr);
        expect(r).toMatchObject({ ok: false, field: 'part_name_0' });
    });

    it('global requerido ausente o numero ilegible: error traducido', () => {
        const falta = sotpModelFromForm(get({ ...parteOperativa, valuation_year: '2030', discount_rate: '10', shares_current: '100' }), counts, tr);
        expect(falta).toMatchObject({ ok: false, field: 'base_year' });
        const ilegible = sotpModelFromForm(get({ ...base, ...parteOperativa, part_revenue_0: 'abc' }), counts, tr);
        expect(ilegible).toMatchObject({ ok: false, field: 'part_revenue_0' });
    });

    it('dilucion vacia se omite y escenario sin etiqueta se salta', () => {
        const r = sotpModelFromForm(get({ ...base, ...parteOperativa, dil_shares_0: '', sc_label_0: '' }), counts, tr);
        expect(r.ok).toBe(true);
        if (r.ok) {
            expect(r.model.dilution).toEqual([]);
            expect(r.model.scenarios).toEqual([]);
        }
    });

    it('dilucion sin etiqueta usa la etiqueta por defecto numerada', () => {
        const r = sotpModelFromForm(get({ ...base, ...parteOperativa, dil_shares_0: '30' }), counts, tr);
        expect(r.ok).toBe(true);
        if (r.ok) expect(r.model.dilution[0].label).toContain('dilutionDefault');
    });
});
