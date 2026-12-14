import { Suspense } from 'react';
import { act, render, screen } from '@testing-library/react';
import { beforeEach, expect, test, vi } from 'vitest';

const skippedUse = 'This library called use() to suspend in a previous render but did not call use() when it finished.';
const state = vi.hoisted(() => ({
    spanish: false, english: false,
    finishSpanish: () => {}, finishEnglish: () => {},
    reads: [] as unknown[], loads: [] as string[],
}));
vi.mock('react', async (importOriginal) => {
    const actual = await importOriginal<typeof import('react')>();
    return { ...actual, use: (...args: Parameters<typeof actual.use>) => {
        state.reads.push(args[0]);
        return actual.use(...args);
    } };
});
vi.mock('#i18n-en-compact', () => ({
    loadCompactEnglish: () => new Promise<void>((resolve) => {
        state.loads.push('en');
        state.finishEnglish = resolve;
    }),
}));
vi.mock('@/lib/i18n/messages/index.ts', () => ({
    I18N_AREAS: ['common', 'brain'],
    hasSpanishAreas: () => state.spanish,
    hasEnglishMessages: () => state.english,
    loadSpanishAreas: () => new Promise<void>((resolve) => {
        state.loads.push('es');
        state.finishSpanish = () => { state.spanish = true; resolve(); };
    }),
    registerCompactEnglish: () => { state.english = true; },
    getSpanishRecoveryVersion: () => 0,
    subscribeSpanishRecovery: () => () => {},
}));

beforeEach(() => {
    vi.resetModules(); // una caché de LocaleProvider por carga en frío
    state.spanish = state.english = false;
    state.reads.length = state.loads.length = 0;
});

test.each(['es', 'en'] as const)('la hidratación de %s conserva el HTML sin saltarse use()', async (locale) => {
    const { LocaleProvider } = await import('@/lib/i18n/client');
    const errors = vi.spyOn(console, 'error');
    const container = document.body.appendChild(document.createElement('div'));
    container.innerHTML = '<p>Ready</p>';
    const server = container.firstChild;
    await act(async () => {
        render(<LocaleProvider locale={locale}><p>Ready</p></LocaleProvider>, { container, hydrate: true });
    });
    const suspendedReads = state.reads.length;
    expect(suspendedReads).toBeGreaterThan(0);
    await act(async () => {
        state.finishSpanish();
        if (locale === 'en') state.finishEnglish();
    });
    expect(container.firstChild).toBe(server);
    expect(errors.mock.calls.flat().join('\n')).not.toContain(skippedUse);
    expect(state.reads.length).toBeGreaterThan(suspendedReads);
    expect(new Set(state.reads).size).toBe(1);
});

test.each([
    { locale: 'es', order: ['es'] },
    { locale: 'en', order: ['es', 'en'] },
    { locale: 'en', order: ['en', 'es'] },
] as const)('carga en frío de $locale: misma promesa al completar $order', async ({ locale, order }) => {
    const { LocaleProvider } = await import('@/lib/i18n/client');
    const errors = vi.spyOn(console, 'error');
    await act(async () => {
        render(<Suspense fallback={<p>Loading locale</p>}><LocaleProvider locale={locale}><p>Ready</p></LocaleProvider></Suspense>);
    });
    let suspendedReads = 0;
    for (const language of order) {
        expect(screen.getByText('Loading locale')).toBeInTheDocument();
        expect(screen.queryByText('Ready')).not.toBeInTheDocument();
        suspendedReads = state.reads.length;
        const finish = language === 'es' ? state.finishSpanish : state.finishEnglish;
        await act(async () => { finish(); });
    }
    expect(await screen.findByText('Ready')).toBeInTheDocument();
    const log = errors.mock.calls.flat().join('\n');
    expect(log).not.toContain(skippedUse);
    expect(log).not.toContain('uncached promise');
    // React puede deduplicar el aviso. El reintento final también debe leer
    // el mismo recurso que suspendió, no saltárselo porque ya esté cargado.
    expect(state.reads.length).toBeGreaterThan(suspendedReads);
    expect(new Set(state.reads).size).toBe(1);
    expect(state.loads).toEqual(locale === 'es' ? ['es'] : ['es', 'en']);
});

test('los diccionarios ya presentes no crean una promesa ni suspenden', async () => {
    state.spanish = state.english = true;
    const { LocaleProvider } = await import('@/lib/i18n/client');
    const view = render(<LocaleProvider locale="es"><p>Listo</p></LocaleProvider>);
    expect(screen.getByText('Listo')).toBeInTheDocument();
    view.rerender(<LocaleProvider locale="en"><p>Ready</p></LocaleProvider>);
    expect(screen.getByText('Ready')).toBeInTheDocument();
    expect(state.reads).toEqual([]);
    expect(state.loads).toEqual([]);
});
