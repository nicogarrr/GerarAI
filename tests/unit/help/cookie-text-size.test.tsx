import { render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import CookiesPage from '@/app/(public)/cookies/page';
import { createTranslator } from '@/lib/i18n/translate';
import { TEXT_SIZE_COOKIE } from '@/lib/ui/text-size';

const locale = vi.hoisted(() => ({ value: 'es' as 'es' | 'en' }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => createTranslator(locale.value) }));

it.each([['es', 'Recordar el tamaño de letra elegido', '1 año'], ['en', 'Remember the selected text size', '1 year']] as const)('documents the text-size cookie and actual lifetime (%s)', async (language, purpose, duration) => {
    locale.value = language;
    render(await CookiesPage());
    const label = screen.getByRole('rowheader', { name: TEXT_SIZE_COOKIE });
    const row = within(label.closest('tr')!);
    expect(row.getByText(purpose)).toBeVisible();
    expect(row.getByText(duration)).toBeVisible();
});
