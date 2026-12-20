import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { FairValueCard } from '@/components/research/FairValueCard';
import type { CanonicalFairValue } from '@/lib/research/fair-value';

const base: CanonicalFairValue = {
    value: 171.22,
    source: 'tesis',
    label: 'Tesis publicada v3',
    publishable: true,
    as_of: '2026-11-20',
    thesis_version: 3,
    stale: false,
    rule: 'tesis_vigente',
    reason: null,
    precedence: 'tesis publicada vigente > motor publicable > tesis antigua > motor orientativo',
    currency: 'USD',
};

describe('FairValueCard', () => {
    it('muestra la cifra canónica con procedencia, fecha y estado', () => {
        render(<FairValueCard reading={base} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('Valor justo');
        expect(card).toHaveTextContent('171,22 US$');
        expect(card).toHaveTextContent('Tesis publicada v3');
        expect(card).toHaveTextContent('20 nov 2026');
        expect(screen.getByText('Valor justo publicable', { exact: true })).toBeVisible();
        // Procedencia honesta en llano: estimado, nunca fuente oficial.
        expect(card).toHaveTextContent('estimado');
        expect(card).not.toHaveTextContent('fuente oficial');
        // Ruido fuera: la precedencia vive tras la (i), no bajo la cifra.
        expect(card).not.toHaveTextContent('Precedencia:');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(document.body).toHaveTextContent('Precedencia: tesis publicada vigente');
        expect(card).not.toHaveTextContent('Orientativo');
    });

    it('declara el motor orientativo como no publicable', () => {
        render(<FairValueCard reading={{
            ...base,
            value: 191.75,
            source: 'motor_orientativo',
            label: 'Motor de valoración (orientativo) · valor esperado',
            publishable: false,
        }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('191,75 US$');
        expect(screen.getByText('Valor justo orientativo, no publicable', { exact: true })).toBeVisible();
        expect(card).toHaveTextContent('Motor de valoración (orientativo)');
    });

    it.each([
        ['es', 'Motor de valoración · expected value · estimado, capex normalizado · estimado, DCF multietapa', 'Motor de valoración · valor esperado · estimado, capex normalizado · estimado, DCF multietapa', '171,22 US$'],
        ['en', 'Motor de valoración · valor esperado · estimado, capex normalizado · estimado, DCF multietapa', 'Valuation engine · expected value · estimated, normalized capex · estimated, multistage DCF', '$171.22'],
    ] as const)('localiza la procedencia del motor en %s sin alterar cifras ni nombres', (locale, label, localized, value) => {
        render(<FairValueCard reading={{ ...base, label: `${label} · Modelo ACME 3.2`, source: 'motor' }} ticker="ACME" locale={locale} />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent(`${localized} · Modelo ACME 3.2`);
        expect(card).toHaveTextContent(value);
        fireEvent.click(screen.getByRole('button', { name: /Más información|More information/ }));
        expect(screen.getByTestId('fair-value-expected-note')).toBeInTheDocument();
    });

    it('cuarentena: extremo no publicable sin cifra ni rango, con motivo visible', () => {
        render(<FairValueCard reading={{
            ...base,
            value: 322.04,
            source: 'motor_orientativo',
            label: 'Motor de valoración (orientativo) · valor esperado · fuera de banda de plausibilidad',
            publishable: false,
            scenario_range: { low: 200, high: 400 },
            plausibility_warning: { code: 'fair_value_far_from_price', ratio_to_price: 26.84, band: [0.2, 5], message_es: 'El valor es 26,84 veces el precio.' },
        }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).not.toHaveTextContent('322,04');
        expect(card).not.toHaveTextContent('26,84');
        expect(screen.queryByTestId('fair-value-range')).toBeNull();
        expect(screen.getByTestId('fair-value-quarantine')).toHaveTextContent(/cuarentena/);
    });

    it('sin cifra publicable explica el motivo y los inputs que faltan', () => {
        render(<FairValueCard reading={{
            ...base,
            value: null,
            source: null,
            label: 'Sin valor justo',
            publishable: false,
            as_of: null,
            thesis_version: null,
            rule: null,
            reason: 'No hay tesis publicada y el motor no dio cifra.',
            missing_inputs: ['wacc', 'revenue'],
            currency: 'USD',
        }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('Sin valor justo publicable');
        expect(card).not.toHaveTextContent('SIN_DATOS');
        // Compacto: ni insignia duplicada ni fecha vacía; el porqué va tras la (i).
        expect(card).not.toHaveTextContent('Sin dato');
        expect(card).not.toHaveTextContent('sin fecha registrada');
        expect(card).not.toHaveTextContent('No hay tesis publicada y el motor no dio cifra.');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(document.body).toHaveTextContent('No hay tesis publicada y el motor no dio cifra.');
        expect(document.body).toHaveTextContent('Faltan: Coste del capital (WACC), ingresos');
        expect(card).not.toHaveTextContent('171,22');
    });

    it('una lectura fallida no se pinta como «sin dato»', () => {
        const { container } = render(<FairValueCard reading={null} ticker="TEST" />);
        expect(container).toBeEmptyDOMElement();
    });

    it('en inglés mantiene la procedencia y el formato inglés', () => {
        render(<FairValueCard locale="en" reading={{ ...base, value: 171.22 }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('Published thesis v3');
        expect(card).toHaveTextContent('$171.22');
        expect(card).toHaveTextContent('Publishable');
        fireEvent.click(screen.getByRole('button', { name: /Más información|More information/ }));
        expect(document.body).toHaveTextContent('current published thesis');
    });

    it('una tesis antigua se marca como antigua', () => {
        render(<FairValueCard reading={{ ...base, stale: true }} ticker="TEST" />);
        expect(screen.getByTestId('fair-value-card')).toHaveTextContent('Antiguo');
        expect(screen.getByTestId('fair-value-card')).not.toHaveTextContent('Publicable');
    });

    it('un valor no publicable pesa más que uno antiguo: sale orientativo', () => {
        render(<FairValueCard reading={{ ...base, stale: true, publishable: false }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(screen.getByText('Valor justo orientativo, no publicable', { exact: true })).toBeVisible();
        expect(screen.queryByText('Antiguo', { exact: true })).not.toBeInTheDocument();
        expect(screen.getByTestId('fair-value-coherence')).toHaveTextContent('marcado antiguo');
        expect(card).toHaveTextContent('20 nov 2026');
    });

    it('sin fecha lo dice, y sin precedencia usa la de respaldo', () => {
        render(<FairValueCard reading={{ ...base, as_of: null, precedence: undefined }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('sin fecha registrada');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(document.body).toHaveTextContent('Precedencia: tesis publicada vigente > motor publicable > tesis antigua > motor orientativo');
    });

    it('en inglés ignora la precedencia en español del backend', () => {
        render(<FairValueCard locale="en" reading={{ ...base, precedence: 'texto solo en español' }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).not.toHaveTextContent('texto solo en español');
        fireEvent.click(screen.getByRole('button', { name: /Más información|More information/ }));
        expect(document.body).toHaveTextContent('current published thesis > publishable engine');
        expect(card).not.toHaveTextContent('texto solo en español');
    });

    it('lista los inputs estimados', () => {
        render(<FairValueCard reading={{ ...base, estimated_inputs: ['tax_rate', ''] }} ticker="TEST" />);
        expect(screen.getByTestId('fair-value-card')).toHaveTextContent('Con inputs estimados:');
    });

    it('una moneda inválida se pinta como número sin símbolo de moneda', () => {
        render(<FairValueCard reading={{ ...base, currency: 'no-moneda' }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('171,22');
        expect(card).not.toHaveTextContent('US$');
    });

    it.each([null, undefined])('sin moneda (%s) no inventa divisa ni margen', (currency) => {
        render(<FairValueCard reading={{ ...base, currency }} ticker="TEST" liveCurrency="USD" livePrice={128.4} />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('171,22');
        expect(card).not.toHaveTextContent('US$');
        expect(screen.queryByTestId('fair-value-margin')).toBeNull();
        expect(screen.queryByTestId('fair-value-margin-out-of-band')).toBeNull();
    });

    it('un valor cero o no finito cuenta como sin cifra', () => {
        for (const value of [0, -5, Number.NaN, Number.POSITIVE_INFINITY]) {
            const { unmount } = render(<FairValueCard reading={{ ...base, value, publishable: false }} ticker="TEST" />);
            expect(screen.getByTestId('fair-value-card')).toHaveTextContent('Sin valor justo publicable');
            unmount();
        }
    });

    it('el modo compacto usa el padding reducido y enlaza a la valoración', () => {
        render(<FairValueCard compact reading={base} ticker="A B" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card.className).toContain('p-3');
        expect(card.className).not.toContain('p-4');
        const hrefs = [...card.querySelectorAll('a')].map((a) => a.getAttribute('href'));
        expect(hrefs).toContain('/research/A%20B?view=valoracion#valoracion');
        // Supuestos a un toque: el primer enlace abre la sección de supuestos.
        expect(hrefs[0]).toBe('/research/A%20B?view=valoracion#supuestos');
    });

    it('el modo normal usa el padding completo', () => {
        render(<FairValueCard reading={base} ticker="TEST" />);
        expect(screen.getByTestId('fair-value-card').className).toContain('p-4');
    });

    it('sin motivo ni inputs que faltan no pinta esas líneas', () => {
        render(<FairValueCard reading={{ ...base, value: null, reason: null, missing_inputs: [] }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).not.toHaveTextContent('Faltan:');
    });

    it('con cifra no muestra el motivo ni los inputs que faltan', () => {
        render(<FairValueCard reading={{ ...base, reason: 'motivo interno', missing_inputs: ['wacc'] }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).not.toHaveTextContent('motivo interno');
        expect(card).not.toHaveTextContent('Faltan:');
    });

    it.each([
        ['es', 'Post-cierre · 15 dic, 01:24 CET', /Margen de seguridad \(valor justo − precio\) \/ valor justo, frente a la cotización de la ficha/],
        ['en', 'After hours · 15 Dec, 01:24 CET', /Margin vs quote from the company page/],
    ] as const)('rotula la cotización de referencia sin llamarla en vivo (%s)', (locale, priceObservation, wording) => {
        render(<FairValueCard locale={locale} liveCurrency="USD" livePrice={128.4}
            priceObservation={priceObservation} reading={base} ticker="TEST" />);
        const margin = screen.getByTestId('fair-value-margin');
        expect(margin).toHaveTextContent(wording);
        expect(margin).toHaveTextContent(priceObservation);
        expect(margin).not.toHaveTextContent(/precio vivo|live price/i);
    });

    it('cifra de 1 segundo: ≈, rango de escenarios y margen a 1 decimal, igual que el resumen', () => {
        render(<FairValueCard liveCurrency="USD" livePrice={128.4} reading={{ ...base, value: 171.22, scenario_range: { low: 120, high: 230 } }} ticker="TEST" />);
        const card = screen.getByTestId('fair-value-card');
        expect(card).toHaveTextContent('≈ 171,22 US$');
        expect(screen.getByTestId('fair-value-range')).toHaveTextContent('Escenarios bajista–alcista: 120,00 US$ – 230,00 US$');
        // (171,22 − 128,4) / 171,22 = 25,0 % a 1 decimal: el mismo redondeo
        // que el resumen de valoración (antes «+19 %» aquí y «18,6 %» al lado).
        expect(screen.getByTestId('fair-value-margin')).toHaveTextContent('Margen de seguridad (valor justo − precio) / valor justo, frente a la cotización de la ficha (128,40 US$): +25,0 %');
        expect(card).not.toHaveTextContent('Base sólida');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(document.body).toHaveTextContent('Base sólida');
    });

    it('sin rango de la fuente no se inventa ninguno', () => {
        render(<FairValueCard reading={{ ...base, scenario_range: null }} ticker="TEST" />);
        expect(screen.queryByTestId('fair-value-range')).toBeNull();
    });

    it('no compara con un precio en otra divisa o subunidad', () => {
        const { unmount } = render(<FairValueCard liveCurrency="EUR" livePrice={128.4} reading={base} ticker="TEST" />);
        expect(screen.queryByTestId('fair-value-margin')).toBeNull();
        unmount();
        render(<FairValueCard liveCurrency="GBp" livePrice={12840} reading={{ ...base, currency: 'GBP' }} ticker="TEST" />);
        expect(screen.queryByTestId('fair-value-margin')).toBeNull();
    });

    it('base limitada con inputs estimados y estado vacío que explica', () => {
        const { unmount } = render(<FairValueCard reading={{ ...base, estimated_inputs: ['tax_rate'] }} ticker="TEST" />);
        // Los inputs estimados deciden y se quedan visibles; la base, tras la (i).
        expect(screen.getByTestId('fair-value-card')).toHaveTextContent('Con inputs estimados:');
        expect(screen.getByTestId('fair-value-card')).not.toHaveTextContent('Base limitada');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(document.body).toHaveTextContent('Base limitada');
        unmount();
        render(<FairValueCard reading={{ ...base, value: null, reason: 'Sin tesis ni motor.' }} ticker="TEST" />);
        expect(screen.getByTestId('fair-value-card')).not.toHaveTextContent('no se rellena con el objetivo de analistas');
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(document.body).toHaveTextContent('no se rellena con el objetivo de analistas');
    });

    it('sin cifra, el rango que da el backend se muestra etiquetado como estimado', () => {
        render(<FairValueCard reading={{ ...base, value: null, publishable: false, scenario_range: { low: 90, high: 140 } }} ticker="TEST" />);
        expect(screen.getByTestId('fair-value-range')).toHaveTextContent('Escenarios bajista–alcista: 90,00 US$ – 140,00 US$ · estimado');
    });

    it('muestra el aviso de banda de plausibilidad junto a la cifra (A22)', () => {
        render(<FairValueCard reading={{
            ...base,
            value: 322.04,
            plausibility_warning: {
                code: 'fair_value_far_from_price',
                ratio_to_price: 26.84,
                band: [0.2, 5],
                message_es: 'El valor del DCF es 26,84 veces el precio.',
            },
        }} ticker="PRM" />);
        expect(screen.getByTestId('fair-value-plausibility-warning'))
            .toHaveTextContent('26,84 veces el precio');
    });

    it.each([true, false])('FICHA-13: aviso EN sin prosa del backend (banda válida=%s)', (validBand) => {
        render(<FairValueCard locale="en" reading={{
            ...base,
            plausibility_warning: {
                code: 'fair_value_far_from_price', ratio_to_price: 8,
                band: validBand ? [0.2, 5] : [5, 0.2],
                message_es: 'Texto del motor guardado en castellano.',
            },
        }} ticker="TEST" />);
        const warning = screen.getByTestId('fair-value-plausibility-warning');
        expect(warning).toHaveTextContent(validBand ? '0.2×–5× its reference price' : 'Review this estimate before using it');
        expect(warning).not.toHaveTextContent('castellano');
    });

    it('fuera de banda no pinta margen imposible y lo explica (AMD -779,5 %)', () => {
        render(<FairValueCard reading={{ ...base, value: 11 }} ticker="AMD" livePrice={100} liveCurrency="USD" />);
        expect(screen.queryByTestId('fair-value-margin')).toBeNull();
        expect(screen.getByTestId('fair-value-margin-out-of-band')).toHaveTextContent('0,2x–5x');
        expect(screen.getByTestId('fair-value-card')).not.toHaveTextContent('-780');
    });

    it.each([
        ['es', /la mitad del precio/, '0,2x–5x'],
        ['en', /half the price/, '0.2x–5x'],
    ] as const)('distingue el umbral del margen de la banda general (%s)', (locale, floorReason, generalBand) => {
        const card = (value: number) => <FairValueCard locale={locale} reading={{ ...base, value }} ticker="CRM" livePrice={100} liveCurrency="USD" />;
        const { rerender } = render(card(44));
        expect(screen.queryByTestId('fair-value-margin')).toBeNull();
        expect(screen.getByTestId('fair-value-margin-below-signal-floor')).toHaveTextContent(floorReason);
        expect(screen.getByTestId('fair-value-card')).not.toHaveTextContent(generalBand);
        expect(screen.getByTestId('fair-value-card')).toHaveTextContent('44');
        for (const value of [50, 20]) {
            rerender(card(value));
            expect(screen.queryByTestId('fair-value-margin')).toBeNull();
            expect(screen.getByTestId('fair-value-margin-below-signal-floor')).toHaveTextContent(floorReason);
        }
        for (const value of [19, 501]) {
            rerender(card(value));
            expect(screen.queryByTestId('fair-value-margin')).toBeNull();
            expect(screen.queryByTestId('fair-value-margin-below-signal-floor')).toBeNull();
            expect(screen.getByTestId('fair-value-margin-out-of-band')).toHaveTextContent(generalBand);
        }
        rerender(card(51));
        expect(screen.getByTestId('fair-value-margin')).toBeVisible();
        expect(screen.queryByTestId('fair-value-margin-below-signal-floor')).toBeNull();
    });

    it('sin aviso de banda no pinta la línea de plausibilidad', () => {
        render(<FairValueCard reading={base} ticker="TEST" />);
        expect(screen.queryByTestId('fair-value-plausibility-warning')).toBeNull();
    });
});
