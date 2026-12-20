import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import PublicDemoPage from '@/app/(public)/demo/page';
import en from '@/lib/i18n/messages/en/landing.json';

describe('English public demo signup CTA', () => {
    it.each([['true', en.hero.ctaStart], ['false', en.hero.ctaAccess]])('matches ALLOW_PUBLIC_SIGNUP=%s', (open, label) => {
        vi.stubEnv('NODE_ENV', 'production');
        vi.stubEnv('ALLOW_PUBLIC_SIGNUP', open);
        try {
            render(<PublicDemoPage />);
            expect(screen.getByRole('link', { name: label })).toHaveAttribute('href', '/sign-up?lang=en');
        } finally {
            vi.unstubAllEnvs();
        }
    });
});
