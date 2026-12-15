/**
 * Guard: comunidad social sobre tesis subidas + MCP autoservicio.
 *
 * Decisión de privacidad del perfil inversor: sigue siendo solo para
 * miembros (sesión obligatoria), noindex, y solo existe si el titular
 * hace opt-in explícito. Nada de perfil SEO público por defecto.
 *
 * Ejecución: node --experimental-strip-types --test scripts/comunidad-social-mcp-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const profile = readFileSync('app/(root)/comunidad/inversor/[username]/page.tsx', 'utf8');
const routes = readFileSync('data-engine/app/api/routes/community_theses.py', 'utf8');
const mcpRoute = readFileSync('data-engine/app/api/routes/mcp_readonly.py', 'utf8');
const component = readFileSync('components/research/CommunityTheses.tsx', 'utf8');

describe('comunidad social y MCP autoservicio', () => {
  it('perfil inversor: solo miembros, noindex, opt-in del titular', () => {
    assert.ok(profile.includes('requireAuthenticatedUser'), 'exige sesión');
    assert.ok(profile.includes('index: false'), 'noindex');
    assert.ok(profile.includes('follow: false'), 'nofollow');
  });

  it('tesis subidas: comentarios, likes, fork y bandeja', () => {
    for (const path of ['/comments', '/like', '/fork', '/notifications']) {
      assert.ok(routes.includes(path), `ruta ${path}`);
    }
    assert.ok(component.includes('toggleCommunityThesisLike'), 'UI like');
    assert.ok(component.includes('forkCommunityThesis'), 'UI fork');
    assert.ok(component.includes('commentCommunityThesis'), 'UI comentarios');
  });

  it('MCP: clave de usuario con scopes, sin tenant fijo de operador', () => {
    assert.ok(mcpRoute.includes('gerar_live_'), 'clave de usuario');
    assert.ok(mcpRoute.includes('scopes=scopes'), 'scopes de la clave');
    assert.ok(!mcpRoute.includes('_portfolio_tenant(settings)'), 'sin tenant fijo cartera');
    assert.ok(!mcpRoute.includes('_account_tenant(settings)'), 'sin tenant fijo cuenta');
  });
});
