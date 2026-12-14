import { render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import Learn, { generateMetadata as learnMeta } from '@/app/(root)/inversores/aprender/page';
import { InvestorAvatar } from '@/app/(root)/inversores/_components/Avatar';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: 'es' }) }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/inversores/aprender' }));

it('Aprender conecta Biblioteca, Conceptos y Grafo sin recuperar Canales ni Vídeos', async () => {
    render(await Learn());
    const hub = screen.getByRole('navigation', { name: 'Biblioteca' });
    const tabs = within(hub).getAllByRole('link');
    expect(tabs.map((tab) => tab.getAttribute('href'))).toEqual([
        '/knowledge', '/inversores/aprender', '/knowledge-graph',
    ]);
    expect(tabs.filter((tab) => tab.hasAttribute('aria-current'))).toEqual([
        within(hub).getByRole('link', { name: 'Aprender', current: 'page' }),
    ]);
    for (const tab of tabs) expect(tab).toHaveClass('min-h-11');
    expect(screen.getByRole('link', { name: /Conceptos/ })).toHaveAttribute('href', '/inversores/conceptos');
    expect(screen.queryByRole('link', { name: /Canales|Vídeos/ })).not.toBeInTheDocument();
    expect(await learnMeta()).toEqual(expect.objectContaining({
        title: expect.any(String), description: expect.any(String),
    }));
});

it('avatar foto conserva licencia, fallback sin slug ni foto usa iniciales y tamaño', async () => {
    const photo = await InvestorAvatar({ name: 'Warren Buffett', slug: 'buffett', size: 'lg' });
    expect(photo.props.photoSrc).toBe('/investors/buffett.jpg');
    expect(photo.props.photoTitle).toContain('Public domain');
    expect(photo.props.className).toContain('size-16');
    const fallback = await InvestorAvatar({ name: 'Sin foto' });
    expect(fallback.props.photoSrc).toBeUndefined();
    expect(fallback.props.photoTitle).toBeUndefined();
    expect(fallback.props.className).toContain('size-11');
    const unknown = await InvestorAvatar({ name: 'Otro', slug: 'unknown' });
    expect(unknown.props.name).toBe('Otro');
    expect(unknown.props.photoSrc).toBeUndefined();
});
