import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const markets = readFileSync('components/markets/LiveMarketsPanel.tsx', 'utf8');
const help = readFileSync('components/help/HelpTabs.tsx', 'utf8');
const helpPage = readFileSync('app/(public)/help/page.tsx', 'utf8');
const publicLayout = readFileSync('app/(public)/layout.tsx', 'utf8');

test('Mercados: subpestañas legibles en móvil, sin encoger ni partir etiqueta', () => {
    // Forma vigente (#9383, sin scroll horizontal): las subpestañas envuelven
    // en flex-wrap con objetivos de 48px y etiqueta que puede ocupar dos líneas.
    assert.match(
        markets,
        /TabsList aria-label=\{t\('markets\.metaTitle'\)\} className="flex flex-wrap"/,
        'la tira envuelve en vez de apelotonar',
    );
    assert.match(markets, /TabsTrigger className="min-h-12 flex-1 whitespace-normal px-3 text-base"/, 'subpestañas de 48px legibles');
    assert.match(markets, /window\.location\.hash/, 'deep-link /mercados#futuro abre la subpestaña');
    assert.match(markets, /replaceState\(null, '', `#\$\{tab\.key\}`\)/, 'la subpestaña elegida queda en el hash');
});

test('Ayuda: reconoce la sesión con solo un booleano, sin datos de cuenta', () => {
    assert.match(helpPage, /readSessionWhenCookies/, 'mismo mecanismo que el shell público');
    assert.match(helpPage, /signedIn = Boolean\(session\?\.user\)/);
    assert.match(helpPage, /import \{ SUPPORT_EMAIL_DISPLAY \} from '@\/lib\/config\/support-contact'/);
    // A cliente viajan solo el booleano y el contacto de soporte público.
    assert.match(helpPage, /<HelpTabs signedIn=\{signedIn\} supportEmailDisplay=\{SUPPORT_EMAIL_DISPLAY\} \/>/);
    assert.doesNotMatch(helpPage, /session(?:\?\.|\.)user(?:\?\.|\.)/, 'no expone campos de cuenta');
    assert.match(help, /signedIn \? \(/, 'con sesión no avisa de iniciar sesión');
    assert.match(help, /help\.session\.active/, 'confirma la sesión activa en pantalla');
});

test('Ayuda: deep-links abren la pestaña del ancla', () => {
    assert.match(help, /hash\.startsWith\('docs-'\) \? 'api'/);
    assert.match(help, /hash === 'contacto' \? 'community'/);
    // Forma vigente: callback que también resetea la búsqueda al cambiar de pestaña.
    assert.match(help, /<Tabs[\s\S]{0,120}?onValueChange=\{\(nextTab\) => \{/);
});

test('Ayuda: la versión visible del shell público no regresa', () => {
    assert.match(publicLayout, /<AppVersion \/>/, 'AppVersion sigue visible en páginas públicas');
});
