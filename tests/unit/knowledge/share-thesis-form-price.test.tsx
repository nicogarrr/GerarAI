/**
 * UI-01 (auditor): la precarga del precio preparado va en el formato del
 * locale y la ida y vuelta es exacta — render → valor del input → parser
 * del servidor (el mismo de CT-02) → los mismos céntimos, sin editar.
 * El placeholder enseña ese mismo formato en cada idioma.
 */
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { LocaleProvider } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import { ShareThesisForm } from '@/components/knowledge/ShareThesisForm';
import { parsePriceEurToCents } from '@/lib/research/community-thesis-input';

vi.mock('@/lib/actions/research-tools.actions', () => ({
    setKnowledgeDocumentVisibilityResult: vi.fn(),
    setKnowledgeDocumentVisibility: vi.fn(),
}));

const CENTS = 90000; // 900,00 €: bajo el tope de precio; separador decimal distinto en es y en

describe.each<[Locale, string, string]>([
    ['es', '900,00', '9,00'],
    ['en', '900.00', '9.00'],
])('precio preparado con locale %s', (locale, expectedValue, expectedPlaceholder) => {
    it('precarga → mismos céntimos al guardar sin editar (ida y vuelta)', () => {
        const { container } = render(
            <LocaleProvider locale={locale}>
                <ShareThesisForm documentId={1} visibility="community" priceCents={CENTS} />
            </LocaleProvider>,
        );
        const input = container.querySelector<HTMLInputElement>('input[name="price_eur"]')!;
        expect(input).toHaveValue(expectedValue);
        expect(input).toHaveAttribute('placeholder', expectedPlaceholder);
        // Ida y vuelta: lo precargado se envía tal cual y el parser del
        // servidor (por locale) lo devuelve a los mismos céntimos.
        expect(parsePriceEurToCents(input.value, locale)).toEqual({ ok: true, value: CENTS });
    });
});
