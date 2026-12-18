import { describe, expect, it } from 'vitest';

import {
  isCommunityDemoAuthor,
  isCommunityDemoBody,
  isCommunityDemoTitle,
} from '@/lib/research/community-demo';

describe('predicado demo/E2E de Comunidad (mismo contrato que el motor)', () => {
  it('autores demo y de prueba, sin cazar nombres reales parecidos', () => {
    expect(isCommunityDemoAuthor('demo_ana')).toBe(true);
    expect(isCommunityDemoAuthor('e2e_ana')).toBe(true);
    expect(isCommunityDemoAuthor('e2e-ana')).toBe(true);
    expect(isCommunityDemoAuthor('E2E_ANA')).toBe(true);
    expect(isCommunityDemoAuthor('demo')).toBe(true);
    expect(isCommunityDemoAuthor('e2e')).toBe(true);
    expect(isCommunityDemoAuthor('@demo_ana')).toBe(true);
    expect(isCommunityDemoAuthor('democracia')).toBe(false);
    expect(isCommunityDemoAuthor('ana_e2e')).toBe(true);
    expect(isCommunityDemoAuthor('prueba_e2e_gerarai')).toBe(true);
    expect(isCommunityDemoAuthor('ana_prueba')).toBe(false);
    expect(isCommunityDemoAuthor('testigo')).toBe(false);
    expect(isCommunityDemoAuthor(null)).toBe(false);
    expect(isCommunityDemoAuthor(undefined)).toBe(false);
  });

  it('títulos [DEMO]/[E2E] y «E2E …», sin cazar la palabra en mitad', () => {
    expect(isCommunityDemoTitle('[DEMO] Tesis de ejemplo')).toBe(true);
    expect(isCommunityDemoTitle('[E2E] Tesis de prueba')).toBe(true);
    expect(isCommunityDemoTitle('E2E flujo de comunidad')).toBe(true);
    expect(isCommunityDemoTitle('E2E: flujo')).toBe(true);
    expect(isCommunityDemoTitle('  [E2E] con espacios')).toBe(true);
    expect(isCommunityDemoTitle('Mi tesis e2e de verdad')).toBe(false);
    expect(isCommunityDemoTitle('Tesis sobre democracia')).toBe(false);
    expect(isCommunityDemoTitle(null)).toBe(false);
  });

  it('cuerpos de foro [DEMO]/[E2E] solo al principio', () => {
    expect(isCommunityDemoBody('[DEMO] Primer comentario')).toBe(true);
    expect(isCommunityDemoBody('[E2E] Comentario de prueba')).toBe(true);
    expect(isCommunityDemoBody('E2E probando el flujo')).toBe(true);
    expect(isCommunityDemoBody('Esto no es [DEMO]')).toBe(false);
    expect(isCommunityDemoBody(null)).toBe(false);
  });
});
