/**
 * Guard Comunidad sin duplicados (2026-12-16): cada perfil, lista y
 * destino aparece una sola vez en la pantalla, y las explicaciones van
 * en la (i), no como párrafos bajo cada tarjeta.
 *
 * - Descubrir inversores no repite a quien ya sigues (va en Seguidos)
 *   ni tu propio perfil; el vacío tras filtrar no se anuncia como
 *   «nadie ha abierto su perfil».
 * - La biblioteca de listas no repite las tuyas (van en Tus listas) y
 *   una subsección vacía junto a la otra con contenido no se pinta.
 * - La sección tranquila no repite Cartas/Aprender/Inversores: ya van
 *   en el acordeón del lateral.
 * - Copiar cartera, pesos de la cartera pública y canales de aviso:
 *   explicación en la (i) junto al botón/título.
 * - Perfil inversor sin contadores a cero.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-sin-duplicados-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('descubrir inversores: sin seguidos ni perfil propio duplicados', () => {
  const panel = source('components/research/InvestorProfilePanel.tsx');
  assert.match(panel, /discover\.filter\(\(profile\) => !profile\.mine && !followedNames\?\.has\(profile\.username\)\)/);
  assert.match(panel, /discoverRows\.map\(\(profile\)/);
  // Solo el vacío real anuncia discoverEmpty; el filtrado, silencio.
  assert.match(panel, /Array\.isArray\(discover\) && discover\.length === 0 \? \(/);
  // «Nace privada» una vez: la nota se calla cuando el vacío ya lo dice.
  assert.match(panel, /!\(Array\.isArray\(discover\) && discover\.length === 0\) && \(/);
});

test('listas compartidas: la biblioteca no repite las tuyas ni anuncia vacíos', () => {
  const panel = source('components/research/SharedListsPanel.tsx');
  assert.match(panel, /library\.filter\(\(list\) => !list\.mine\)/);
  assert.match(panel, /libraryRows\.map\(\(list\)/);
  assert.match(panel, /const hideMine =/);
  assert.match(panel, /const hideLibrary =/);
  // En tus listas no va «de @ti»; el recorte a 8 símbolos se declara.
  assert.match(panel, /\{!list\.mine && list\.author && \(/);
  assert.match(panel, /total > 8 \? ` · \+\$\{f\.formatNumber\(total - 8\)\}` : ''/);
});

test('comunidad tranquila sin navegación duplicada', () => {
  const hub = source('app/(root)/comunidad/page.tsx');
  assert.doesNotMatch(hub, /HubChildren/); // sin subnav duplicada del lateral
  assert.doesNotMatch(hub, /community-quiet-reading/);
  assert.doesNotMatch(hub, /hubQuietReading/);
});

test('explicaciones en la (i), no en párrafos bajo la tarjeta', () => {
  const panel = source('components/research/InvestorProfilePanel.tsx');
  assert.match(panel, /<InfoTip label=\{t\('research\.investorProfile\.copy'\)\}>\s*<p>\{t\('research\.investorProfile\.copyNote'\)\}<\/p>/);
  const profile = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  assert.match(profile, /<InfoTip label=\{t\('research\.investorProfile\.portfolioTitle'\)\}>\s*<p>\{t\('research\.investorProfile\.portfolioNote'\)\}<\/p>/);
  assert.doesNotMatch(profile, /className="mt-3 text-sm text-gray-400">\s*\{t\('research\.investorProfile\.portfolioNote'\)\}/);
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /<InfoTip label=\{t\('research\.communityTheses\.notificationsTitle'\)\}>\s*<p>\{t\('research\.communityTheses\.notificationsChannels'\)\}<\/p>/);
});

test('perfil inversor sin contadores a cero', () => {
  const profile = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  assert.match(profile, /profile\.followers > 0 \? t\('research\.investorProfile\.followers'/);
  assert.match(profile, /profile\.following_count > 0 \? t\('research\.investorProfile\.followingCount'/);
  assert.match(profile, /\.filter\(Boolean\)\.join\(' · '\)/);
});
