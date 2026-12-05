import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/auth.json';
import es from '@/lib/i18n/messages/es/auth.json';

// El alta con un email YA registrado devuelve la misma respuesta que un alta
// nueva (anti-enumeracion de better-auth, autoSignIn=false). La pantalla que
// la sigue no puede afirmar "cuenta creada": engañaria al dueño real del email
// y delataria la diferencia si algun dia cambiase el texto de un solo caso.
describe('pantalla tras el alta: texto neutro', () => {
    const copies = [
        ['es', es.pendingAccount, /cuenta creada/i, /si el email es nuevo/i, /no se ha creado otra/i],
        ['en', en.pendingAccount, /account created/i, /if the email is new/i, /no new one was created/i],
    ] as const;
    for (const [lang, c, forbidden, conditional, existing] of copies) {
        it(`${lang}: no afirma que la cuenta se creo y cubre el caso de cuenta existente`, () => {
            expect(c.pendingTitle).not.toMatch(forbidden);
            expect(c.pendingBody).not.toMatch(forbidden);
            expect(c.pendingBody).toMatch(conditional);
            expect(c.pendingBody).toMatch(existing);
            expect(c.pendingHint).not.toMatch(forbidden);
        });
    }
    it('es y en dicen lo mismo en estructura: ambos condicionales', () => {
        expect(es.pendingAccount.pendingTitle).toBe('Solicitud recibida');
        expect(en.pendingAccount.pendingTitle).toBe('Request received');
    });
});
