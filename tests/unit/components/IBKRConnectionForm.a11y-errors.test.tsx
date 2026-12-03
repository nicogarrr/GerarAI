import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import IBKRConnectionForm from '@/components/settings/IBKRConnectionForm';
import type { IBKRConnection } from '@/lib/actions/ibkr-settings.actions';

const connect = vi.fn();
const sync = vi.fn();
const disconnect = vi.fn();
vi.mock('@/lib/actions/ibkr-settings.actions', () => ({
    connectIBKR: (...args: unknown[]) => connect(...args),
    syncIBKR: () => sync(),
    disconnectIBKR: () => disconnect(),
}));

const empty: IBKRConnection = { connected: false, account_id: null, query_id: null, status: 'not_connected', message: 'Sin conectar', complete_query: false, last_attempt_at: null, last_success_at: null, statement_date: null };
const active: IBKRConnection = { ...empty, connected: true, account_id: 'U1234567', query_id: '12345', status: 'connected', message: 'Conectado' };

beforeEach(() => { connect.mockReset(); sync.mockReset(); disconnect.mockReset(); });

function fillAndConnect() {
    render(<IBKRConnectionForm initial={empty} />);
    fireEvent.change(screen.getByLabelText('Token Flex'), { target: { value: '1234567890' } });
    fireEvent.change(screen.getByLabelText('Query ID'), { target: { value: '12345' } });
    fireEvent.change(screen.getByLabelText('Cuenta IBKR'), { target: { value: 'U1234567' } });
    fireEvent.submit(screen.getByRole('form', { name: 'Conectar IBKR' }));
}

describe('IBKR: errores accesibles', () => {
    it('una verificación rechazada se anuncia como alerta, se enlaza al token y devuelve el foco', async () => {
        connect.mockResolvedValue({ ok: false, message: 'Cuenta incorrecta' });
        fillAndConnect();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Cuenta incorrecta');
        const token = screen.getByLabelText('Token Flex');
        expect(token.getAttribute('aria-describedby')).toBe(alert.id);
        await waitFor(() => expect(token).toHaveFocus());
        expect(screen.queryByRole('status')?.textContent ?? '').not.toContain('Cuenta incorrecta');
    });

    it('un fallo de red al conectar también es alerta y devuelve el foco al token', async () => {
        connect.mockRejectedValue(new Error('x'));
        fillAndConnect();
        const alert = await screen.findByRole('alert');
        expect(screen.getByLabelText('Token Flex').getAttribute('aria-describedby')).toBe(alert.id);
        await waitFor(() => expect(screen.getByLabelText('Token Flex')).toHaveFocus());
    });

    it('un reintento correcto quita la alerta y el enlace', async () => {
        connect.mockResolvedValueOnce({ ok: false, message: 'Cuenta incorrecta' });
        fillAndConnect();
        await screen.findByRole('alert');
        connect.mockResolvedValueOnce({ ok: true, connection: active });
        sync.mockResolvedValue({ ok: true, connection: { ...active, message: 'Sincronizado' } });
        fireEvent.change(screen.getByLabelText('Token Flex'), { target: { value: '1234567890' } });
        fireEvent.submit(screen.getByRole('form', { name: 'Conectar IBKR' }));
        await waitFor(() => expect(sync).toHaveBeenCalledOnce());
        await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
        expect(screen.getByRole('status')).toHaveTextContent('Sincronizado');
    });

    it('un fallo al sincronizar es alerta, no estado cortés', async () => {
        sync.mockResolvedValue({ ok: false, message: 'IBKR no responde' });
        render(<IBKRConnectionForm initial={active} />);
        fireEvent.click(screen.getByRole('button', { name: /sincronizar/i }));
        expect(await screen.findByRole('alert')).toHaveTextContent('IBKR no responde');
    });

    it('un fallo de red al sincronizar o al desconectar es alerta', async () => {
        sync.mockRejectedValue(new Error('x'));
        render(<IBKRConnectionForm initial={active} />);
        fireEvent.click(screen.getByRole('button', { name: /sincronizar/i }));
        expect(await screen.findByRole('alert')).toBeInTheDocument();
    });

    it('un fallo de red al desconectar es alerta', async () => {
        disconnect.mockRejectedValue(new Error('x'));
        render(<IBKRConnectionForm initial={active} />);
        fireEvent.click(screen.getByRole('button', { name: 'Desconectar' }));
        fireEvent.click(screen.getByRole('button', { name: 'Confirmar desconexión' }));
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/desconectar|disconnect|No se pudo/i));
        expect(document.getElementById('ibkr-message')).not.toBeNull();
    });

    it('el progreso y el éxito siguen siendo estado cortés', async () => {
        sync.mockResolvedValue({ ok: true, connection: { ...active, message: 'Sincronizado' } });
        render(<IBKRConnectionForm initial={active} />);
        fireEvent.click(screen.getByRole('button', { name: /sincronizar/i }));
        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Sincronizado'));
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('no roba el foco al montar el formulario', () => {
        render(<IBKRConnectionForm initial={empty} />);
        expect(screen.getByLabelText('Token Flex')).not.toHaveFocus();
    });

    it('el foco al token se pide una sola vez por fallo, no tras cada ciclo', async () => {
        connect.mockResolvedValueOnce({ ok: false, message: 'Cuenta incorrecta' });
        fillAndConnect();
        await waitFor(() => expect(screen.getByLabelText('Token Flex')).toHaveFocus());
        const queryField = screen.getByLabelText('Query ID');
        queryField.focus();
        connect.mockResolvedValueOnce({ ok: true, connection: empty });
        sync.mockResolvedValue({ ok: true, connection: empty });
        fireEvent.change(screen.getByLabelText('Token Flex'), { target: { value: '1234567890' } });
        queryField.focus();
        fireEvent.submit(screen.getByRole('form', { name: 'Conectar IBKR' }));
        await waitFor(() => expect(sync).toHaveBeenCalledOnce());
        await waitFor(() => expect(screen.getByLabelText('Token Flex')).not.toBeDisabled());
        expect(screen.getByLabelText('Token Flex')).not.toHaveFocus();
    });

    it('el progreso de un reintento de sincronizar tras un fallo no es alerta', async () => {
        sync.mockResolvedValueOnce({ ok: false, message: 'IBKR no responde' });
        render(<IBKRConnectionForm initial={active} />);
        fireEvent.click(screen.getByRole('button', { name: /sincronizar/i }));
        await screen.findByRole('alert');
        sync.mockReturnValueOnce(new Promise(() => {}));
        fireEvent.click(screen.getByRole('button', { name: /sincronizar/i }));
        await waitFor(() => expect(sync).toHaveBeenCalledTimes(2));
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByRole('status')).toBeInTheDocument();
    });

    it('el progreso de un reintento de conectar tras un fallo no es alerta', async () => {
        connect.mockResolvedValueOnce({ ok: false, message: 'Cuenta incorrecta' });
        fillAndConnect();
        await screen.findByRole('alert');
        connect.mockReturnValueOnce(new Promise(() => {}));
        fireEvent.change(screen.getByLabelText('Token Flex'), { target: { value: '1234567890' } });
        fireEvent.submit(screen.getByRole('form', { name: 'Conectar IBKR' }));
        await waitFor(() => expect(connect).toHaveBeenCalledTimes(2));
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByRole('status')).toBeInTheDocument();
    });

    it('sincronización fallida y luego desconexión correcta: el éxito no sale como alerta', async () => {
        sync.mockResolvedValueOnce({ ok: false, message: 'IBKR no responde' });
        disconnect.mockResolvedValueOnce({ ok: true, connection: { ...empty, message: 'Desconectado' } });
        render(<IBKRConnectionForm initial={active} />);
        fireEvent.click(screen.getByRole('button', { name: /sincronizar/i }));
        await screen.findByRole('alert');
        fireEvent.click(screen.getByRole('button', { name: 'Desconectar' }));
        fireEvent.click(screen.getByRole('button', { name: 'Confirmar desconexión' }));
        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Desconectado'));
        expect(screen.queryByRole('alert')).toBeNull();
    });
});
