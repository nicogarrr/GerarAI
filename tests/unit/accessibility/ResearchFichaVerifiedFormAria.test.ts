import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// /research/[ticker]: el formulario server-action que abre (y crea) la ficha
// verificada convive en la página con los formularios de supuesto humano y de
// criterios de invalidación. Sin nombre accesible no se expone como landmark
// «form» (mismo arreglo que #6627 en /security). La página es un server
// component pesado de renderizar en jsdom: el pin es estructural, patrón de
// ResearchInsiderTapTargets.
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

describe('ficha /research/[ticker]: nombre accesible del formulario de ficha verificada', () => {
    it('el form lleva aria-label con la clave research.identity.verifiedFormAria', () => {
        expect(page).toContain("aria-label={t('research.identity.verifiedFormAria')}");
    });

    it('la clave existe en es y en', () => {
        expect(es.identity.verifiedFormAria).toBe('Abrir la ficha verificada');
        expect(en.identity.verifiedFormAria).toBe('Open the verified profile');
    });
});
