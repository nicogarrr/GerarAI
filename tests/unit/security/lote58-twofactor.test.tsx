import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/auth.actions', () => ({
    enableTwoFactorTotp: vi.fn(), activateTwoFactorTotp: vi.fn(), disableTwoFactor: vi.fn(),
}));
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// El chunk del QR nunca resuelve: dynamic() queda mostrando su fallback.
// Se invoca el `loading` real de TwoFactorSettings (linea 22).
vi.mock('next/dynamic', () => ({
    default: (_loader: unknown, opts: { loading: () => React.ReactNode }) => {
        const Loading = opts.loading;
        return function PendingQr() { return <Loading />; };
    },
}));

import { fireEvent } from '@testing-library/react';
import TwoFactorSettings from '@/components/security/TwoFactorSettings';
import { enableTwoFactorTotp } from '@/lib/actions/auth.actions';

const enable = vi.mocked(enableTwoFactorTotp);

beforeEach(() => {
    vi.clearAllMocks();
    enable.mockResolvedValue({
        success: true,
        data: { totpURI: 'otpauth://totp/unit-test?secret=synthetic', backupCodes: ['synthetic-backup-a'] },
    });
});

describe('TwoFactorSettings (lote 58): fallback del QR mientras carga el chunk', () => {
    it('mientras qrcode.react no resuelve se ve un placeholder aria-hidden con pulso, no un QR roto', async () => {
        render(<TwoFactorSettings initiallyEnabled={false} />);
        fireEvent.change(screen.getByLabelText('security.twoFactor.passwordLabel'), { target: { value: 'synthetic-test-input' } });
        fireEvent.click(screen.getByRole('button', { name: 'security.twoFactor.enable' }));
        await waitFor(() => expect(screen.getByText('synthetic-backup-a')).toBeInTheDocument());
        const placeholder = document.querySelector('span[aria-hidden="true"].animate-pulse');
        expect(placeholder).not.toBeNull();
        expect(placeholder?.className).toContain('h-[160px]');
        expect(placeholder?.className).toContain('w-[160px]');
    });
});
