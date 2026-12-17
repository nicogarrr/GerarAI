/**
 * Toda route handler de app/api exige sesión: sin ella responde 401 antes de
 * validar entrada, leer parámetros o llamar al backend. La excepción es el
 * catch-all de better-auth, que es quien abre la sesión.
 * Ejecución: node --experimental-strip-types --test scripts/api-routes-auth-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const API = join(root, 'app', 'api');
// Excepciones documentadas:
// - auth catch-all: es quien abre la sesión.
// - calendar-feed: feed ICS público por token opaco (las apps de calendario
//   no tienen sesión); sus propiedades se auditan en el describe de abajo.
// - health: sonda de vida pública a propósito (balanceador y monitorización);
//   respuesta constante sin sesión, DB, secretos ni llamadas a terceros.
// - readiness, backend-status y health/data-sources: sondas públicas de
//   observabilidad (A13/A14) para monitores externos sin sesión; respuesta
//   reconstruida con lista blanca y coalescing/caché de 5 s
//   (lib/system/public-probe-cache). Sus propiedades se auditan abajo.
//   (A15: faltaban en esta lista y el guard llevaba en rojo en main —
//   7 fallos —, con lo que dejó de ser señal.)
// - client-errors: relé público de errores del navegador al backend (que es público
//   a propósito: sendBeacon no lleva firma); sin sesión, cookies ni datos de vuelta,
//   tope de 8 KB. Sus propiedades se auditan en el describe de abajo.
// - [...rest]: 404 de rutas de API inexistentes; respuesta constante que no
//   revela nada, y exigir sesión diría 401 de algo que ni existe.
// - telegram/link-proof: relay público de vinculación Telegram; la
//   autenticación ES la firma HMAC del cuerpo con el secreto compartido
//   (la verifica el backend), no una cookie. Proxy puro: reenvía cuerpo y
//   cabeceras X-Asistenta-* intactos, tope de 8 KB.
// - admin/approvals y admin/approvals/decide: Nico llega desde el correo, sin
//   sesión; los protege el token HMAC de un solo uso firmado con
//   BETTER_AUTH_SECRET (ver lib/auth/account-approval.ts), no una cookie.
//   Sus propiedades se auditan en el describe de abajo.
// - admin/signup-gate y admin/signup-gate/auto-approved: kill switch y
//   revocación de la puerta de altas; los protege un Bearer con alcance
//   `gate` firmado con BETTER_AUTH_SECRET (denyGateAdmin en
//   lib/auth/signup-gate-admin.ts: 401 + límite de intentos 429), no una
//   cookie de sesión. Sus propiedades se auditan en el describe de abajo.
// - analytics: ingesta de la analítica agregada propia (beacon del
//   navegador, sin sesión posible ni deseable: un contador con sesión
//   reidentificaría). Apagada por defecto (204 sin guardar nada), tope
//   512 B, freno anti-abuso por IP hasheada en memoria y lista blanca
//   {event, path} sin PII (lib/analytics/aggregate.ts). Sus propiedades
//   se auditan abajo.
// - billing/webhook: Stripe no tiene sesión; la autenticación ES la firma
//   del webhook (HMAC sobre el cuerpo crudo, tolerancia 5 min, comparación
//   en tiempo constante en lib/billing/stripe.ts). Con el cobro apagado o
//   sin secreto responde 503 para que Stripe reintente. Sus propiedades
//   se auditan abajo.
// - asistenta/{tesis,cartera,alertas,resumen}: relay de lectura de
//   Asistenta, hermano del de telegram/link-proof; la autenticación ES la
//   firma HMAC v2 (método+ruta) que verifica el backend tras su flag
//   ASISTENTA_LECTURA_ENABLED (apagado por defecto: sin firma 401, con
//   firma y flag apagado 404). El relay solo reenvía las dos cabeceras de
//   firma, nunca cookie ni Authorization. Sus propiedades se auditan abajo.
const PUBLIC_ROUTES = new Set([
    'app/api/auth/[...all]/route.ts',
    'app/api/calendar-feed/[token]/route.ts',
    'app/api/health/route.ts',
    'app/api/readiness/route.ts',
    'app/api/backend-status/route.ts',
    'app/api/health/data-sources/route.ts',
    'app/api/client-errors/route.ts',
    'app/api/telegram/link-proof/route.ts',
    'app/api/[...rest]/route.ts',
    'app/api/admin/approvals/route.ts',
    'app/api/admin/approvals/decide/route.ts',
    'app/api/admin/signup-gate/route.ts',
    'app/api/admin/signup-gate/auto-approved/route.ts',
    'app/api/analytics/route.ts',
    'app/api/billing/webhook/route.ts',
    'app/api/asistenta/tesis/route.ts',
    'app/api/asistenta/cartera/route.ts',
    'app/api/asistenta/alertas/route.ts',
    'app/api/asistenta/resumen/route.ts',
    // Contrato API key (separado del de sesion, Ola0 G2): mcp y v1 son
    // relays sin sesion; la autenticacion ES la clave del usuario
    // (Bearer/X-API-Key) que valida el backend fail-closed. Propiedades
    // auditadas en su describe de abajo.
    'app/api/mcp/route.ts',
    'app/api/v1/[...path]/route.ts',
    // support/feedback: /help es publica y exigir sesion dejaba fuera a
    // quien tiene un problema de acceso; sesion opcional + correo de
    // respuesta, tras flag y SMTP, con honeypot y limite diario.
    'app/api/support/feedback/route.ts',
    // internal/community-alias-sync (BCT-05, #9881+#9884): canal interno
    // scheduler->Next, no sesion de usuario; la autenticacion ES la firma
    // HMAC con clave dedicada y nonce de un solo uso (ver describe abajo).
    'app/api/internal/community-alias-sync/route.ts',
]);

function routes(dir: string): string[] {
    return readdirSync(dir).flatMap((name) => {
        const full = join(dir, name);
        if (statSync(full).isDirectory()) return routes(full);
        return name === 'route.ts' ? [full] : [];
    });
}

const files = routes(API).map((full) => ({ rel: relative(root, full).split('\\').join('/'), source: readFileSync(full, 'utf8') }));

// La raíz v1 auditada solo construye un 404 sin datos de petición, con texto
// del diccionario fijo y un ID aleatorio. Cualquier cambio de bytes exige
// nueva revisión; no se concede una excepción por nombre de ruta solamente.
const V1_ROOT_404 = 'app/api/v1/route.ts';
const V1_ROOT_404_SHA256 = 'ee2eeae204769333a536d43e8721d0fb08e8903f1fca0602e6cdc016ee693ad3';
const v1Root404Sha256 = files.some(({ rel }) => rel === V1_ROOT_404)
    ? createHash('sha256').update(readFileSync(join(root, V1_ROOT_404))).digest('hex')
    : undefined;

describe('app/api/**/route.ts exige sesión (401 sin ella)', () => {
    it('hay rutas que auditar', () => {
        assert.ok(files.length >= 8, `solo ${files.length} route.ts`);
    });

    it('app/api/v1/route.ts: coincide con la identidad exacta del 404 auditado', () => {
        assert.equal(v1Root404Sha256, V1_ROOT_404_SHA256,
            'La raíz 404 auditada falta o ha cambiado; requiere revisión antes de admitirla sin sesión.');
    });

    for (const { rel, source } of files.filter((f) => !PUBLIC_ROUTES.has(f.rel))) {
        if (rel === V1_ROOT_404 && v1Root404Sha256 === V1_ROOT_404_SHA256) continue;
        it(`${rel}: requireAuthenticatedUser antes de cualquier otra lectura`, () => {
            const start = source.indexOf('async function');
            assert.ok(start >= 0, 'no se encuentra el handler');
            const body = source.slice(start);
            const auth = body.indexOf('await requireAuthenticatedUser()');
            assert.ok(auth >= 0, 'no llama a requireAuthenticatedUser');
            const firstUse = body.search(/await params|request\.json\(|NextResponse\.json|fetch\(|researchIdentityHeaders\(/);
            assert.ok(firstUse < 0 || auth < firstUse, 'la autenticación va después de leer parámetros, validar o llamar al backend');
        });

        it(`${rel}: un fallo de sesión sale como 401, no como 500`, () => {
            const wrapped = /export const (GET|POST|PUT|PATCH|DELETE) = withAuthErrors\(/.test(source);
            const manual401 = /catch[\s\S]{0,200}status: 401/.test(source)
                // Contrato común de 401 (lib/auth/route-auth.ts), p. ej. extended-quote.
                || /catch[\s\S]{0,400}unauthenticatedJsonResponse\(\)/.test(source)
                // errorResponse local que propaga AppError.statusCode
                // (AuthenticationError = 401), p. ej. settings/api-keys.
                || (/catch[\s\S]{0,80}return errorResponse\(error\)/.test(source)
                    && /error instanceof AppError \? error\.statusCode/.test(source))
                // O el mismo patron inline en el catch (api-keys/[id]).
                || /catch[\s\S]{0,200}error instanceof AppError \? error\.statusCode/.test(source);
            assert.ok(wrapped || manual401, 'ni withAuthErrors ni catch con 401');
        });
    }
});

describe('excepción pública app/api/client-errors: propiedades exigidas', () => {
    const source = files.find((f) => f.rel === 'app/api/client-errors/route.ts')?.source ?? '';
    it('existe, no usa sesión ni cookies y no reenvía cabeceras del cliente salvo X-Forwarded-For', () => {
        assert.ok(source, 'falta la ruta pública client-errors');
        assert.doesNotMatch(source, /requireAuthenticatedUser|cookies\(|researchIdentityHeaders|request\.headers\.get\('(cookie|authorization)'/i);
        assert.match(source, /export async function POST/);
        assert.doesNotMatch(source, /export (async function|const) (GET|PUT|PATCH|DELETE)/);
    });
    it('tope de 8 KB, sin caché y sin devolver cuerpo', () => {
        assert.match(source, /MAX_BODY_BYTES = 8 \* 1024/);
        assert.match(source, /export const dynamic = 'force-dynamic'/);
        assert.match(source, /new NextResponse\(null/);
        assert.doesNotMatch(source, /NextResponse\.json|response\.(json|text)\(/);
    });
});

describe('excepciones públicas app/api/admin/approvals: propiedades exigidas', () => {
    for (const rel of ['app/api/admin/approvals/route.ts', 'app/api/admin/approvals/decide/route.ts']) {
        const source = files.find((f) => f.rel === rel)?.source ?? '';
        it(`${rel}: existe, verifica el token HMAC y no usa sesión ni cookies`, () => {
            assert.ok(source, `falta la ruta pública ${rel}`);
            assert.match(source, /verify(AdminList|Decision)Token\(/);
            assert.doesNotMatch(source, /requireAuthenticatedUser|cookies\(|headers\(\)/);
        });
        it(`${rel}: sin caché y sin estado compartido (force-dynamic)`, () => {
            // La página HTML sale por el helper compartido (approval-page.ts):
            // el no-store se audita allí una sola vez.
            assert.match(source, /approvalPage\(/, 'la página HTML sale por el helper compartido');
            const helper = readFileSync(join(root, 'lib', 'auth', 'approval-page.ts'), 'utf8');
            assert.match(helper, /Cache-Control': 'no-store'/);
            assert.match(source, /export const dynamic = 'force-dynamic'/);
        });
    }
    it('decide: GET solo confirma; POST decide PRIMERO (con fence) y aplica después', () => {
        const source = files.find((f) => f.rel === 'app/api/admin/approvals/decide/route.ts')?.source ?? '';
        assert.match(source, /export async function GET/);
        assert.match(source, /export async function POST/);
        const getBody = source.slice(source.indexOf('export async function GET'), source.indexOf('export async function POST'));
        const postBody = source.slice(source.indexOf('export async function POST'));
        // GET no escribe nada (los escáneres de correo precargan enlaces).
        assert.doesNotMatch(getBody, /findOneAndUpdate|updateOne|deleteMany/);
        // POST: claim atómico (decidedAt:null + processingAt) con fence
        // aleatorio (claimId); finalize exige el claimId y persiste la decisión
        // ANTES de aplicarla al usuario; user=approved solo tras decisión
        // persistida; un fallo al aplicar es fail-closed (no hay rollback que
        // trague el error ni liberación que deje approved sin consumo).
        assert.match(postBody, /findOneAndUpdate\(/);
        assert.match(postBody, /decidedAt: null/);
        assert.match(postBody, /processingAt/);
        assert.match(postBody, /randomBytes/);
        const finalizeIdx = postBody.indexOf('$set: { decidedAt');
        assert.ok(finalizeIdx > -1, 'falta el finalize que persiste la decisión');
        assert.match(postBody.slice(Math.max(0, finalizeIdx - 400), finalizeIdx), /claimId/,
            'el finalize no exige el fence claimId');
        assert.match(postBody.slice(finalizeIdx), /\$unset: \{ processingAt/);
        assert.match(postBody.slice(finalizeIdx), /applyDecisionToUser\(/,
            'la decisión se persiste antes de tocar al usuario');
        assert.match(postBody, /matchedCount/);
        assert.doesNotMatch(postBody, /Nada quedó decidido/);
        assert.match(postBody, /410/);
    });
});

describe('excepciones públicas app/api/admin/signup-gate: propiedades exigidas', () => {
    for (const rel of ['app/api/admin/signup-gate/route.ts', 'app/api/admin/signup-gate/auto-approved/route.ts']) {
        const source = files.find((f) => f.rel === rel)?.source ?? '';
        it(`${rel}: existe, exige el Bearer gate antes de leer nada y no usa sesión ni cookies`, () => {
            assert.ok(source, `falta la ruta pública ${rel}`);
            assert.match(source, /await denyGateAdmin\(request\)/, 'sin la puerta de admin');
            assert.doesNotMatch(source, /requireAuthenticatedUser|cookies\(/, 'no debe usar sesión');
            for (const handler of source.matchAll(/export async function (GET|POST)\(request: NextRequest\) \{/g)) {
                const body = source.slice(handler.index);
                const denied = body.indexOf('await denyGateAdmin(request)');
                const firstUse = body.search(/request\.json\(|NextResponse\.json\(\{ (mode|accounts|revoked)/);
                assert.ok(denied >= 0 && (firstUse < 0 || denied < firstUse),
                    `${handler[1]}: el control del token va después de leer el cuerpo o responder`);
            }
        });
        it(`${rel}: sin caché y force-dynamic`, () => {
            assert.match(source, /GATE_ADMIN_NO_STORE/);
            assert.match(source, /export const dynamic = 'force-dynamic'/);
        });
    }
    it('lib/auth/signup-gate-admin.ts: verifica el token gate, rechaza con 401 y limita con 429', () => {
        const helper = readFileSync(join(root, 'lib', 'auth', 'signup-gate-admin.ts'), 'utf8');
        assert.match(helper, /verifyGateAdminToken\(/, 'sin verificación del token');
        assert.match(helper, /status: 401/, 'el rechazo no es 401');
        assert.match(helper, /status: 429/, 'sin límite de intentos');
        assert.match(helper, /'Cache-Control': 'no-store'/, 'sin no-store');
        assert.doesNotMatch(helper, /cookies\(|getSession/, 'no debe mirar la sesión');
    });
});

describe('excepción pública app/api/calendar-feed: propiedades exigidas', () => {
    const rel = 'app/api/calendar-feed/[token]/route.ts';
    const source = files.find((f) => f.rel === rel)?.source ?? '';

    it('existe y no usa sesión ni cabeceras de usuario (solo la cookie de locale)', () => {
        assert.ok(source, 'falta la ruta pública del feed');
        assert.doesNotMatch(source, /requireAuthenticatedUser|withAuthErrors|cookies\(|headers\(\)/);
        // La única lectura de cookie es la de locale para localizar el error;
        // nunca sesión ni credenciales.
        assert.equal((source.match(/request\.headers\.get\('cookie'\)/g) ?? []).length, 1);
        assert.match(source, /request\.headers\.get\('cookie'\)\?\.match\(new RegExp\(`\(\?:\^\|;\\\\s\*\)\$\{LOCALE_COOKIE\}=\(\[\^;\]\+\)`\)\)/);
        assert.doesNotMatch(source, /request\.headers\.get\('authorization'\)/i);
    });

    it('valida el token con el formato exacto del backend (gfc_ + 43 urlsafe)', () => {
        assert.match(source, /\^gfc_\[A-Za-z0-9_-\]\{43\}\\\.ics\$/);
    });

    it('no reenvía cabeceras del cliente al backend salvo la última IP de XFF', () => {
        // Sin la IP real, el límite por IP del backend agrupa todo el feed
        // en la IP del frontend (un cliente agota el cubo de todos). Solo
        // viaja la última entrada de X-Forwarded-For, como client-errors;
        // nunca cookie/authorization ni el objeto de cabeceras entero. La
        // cookie solo se lee para el locale (test anterior) y no se reenvía:
        // el único headers saliente es el de X-Forwarded-For.
        assert.match(source, /request\.headers\.get\('x-forwarded-for'\)/);
        assert.doesNotMatch(source, /request\.headers\.get\('authorization'\)/i);
        assert.doesNotMatch(source, /headers:\s*request\.headers/);
        assert.equal((source.match(/headers: \{ 'X-Forwarded-For': forwarded \}/g) ?? []).length, 1);
        assert.doesNotMatch(source, /headers:\s*\{[^}]*[Cc]ookie/);
    });

    it('solo el 404 upstream es 404; 5xx/401/red son 502/503', () => {
        assert.match(source, /upstream\.status === 404/);
        assert.match(source, /status: 502/);
        assert.match(source, /status: 503/);
    });

    it('sirve con X-Robots-Tag noindex y Referrer-Policy no-referrer', () => {
        assert.match(source, /'X-Robots-Tag': 'noindex'/);
        assert.match(source, /'Referrer-Policy': 'no-referrer'/);
    });
});

describe('excepciones públicas sondas de observabilidad: propiedades exigidas', () => {
    const probes = [
        'app/api/readiness/route.ts',
        'app/api/backend-status/route.ts',
        'app/api/health/data-sources/route.ts',
    ];
    for (const rel of probes) {
        const source = files.find((f) => f.rel === rel)?.source ?? '';
        it(`${rel}: existe, sin sesión/cookies y con coalescing anti-amplificación`, () => {
            assert.ok(source, `falta la sonda pública ${rel}`);
            assert.doesNotMatch(source, /requireAuthenticatedUser|cookies\(|researchIdentityHeaders/);
            // backend-status delega la sonda en lib/system/backend-status-probe
            // (r33: /estado la espera en servidor compartiendo la caché); el
            // coalescing se audita donde vive, no en el envoltorio HTTP.
            const probeSource = rel === 'app/api/backend-status/route.ts'
                ? readFileSync(join(root, 'lib', 'system', 'backend-status-probe.ts'), 'utf8')
                : source;
            assert.match(probeSource, /cachedPublicProbe\(/, 'sin coalescing/caché de sonda');
            if (rel === 'app/api/backend-status/route.ts') {
                assert.match(source, /getBackendStatusProbe\(/, 'la ruta no usa la sonda compartida');
            }
            assert.match(source, /export const dynamic = 'force-dynamic'/);
            assert.match(source, /'Cache-Control': 'no-store'/);
            assert.doesNotMatch(source, /export (async function|const) (POST|PUT|PATCH|DELETE)/);
        });
    }
    it('readiness reconstruye con lista blanca de checks; data-sources solo el agregado', () => {
        const readiness = files.find((f) => f.rel === 'app/api/readiness/route.ts')?.source ?? '';
        assert.match(readiness, /CHECK_KEYS/);
        assert.match(readiness, /CHECK_VALUE/);
        const dataSources = files.find((f) => f.rel === 'app/api/health/data-sources/route.ts')?.source ?? '';
        assert.match(dataSources, /AGGREGATED_STATUSES/);
        // El proxy nunca reenvía credenciales del cliente al backend.
        assert.doesNotMatch(dataSources, /request\.headers/);
        const backendStatus = readFileSync(join(root, 'lib', 'system', 'backend-status-probe.ts'), 'utf8');
        assert.match(backendStatus, /VERSION_PATTERN/, 'versión pública sin lista blanca');
    });
});

describe('excepción pública app/api/analytics: propiedades exigidas', () => {
    const source = files.find((f) => f.rel === 'app/api/analytics/route.ts')?.source ?? '';
    it('existe, solo POST y no usa sesión, cookies ni identidad de usuario', () => {
        assert.ok(source, 'falta la ruta pública analytics');
        assert.match(source, /export async function POST/);
        assert.doesNotMatch(source, /export (async function|const) (GET|PUT|PATCH|DELETE)/);
        assert.doesNotMatch(source, /requireAuthenticatedUser|cookies\(|researchIdentityHeaders|request\.headers\.get\('(cookie|authorization)'/i);
        assert.match(source, /export const dynamic = 'force-dynamic'/);
    });
    it('apagada por defecto antes de leer el cuerpo; tope 512 B y freno anti-abuso', () => {
        const gate = source.indexOf('analyticsEnabled(process.env)');
        const read = source.indexOf('request.text()');
        assert.ok(gate >= 0 && read > gate, 'el flag se comprueba antes de leer el cuerpo');
        assert.match(source, /MAX_BODY_BYTES = 512/);
        assert.match(source, /rateLimited\(request\)/);
        assert.match(source, /status: 429/);
        assert.match(source, /status: 413/);
    });
    it('solo guarda el hit de lista blanca, sin cuerpo de vuelta', () => {
        assert.match(source, /parseAnalyticsHit\(body\)/);
        assert.doesNotMatch(source, /NextResponse\.json/);
        assert.match(source, /new NextResponse\(null, \{ status: 204 \}\)/);
    });
});

describe('excepción pública app/api/billing/webhook: propiedades exigidas', () => {
    const source = files.find((f) => f.rel === 'app/api/billing/webhook/route.ts')?.source ?? '';
    it('existe, solo POST y no usa sesión ni cookies', () => {
        assert.ok(source, 'falta la ruta pública billing/webhook');
        assert.match(source, /export async function POST/);
        assert.doesNotMatch(source, /export (async function|const) (GET|PUT|PATCH|DELETE)/);
        assert.doesNotMatch(source, /requireAuthenticatedUser|cookies\(|researchIdentityHeaders/);
    });
    it('sin cobro o sin secreto: 503 antes de leer el cuerpo', () => {
        const gate = source.indexOf('!config.enabled || !config.webhookSecret');
        const read = source.indexOf('request.text()');
        assert.ok(gate >= 0 && read > gate, 'el gate de cobro va antes de leer el cuerpo');
        assert.match(source, /billing_not_enabled/);
        assert.match(source, /status: 503/);
    });
    it('verifica la firma sobre el cuerpo crudo antes de parsear o aplicar', () => {
        const verify = source.indexOf('verifyWebhookSignature(payload, signature, config.webhookSecret)');
        const parse = source.indexOf('JSON.parse(payload)');
        const apply = source.indexOf('applySubscriptionUpdate(update)');
        assert.ok(verify >= 0, 'sin verificación de firma');
        assert.ok(parse > verify, 'parsea antes de verificar la firma');
        assert.ok(apply > verify, 'aplica antes de verificar la firma');
        assert.match(source, /invalid_signature/);
        assert.match(source, /'Cache-Control': 'no-store'/);
        const stripe = readFileSync(join(root, 'lib', 'billing', 'stripe.ts'), 'utf8');
        assert.match(stripe, /timingSafeEqual/, 'la comparación de firma no es en tiempo constante');
        assert.match(stripe, /toleranceMs/, 'sin tolerancia anti-replay');
    });
});

describe('excepciones públicas app/api/asistenta/*: propiedades exigidas', () => {
    const expected = new Map([
        ['app/api/asistenta/tesis/route.ts', '/api/asistenta/tesis'],
        ['app/api/asistenta/cartera/route.ts', '/api/asistenta/cartera'],
        ['app/api/asistenta/alertas/route.ts', '/api/asistenta/alertas'],
        ['app/api/asistenta/resumen/route.ts', '/api/asistenta/resumen'],
    ]);
    for (const [rel, path] of expected) {
        const source = files.find((f) => f.rel === rel)?.source ?? '';
        it(`${rel}: solo GET, relay a su ruta exacta y sin sesión ni cookies`, () => {
            assert.ok(source, `falta la ruta pública ${rel}`);
            assert.match(source, /export async function GET/);
            assert.doesNotMatch(source, /export (async function|const) (POST|PUT|PATCH|DELETE)/);
            assert.ok(source.includes(`relayAsistentaLectura(request, '${path}')`),
                'el relay no apunta a su ruta exacta (la firma ata método+ruta)');
            assert.doesNotMatch(source, /requireAuthenticatedUser|cookies\(|researchIdentityHeaders/);
            assert.match(source, /export const dynamic = 'force-dynamic'/);
        });
    }
    it('el relay solo reenvía las cabeceras de firma, con timeout y no-store', () => {
        const relay = readFileSync(join(root, 'lib', 'asistenta-lectura-relay.ts'), 'utf8');
        assert.match(relay, /request\.headers\.get\('x-asistenta-timestamp'\)/);
        assert.match(relay, /request\.headers\.get\('x-asistenta-signature'\)/);
        assert.doesNotMatch(relay, /request\.headers\.get\('(cookie|authorization)'/i);
        assert.doesNotMatch(relay, /headers:\s*request\.headers/);
        assert.match(relay, /AbortSignal\.timeout\(RELAY_TIMEOUT_MS\)/);
        assert.match(relay, /'Cache-Control': 'no-store'/);
        assert.match(relay, /method: 'GET'/);
    });
});


describe('contrato API key app/api/mcp y app/api/v1: sin sesion, la clave manda', () => {
    const mcp = files.find((f) => f.rel === 'app/api/mcp/route.ts')?.source ?? '';
    const v1 = files.find((f) => f.rel === 'app/api/v1/[...path]/route.ts')?.source ?? '';
    it('ambos relays reenvian Bearer/X-API-Key y nunca la cookie de sesion', () => {
        for (const source of [mcp, v1]) {
            assert.ok(source);
            assert.doesNotMatch(source, /requireAuthenticatedUser|researchIdentityHeaders/);
            assert.match(source, /request\.headers\.get\('authorization'\)/);
            assert.match(source, /request\.headers\.get\('x-api-key'\)/);
            assert.doesNotMatch(source, /headers\.get\('cookie'\)/i);
        }
    });
    it('mcp solo POST con tope de cuerpo; v1 solo lectura', () => {
        assert.match(mcp, /export async function POST/);
        assert.match(mcp, /MAX_BODY_BYTES = 64 \* 1024/);
        assert.match(mcp, /export const GET = methodNotAllowed/);
        assert.match(mcp, /export const DELETE = methodNotAllowed/);
        assert.match(v1, /method: 'GET'/);
        assert.match(v1, /localError\(405, 'method_not_allowed'/);
    });
});

describe('excepcion interna app/api/internal/community-alias-sync: contrato del canal HMAC', () => {
    const source = files.find((f) => f.rel === 'app/api/internal/community-alias-sync/route.ts')?.source ?? '';
    const auth = readFileSync(join(root, 'lib/auth/community-alias-sync-auth.ts'), 'utf8');
    it('fail-closed sin clave dedicada (503), nunca RESEARCH_AUTH_SECRET', () => {
        assert.ok(source);
        assert.match(source, /process\.env\.COMMUNITY_ALIAS_SYNC_SECRET/);
        assert.match(source, /!secret \|\| secret\.length < 32/);
        assert.match(source, /sync_unavailable.*, 503/);
        assert.doesNotMatch(source, /RESEARCH_AUTH_SECRET/);
    });
    it('firma verificada ANTES de interpretar el cuerpo; solo POST, tope 64 KB', () => {
        assert.match(source, /export async function POST/);
        assert.doesNotMatch(source, /export (async function|const) (GET|PUT|PATCH|DELETE)/);
        assert.match(source, /body\.length > 64_000/);
        const verifyAt = source.indexOf('verifyCommunityAliasSyncRequest(db, secret');
        assert.ok(verifyAt > -1, 'la ruta verifica la firma');
        assert.ok(verifyAt < source.indexOf('JSON.parse'), 'la firma se verifica antes de interpretar el cuerpo');
        assert.match(source, /verdict === 'bad_request' \? 400 : 401/);
    });
    it('firma: ambito dedicado + timestamp + nonce + hash del cuerpo, en tiempo constante', () => {
        assert.match(auth, /COMMUNITY_ALIAS_SYNC_SCOPE = 'community-alias-sync'/);
        assert.match(auth, /timingSafeEqual/);
        assert.match(auth, /MAX_SKEW_MS = 300_000/);
        assert.match(auth, /createHash\('sha256'\)\.update\(body/);
    });
    it('nonce de un solo uso consumido en Mongo (unico + TTL); replay rechazado', () => {
        assert.match(auth, /expireAfterSeconds: NONCE_TTL_SECONDS/);
        assert.match(auth, /consumeSyncNonce/);
        assert.match(auth, /code === 11000\) return false/);
        assert.match(auth, /\? 'ok' : 'replay'/);
    });
});

describe('excepcion publica app/api/support/feedback: propiedades exigidas', () => {
    const source = files.find((f) => f.rel === 'app/api/support/feedback/route.ts')?.source ?? '';
    it('sesion opcional, tras flag+SMTP (503), tope 8 KB y limite diario', () => {
        assert.ok(source);
        assert.match(source, /requireAuthenticatedUser\(\)\.catch\(\(\) => null\)/);
        assert.match(source, /feedbackEnabled\(process\.env\)/);
        assert.match(source, /MAX_BODY_BYTES = 8192/);
        assert.match(source, /FEEDBACK_DAILY_LIMIT/);
        assert.doesNotMatch(source, /export (async function|const) (GET|PUT|PATCH|DELETE)/);
    });
});
