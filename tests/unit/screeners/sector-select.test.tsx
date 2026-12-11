import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import SectorSelect from '@/components/screener/SectorSelect';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

const OPTIONS = [
    { value: 'Information Technology', label: 'Tecnología' },
    { value: 'Health Care', label: 'Salud' },
];

describe('SectorSelect', () => {
    it('navega al sector elegido con el valor GICS codificado (auditorías 9/10/11)', () => {
        render(<SectorSelect options={OPTIONS} value="Information Technology" />);
        fireEvent.change(screen.getByLabelText('screener.sectorFilterLabel'), {
            target: { value: 'Health Care' },
        });
        expect(push).toHaveBeenCalledWith('/screener?sector=Health%20Care', { scroll: false });
    });
});
