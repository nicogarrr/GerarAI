import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const markets = readFileSync('components/markets/LiveMarketsPanel.tsx', 'utf8');
const help = readFileSync('components/help/HelpTabs.tsx', 'utf8');
const helpPage = readFileSync('app/(public)/help/page.tsx', 'utf8');
const publicLayout = readFileSync('app/(public)/layout.tsx', 'utf8');

test('Mercados: subpestañas legibles en móvil, sin encoger ni partir etiqueta', () => {
    assert.match(
        markets,
        /min-h-11 min-w-fit shrink-0 flex-none snap-start whitespace-nowrap/,
        'cada etiqueta conserva su ancho y la tira desplaza en vez de apelotonar',
    );
    assert.match(markets, /touch-pan-x overscroll-x-contain/, 'scroll táctil horizontal contenido');
    assert.match(markets, /window\.location\.hash/, 'deep-link /mercados#futuro abre la subpestaña');
    assert.match(markets, /replaceState\(null, '', `#\$\{tab\.key\}`\)/, 'la subpestaña elegida queda en el hash');
});

test('Ayuda: reconoce la sesión con solo un booleano, sin datos de cuenta', () => {
    assert.match(helpPage, /readSessionWhenCookies/, 'mismo mecanismo que el shell público');
    assert.match(helpPage, /signedIn = Boolean\(session\?\.user\)/);
    assert.match(helpPage, /<HelpTabs signedIn=\{signedIn\} \/>/);
    assert.equal(/session\?\.user\.(email|name|id)/.test(helpPage), false, 'no expone datos');
    assert.match(help, /signedIn \? \(/, 'con sesión no avisa de iniciar sesión');
    assert.match(help, /help\.session\.active/, 'confirma la sesión activa en pantalla');
});

test('Ayuda: deep-links abren la pestaña del ancla', () => {
    assert.match(help, /hash\.startsWith\('docs-'\) \? 'api'/);
    assert.match(help, /hash === 'contacto' \? 'community'/);
    assert.match(help, /<Tabs value=\{tab\} onValueChange=\{setTab\}/);
});

test('Ayuda: la versión visible del shell público no regresa', () => {
    assert.match(publicLayout, /<AppVersion \/>/, 'AppVersion sigue visible en páginas públicas');
});
