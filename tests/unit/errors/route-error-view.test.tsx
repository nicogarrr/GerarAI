import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { RouteErrorView } from '@/components/errors/RouteErrorView';
const { report, reload } = vi.hoisted(() => ({ report: vi.fn(), reload: vi.fn() }));
vi.mock('@/lib/reload-page', () => ({ reloadPage: reload }));
vi.mock('@/lib/report-client-error', () => ({ reportClientError: report }));

import { LocaleProvider } from '@/lib/i18n/client';

const view = (error: Error & { digest?: string }, reset = vi.fn()) =>
    render(<LocaleProvider locale="en"><RouteErrorView error={error} reset={reset} /></LocaleProvider>);

let spy: ReturnType<typeof vi.spyOn>;
beforeEach(() => { report.mockReset(); reload.mockReset(); spy = vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => spy.mockRestore());

describe('RouteErrorView', () => {
    it('error genérico: mensaje inesperado, alerta accesible y registro en consola', () => {
        const error = new Error('boom');
        view(error);
        expect(screen.getByRole('alert')).toBeInTheDocument();
        expect(screen.getByText('Something unexpected went wrong. Please try again.')).toBeInTheDocument();
        expect(spy).toHaveBeenCalledWith(error);
        expect(screen.queryByText(/Reference:/)).toBeNull();
    });

    it.each(['fetch failed', 'ECONNREFUSED 127.0.0.1', 'BACKEND_UNAVAILABLE', 'EXTERNAL_API_ERROR x', 'NetworkError when', 'Failed to fetch', 'ETIMEDOUT'])(
        'backend caído (%s) enseña el aviso del motor de datos', (message) => {
            view(new Error(message));
            expect(screen.getByText(/data engine isn't available/)).toBeInTheDocument();
        });

    it('un fallo de hidratación de React no se confunde con backend caído', () => {
        view(new Error('Minified React error #418; fetch failed'));
        expect(screen.getByText('Something unexpected went wrong. Please try again.')).toBeInTheDocument();
        view(new Error('Hydration failed because ... failed to fetch'));
        expect(screen.getAllByText('Something unexpected went wrong. Please try again.')).toHaveLength(2);
    });

    it('informa el error del límite como boundary, una vez por render', () => {
        const error = new Error('boom');
        view(error);
        expect(report).toHaveBeenCalledTimes(1);
        expect(report).toHaveBeenCalledWith(error, 'boundary');
    });

    it('un error sin mensaje cae al caso inesperado', () => {
        view(new Error(''));
        expect(screen.getByText('Something unexpected went wrong. Please try again.')).toBeInTheDocument();
    });

    it('enseña la referencia (digest) solo si existe', () => {
        view(Object.assign(new Error('x'), { digest: 'abc123' }));
        expect(screen.getByText('Reference: abc123')).toBeInTheDocument();
    });

    it('con fallback contextual enlaza además a ese destino (Grafo → Biblioteca, A19)', () => {
        render(<LocaleProvider locale="es"><RouteErrorView error={new Error('x')} reset={vi.fn()} fallback={{ href: '/knowledge', labelKey: 'nav.items.knowledge' }} /></LocaleProvider>);
        expect(screen.getByRole('link', { name: 'Biblioteca' })).toHaveAttribute('href', '/knowledge');
    });

    it('Reintentar llama a reset', () => {
        const reset = vi.fn();
        view(new Error('x'), reset);
        fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
        expect(reset).toHaveBeenCalledOnce();
    });

    it('Reintentar recarga la página además de resetear el boundary (auditoría 7: reset solo no re-disparaba la carga)', () => {
        const reset = vi.fn();
        view(new Error('x'), reset);
        fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
        expect(reset).toHaveBeenCalledOnce();
        expect(reload).toHaveBeenCalledOnce();

    });
});
