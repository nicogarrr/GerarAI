import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/**
 * Guard: la nota de tramos del feed insider no puede cortarse en móvil
 * (medido 2026-12-03 a 375px en prod: «5 tramos · precio medio» ocupa 143px
 * y la columna de la tarjeta móvil da ~136px, así que el final se cortaba).
 * La celda de acciones lleva whitespace-nowrap para el número; la nota debe
 * romper explícitamente ese nowrap con whitespace-normal para envolver en
 * dos líneas dentro de la columna. Sin esa clase, la nota vuelve a cortarse.
 */

test('feed insider: la nota de tramos envuelve dentro de la celda nowrap', () => {
    const src = readFileSync('components/insider/InsiderFeed.tsx', 'utf8');
    assert.ok(
        src.includes('<span className="block whitespace-normal text-xs font-normal text-gray-500">{note}</span>'),
        'la nota de tramos necesita whitespace-normal para envolver en la celda nowrap',
    );
});
