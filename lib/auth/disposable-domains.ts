/**
 * Dominios de correo desechable conocidos (lista local, sin llamadas de red ni
 * coste). No es exhaustiva: es una barrera barata, no la unica (ver
 * lib/auth/signup-gate.ts). Anadir un dominio aqui lo bloquea tambien en
 * subdominios.
 */
export const DISPOSABLE_EMAIL_DOMAINS: ReadonlySet<string> = new Set([
    '10minutemail.com', '10minutemail.net', '10minutemail.org', '20minutemail.com', '33mail.com',
    'anonbox.net', 'burnermail.io', 'byom.de', 'cock.li', 'dispostable.com', 'dropmail.me',
    'emailondeck.com', 'fakeinbox.com', 'fakemail.net', 'fakemailgenerator.com', 'filzmail.com',
    'getairmail.com', 'getnada.com', 'guerrillamail.biz', 'guerrillamail.com', 'guerrillamail.de',
    'guerrillamail.net', 'guerrillamail.org', 'guerrillamailblock.com', 'harakirimail.com',
    'inboxbear.com', 'inboxkitten.com', 'incognitomail.com', 'jetable.org', 'mail-temporaire.fr',
    'mailcatch.com', 'maildrop.cc', 'mailforspam.com', 'mailinator.com', 'mailinator.net',
    'mailinator2.com', 'mailnesia.com', 'mailnull.com', 'mailsac.com', 'mailtemp.info',
    'mintemail.com', 'moakt.com', 'mohmal.com', 'mt2015.com', 'mytemp.email', 'mytrashmail.com',
    'nada.email', 'nowmymail.com', 'sharklasers.com', 'spam4.me', 'spamavert.com', 'spambog.com',
    'spamgourmet.com', 'spamhere.eu', 'spaml.com', 'temp-mail.io', 'temp-mail.org', 'tempail.com',
    'tempinbox.com', 'tempmail.com', 'tempmail.net', 'tempmail.plus', 'tempmailo.com',
    'tempr.email', 'throwawaymail.com', 'tmail.ws', 'tmpmail.net', 'tmpmail.org', 'trashmail.com',
    'trashmail.de', 'trashmail.net', 'trbvm.com', 'wegwerfmail.de', 'yopmail.com', 'yopmail.fr',
    'yopmail.net', 'zetmail.com', 'grr.la', 'pokemail.net', 'owlymail.com', 'luxusmail.org',
    'emailfake.com', 'email-fake.com', 'crazymailing.com', 'cuvox.de', 'discard.email',
    'discardmail.com', 'easytrashmail.com', 'e4ward.com', 'getonemail.com', 'gishpuppy.com',
    'mailmoat.com', 'mailtothis.com', 'mvrht.net', 'objectmail.com', 'proxymail.eu',
    'rcpt.at', 'safetymail.info', 'sneakemail.com', 'sogetthis.com', 'soodonims.com',
    'spamex.com', 'spamfree24.org', 'tafmail.com', 'teleworm.us', 'dayrep.com', 'armyspy.com',
    'einrot.com', 'fleckens.hu', 'gustr.com', 'jourrapide.com', 'rhyta.com', 'superrito.com',
]);
