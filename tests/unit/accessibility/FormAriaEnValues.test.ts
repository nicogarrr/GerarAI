import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// Reserva del auditor 1 en la PR de /insider + /research/[ticker]: los
// valores en de estas 3 claves no los pinzaba ningún test (políticos ya tiene
// test en real; identity.verifiedFormAria lo pinza
// ResearchFichaVerifiedFormAria). Los valores es tienen tests de
// comportamiento con locale real.
const enInsider = JSON.parse(readFileSync('lib/i18n/messages/en/insider.json', 'utf8'));
const enResearch = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

describe('valores en de las claves formAria sin test de comportamiento en', () => {
    it('insider.searchFormAria', () => {
        expect(enInsider.searchFormAria).toBe('Search for a ticker');
    });

    it('research.thesisHumanInput.formAria', () => {
        expect(enResearch.thesisHumanInput.formAria).toBe('Add a human assumption');
    });

    it('research.thesisInvalidation.formAria', () => {
        expect(enResearch.thesisInvalidation.formAria).toBe('Add an invalidation criterion');
    });
});
