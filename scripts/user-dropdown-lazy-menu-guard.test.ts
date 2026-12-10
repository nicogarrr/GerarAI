import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Rendimiento: el menú de usuario completo (radix-menu + floating-ui,
// ~30-40 KB min) no pertenece al JS de primera carga del shell autenticado:
// UserDropdown muestra un botón plano idéntico y carga el menú con
// next/dynamic (precarga en hover/focus). Un revert a import estático de
// ui/dropdown-menu recolocaría ese peso en TODAS las pantallas autenticadas.
test('UserDropdown carga el menú con next/dynamic, sin radix estático', () => {
    const src = readFileSync('components/UserDropdown.tsx', 'utf8');
    assert.ok(
        src.includes('next/dynamic'),
        'components/UserDropdown.tsx debe cargar el menú con next/dynamic',
    );
    assert.ok(
        src.includes("import(\"@/components/UserDropdownMenu\")") ||
        src.includes("import('@/components/UserDropdownMenu')"),
        'components/UserDropdown.tsx debe importar dinámicamente UserDropdownMenu',
    );
    assert.ok(
        !src.includes('ui/dropdown-menu'),
        'components/UserDropdown.tsx no debe importar ui/dropdown-menu estáticamente (metería radix-menu+floating-ui en el shell)',
    );
});

test('UserDropdown precarga el menú en hover/focus y arma con teclado', () => {
    const src = readFileSync('components/UserDropdown.tsx', 'utf8');
    assert.ok(src.includes('onPointerEnter'), 'precarga on hover');
    assert.ok(src.includes('onFocus'), 'precarga on focus');
    assert.ok(src.includes('onKeyDown'), 'apertura por teclado (Enter/Espacio/flechas)');
});

test('el menú diferido es un componente cliente con el DropdownMenu completo', () => {
    const src = readFileSync('components/UserDropdownMenu.tsx', 'utf8');
    assert.ok(src.includes('DropdownMenu'));
    assert.ok(src.includes('DropdownMenuContent'));
    assert.ok(src.includes('DropdownMenuItem'));
});
