import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import AccessibilityForm from '@/components/settings/AccessibilityForm';
import { ACCESSIBILITY_STORAGE_KEY } from '@/lib/ui/accessibility-preferences';

describe('AccessibilityForm', () => {
    it('confirma que el cambio se guarda en este aparato', () => {
        window.localStorage.removeItem(ACCESSIBILITY_STORAGE_KEY);
        render(<AccessibilityForm />);
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        fireEvent.click(screen.getByLabelText('Más contraste'));
        expect(screen.getByRole('status')).toHaveTextContent('Guardado en este aparato.');
        expect(window.localStorage.getItem(ACCESSIBILITY_STORAGE_KEY)).toContain('"contrast":"more"');
        // Las pistas explicativas viven en la (i) del hub, no entre controles.
        expect(screen.queryByText(/aclara el texto secundario/)).not.toBeInTheDocument();
    });
});
