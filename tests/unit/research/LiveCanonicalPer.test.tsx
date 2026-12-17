import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { LiveCanonicalPer } from '@/components/research/LiveCanonicalPer';
import { LocaleProvider } from '@/lib/i18n/client';

it.each([
    ['es', 'PER (TTM)', 'No se pudo consultar el PER.', 'N/D', '26,4x'],
    ['en', 'P/E (TTM)', 'P/E could not be retrieved.', 'N/A', '26.4x'],
] as const)('ficha %s: presenta el PER canónico o N/D con el motivo recibido', (locale, label, note, na, formatted) => {
    const row = (value: number | null, explanation: string | null) => <LocaleProvider locale={locale}>
        <LiveCanonicalPer symbol={null} initialValue={value} initialNote={explanation} eps={null} adr={undefined} epsPeriodEndNote={null} />
    </LocaleProvider>;
    const { rerender } = render(row(null, note));
    expect(screen.getByText(label)).toBeVisible();
    expect(screen.getByText(na)).toBeVisible();
    expect(screen.getByText(note)).toBeVisible();
    rerender(row(26.4, null));
    expect(screen.getByText(formatted)).toBeVisible();
    expect(screen.queryByText(note)).not.toBeInTheDocument();
});
