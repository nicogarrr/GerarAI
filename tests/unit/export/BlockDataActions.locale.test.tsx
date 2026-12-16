import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import BlockDataActions from '@/components/research/BlockDataActions';
import { LocaleProvider } from '@/lib/i18n/client';

afterEach(() => vi.unstubAllGlobals());

it.each([
    ['es', 'Copiar para LLM', 'Fuente: SEC · Datos a 2026-12-15', 'clave en Ajustes'],
    ['en', 'Copy for LLM', 'Source: SEC · As of 2026-12-15', 'key in Settings'],
] as const)('copiar el bloque conserva idioma, fuente, fecha y ruta (%s)', async (locale, label, provenance, hint) => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    render(<LocaleProvider locale={locale}>
        <BlockDataActions filename="demo" block={{
            title: 'ACME', headers: ['EPS'], rows: [[12.5]],
            source: 'SEC', asOf: '2026-12-15', apiPath: '/api/v1/companies/ACME',
        }} />
    </LocaleProvider>);
    fireEvent.click(screen.getByRole('button', { name: label }));
    await waitFor(() => expect(writeText).toHaveBeenCalledOnce());
    const [markdown] = writeText.mock.calls[0];
    expect(markdown).toContain('| 12.5 |');
    expect(markdown).toContain(provenance);
    expect(markdown).toContain('API: GET https://gerarai.es/api/v1/companies/ACME');
    expect(markdown).toContain(hint);
    expect(markdown).not.toContain('gerar_live_');
});
