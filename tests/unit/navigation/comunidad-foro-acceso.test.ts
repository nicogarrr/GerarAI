import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const src = (path: string) => readFileSync(join(process.cwd(), path), 'utf8');

// Nicolás, 2026-12-14: tocar la viñeta de mensaje de una tarjeta de
// Comunidad no hacía nada, el buscador de ticker no autorrellenaba y la
// banda del notch dejaba ver el contenido detrás de la isla dinámica.
describe('Comunidad: acceso al foro, autorrelleno y notch', () => {
  it('toda la cabecera de la tarjeta (ticker, viñeta y estado) abre el foro', () => {
    const page = src('app/(root)/comunidad/page.tsx');
    expect(page).toContain('data-testid="community-watchlist-forum-link"');
    const link = page.slice(page.indexOf('community-watchlist-forum-link'));
    // La viñeta y el estado van DENTRO del enlace, no como icono suelto.
    expect(link.indexOf('<MessageCircle')).toBeLessThan(link.indexOf('</Link>'));
    expect(link.indexOf('hubNoPosts')).toBeLessThan(link.indexOf('</Link>'));
  });

  it('el salto al foro reutiliza el buscador con autocompletado y abre al elegir', () => {
    const jump = src('components/research/CommunityHubJump.tsx');
    expect(jump).toContain("from '@/components/search/TickerSearchInput'");
    expect(jump).toContain('<TickerSearchInput');
    expect(jump).toContain('onSelect={(stock) => openForum(stock.symbol)}');
    expect(jump).toContain('onEnterWithoutResults={openForum}');
    // Desplegable hacia abajo: con el teclado del iPhone no abre hacia arriba.
    expect(jump).toContain('dropdownSide="bottom"');
  });

  it('la banda del notch es opaca y reserva el safe-area superior', () => {
    const css = src('app/globals.css');
    const shell = css.slice(css.indexOf('.shell-sticky {'));
    const block = shell.slice(0, shell.indexOf('}'));
    expect(block).toContain('padding-top: env(safe-area-inset-top, 0px)');
    expect(block).toContain('background-color: var(--color-surface-0)');
    expect(block).not.toContain('0.85');
  });
});
