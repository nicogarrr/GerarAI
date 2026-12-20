import { APIError, betterAuth } from "better-auth";
import {mongodbAdapter} from "better-auth/adapters/mongodb";
import {connectToDatabase} from "@/database/mongoose";
import {nextCookies} from "better-auth/next-js";
import {twoFactor, username} from "better-auth/plugins";
import {normalizeSignInEmail, signInEmailLimited} from "@/lib/auth/sign-in-attempt-limit";
import {normalizeUsername, validateUsernameForClaim, USERNAME_MAX, USERNAME_MIN} from "@/lib/auth/username-policy";
import {usernameUpdateBefore} from "@/lib/auth/username-update-hook";
import {withUsernameDuplicateKey} from "@/lib/auth/username-duplicate-key";
import {env} from "@/lib/env";
import { trustedSiteOrigins } from "@/lib/config/site";
import {DatabaseError, toAppError} from "@/lib/types/errors";
import {
    isPasswordResetEmailConfigured,
    sendPasswordResetEmail,
} from "@/lib/auth/email";
import {
    DELETE_REAUTH_HEADER,
    verifyDeleteReauthToken,
} from "@/lib/auth/delete-reauth";
import {deleteAuthAccountResidue} from "@/lib/better-auth/account-residue";
import {buildAuthRateLimit} from "@/lib/better-auth/rate-limit";
import {buildSessionPolicy} from "@/lib/better-auth/session-policy";
import {createAuthMiddleware} from "better-auth/api";
import {
    isEmailAllowedToSignUp,
    resolveSignupPolicy,
    SIGNUP_NOT_INVITED_CODE,
    SIGNUP_NOT_INVITED_MESSAGE,
} from "@/lib/auth/signup-policy";
import {
    ACCOUNT_PENDING_CODE,
    ACCOUNT_PENDING_MESSAGE,
    ACCOUNT_REJECTED_CODE,
    ACCOUNT_REJECTED_MESSAGE,
    approvalTokenTtlMs,
    normalizeAccountStatus,
    signupAutoApprove,
} from "@/lib/auth/account-approval";
import { AccountApproval } from "@/database/models/account-approval.model";
import { notifyAccountApproved, notifyPendingAccount } from "@/lib/auth/approval-notify";
import { decideSignup, finishGate, rememberGate } from "@/lib/auth/signup-gate-hook";
import * as gateStore from "@/lib/auth/signup-gate-store";
import {
    hasLegalAcceptance, legalAcceptanceStamp,
    LEGAL_ACCEPTANCE_REQUIRED_CODE,
} from '@/lib/auth/legal-acceptance';
import { profileInputProblem } from "@/lib/auth/profile-input";
import { buildSocialProviders, oauthTrustedOrigins } from "@/lib/better-auth/oauth";
import {
    decideOAuthSignup,
    oauthProviderFromCallback,
} from "@/lib/auth/oauth-providers";
import { ObjectId } from "mongodb";


// Politica de alta compartida con las paginas de acceso (ver
// `lib/auth/signup-policy.ts`): alta cerrada en produccion salvo
// ALLOW_PUBLIC_SIGNUP=true, o abierta solo a los emails de SIGNUP_ALLOWLIST.
// No hay envio de verificacion de email, asi que no se exige (antes, abrir el
// registro en produccion hacia que la app fallara al arrancar).
const signupPolicy = resolveSignupPolicy(process.env);
for (const warning of signupPolicy.warnings) {
    console.warn(`[auth] ${warning}`);
}

// Alta abierta con aprobación (ver lib/auth/account-approval.ts): las cuentas
// nuevas nacen `pending` salvo SIGNUP_AUTO_APPROVE=true (solo e2e/desarrollo;
// playwright.config.ts lo fija en el servidor de user-flows).
const autoApprove = signupAutoApprove(process.env);
if (!autoApprove && (process.env.SIGNUP_AUTO_APPROVE === 'true' || process.env.SIGNUP_AUTO_APPROVE === '1')) {
    console.warn('[auth] SIGNUP_AUTO_APPROVE ignorado: en producción las cuentas nuevas siempre nacen pendientes de aprobación.');
}

export const createAuthInstance = (database?: ReturnType<typeof mongodbAdapter>) => betterAuth({
    // La carrera de unicidad del username la cierra el índice de Mongo; este
    // envoltorio traduce su duplicate-key al contrato del plugin (400).
    ...(database ? { database: withUsernameDuplicateKey(database) } : {}),
    secret: env.BETTER_AUTH_SECRET,
    baseURL: env.BETTER_AUTH_URL || env.VERCEL_URL || 'http://localhost:3000',
    // Convivencia de dominios (gerarai.es + www + legacy DuckDNS): el
    // login debe aceptarse desde cualquiera de los hosts de confianza,
    // no solo desde el canónico de BETTER_AUTH_URL.
    // Apple devuelve el callback con un POST cross-site desde
    // appleid.apple.com: solo se confía en ese origen si Apple está
    // configurado (lib/better-auth/oauth.ts).
    trustedOrigins: [...trustedSiteOrigins(), ...oauthTrustedOrigins()],
    // Google/Apple/GitHub solo si hay credenciales completas en el
    // entorno; sin ellas el proveedor no se registra y la UI no pinta
    // su botón. La cuenta nueva OAuth nace aprobada (databaseHooks) y
    // la existente con el mismo email se vincula sin duplicarse.
    socialProviders: buildSocialProviders(),
    account: {
        accountLinking: {
            enabled: true,
            // Sin proveedores de confianza: la vinculación implícita solo
            // ocurre si el proveedor afirma email verificado Y la cuenta
            // local también lo tiene verificado (requireLocalEmailVerified
            // por defecto). Así nadie pre-registra el email de otra
            // persona y captura su identidad OAuth al entrar ella.
            trustedProviders: [],
            allowDifferentEmails: false,
        },
    },
    emailAndPassword: {
        enabled: true,
        // P0: en producción el signup queda cerrado por defecto para evitar
        // creación masiva de cuentas por bots. Se abre a todos con
        // ALLOW_PUBLIC_SIGNUP=true o solo a los emails de SIGNUP_ALLOWLIST
        // (filtrados en `hooks.before`). En dev/test sigue abierto.
        disableSignUp: !signupPolicy.signUpEnabled,
        // Sin envío de verificación configurado: exigirla dejaría el alta
        // bloqueada para siempre (ver `lib/auth/signup-policy.ts`).
        requireEmailVerification: signupPolicy.requireEmailVerification,
        minPasswordLength: 8,
        maxPasswordLength: 128,
        // Explícito (antes era el defecto de better-auth): la página de
        // recuperación y el correo prometen «caduca en 1 hora».
        resetPasswordTokenExpiresIn: 3600,
        // Con aprobación pendiente el alta NO crea sesión: una cuenta pending
        // nunca obtiene cookie (contrato con front: /cuenta-pendiente).
        autoSignIn: autoApprove && !signupPolicy.requireEmailVerification,
        // Un reset invalida las sesiones existentes: si alguien habia robado
        // una cookie, deja de servir en cuanto se cambia la contrasena.
        revokeSessionsOnPasswordReset: true,
        // Sin SMTP no se registra el callback: request-password-reset responde
        // 400 y la UI muestra un estado honesto en lugar de fingir un envio.
        sendResetPassword: isPasswordResetEmailConfigured()
            ? async ({ user, url }) => {
                await sendPasswordResetEmail({
                    to: user.email,
                    name: user.name,
                    url,
                });
            }
            : undefined,
    },
    // Con el registro cerrado y lista de invitados, el servidor solo acepta el
    // alta de esos emails: la página puede enseñar el formulario, pero quien
    // decide es este filtro.
    hooks: {
        before: createAuthMiddleware(async (ctx) => {
            if (ctx.path === '/sign-up/email') {
                if (!hasLegalAcceptance(ctx.body)) {
                    throw new APIError(400, { code: LEGAL_ACCEPTANCE_REQUIRED_CODE, message: LEGAL_ACCEPTANCE_REQUIRED_CODE });
                }
                const email: unknown = (ctx.body as { email?: unknown } | undefined)?.email;
                if (!isEmailAllowedToSignUp(email, signupPolicy)) {
                    throw new APIError(403, {
                        message: SIGNUP_NOT_INVITED_MESSAGE,
                        code: SIGNUP_NOT_INVITED_CODE,
                    });
                }
            }
            // Nombre y perfil: sin saltos de línea ni tamaños absurdos (un
            // nombre con saltos colaba un «Aprobar:» falso en el correo a Nico).
            if (ctx.path === '/sign-up/email' || ctx.path === '/update-user') {
                const field = profileInputProblem(ctx.body);
                if (field) {
                    throw new APIError(400, {
                        message: `Invalid value for ${field}`,
                        code: 'INVALID_PROFILE_INPUT',
                    });
                }
                return;
            }
            // Cuenta pendiente o rechazada: 403 con código estable, nunca
            // "credenciales inválidas" (contrato con front). Se consulta el
            // estado ANTES de verificar la contraseña: revela existencia de
            // cuentas pendientes, tradeoff aceptado del contrato y cubierto
            // por el rate limit compartido de /api/auth.
            //
            // El mismo gate cubre /sign-in/username: el plugin username
            // expone ese endpoint en /api/auth aunque la UI solo pida email,
            // y sin este hook una cuenta pending/rejected con username
            // elegido en el alta obtenía sesión válida por la puerta de al
            // lado (el gate central la frenaba en la app, pero la sesión
            // existía y servía contra los endpoints de better-auth).
            if (ctx.path === '/sign-in/email' || ctx.path === '/sign-in/username') {
                const byUsername = ctx.path === '/sign-in/username';
                const identifier: unknown = byUsername
                    ? (ctx.body as { username?: unknown } | undefined)?.username
                    : (ctx.body as { email?: unknown } | undefined)?.email;
                // Freno por cuenta al credential stuffing: 10 intentos por
                // identificador en 15 min, ademas del limite por IP. Va ANTES del
                // chequeo de estado de cuenta para frenar tambien el oraculo.
                // Corre INCONDICIONALMENTE en cada /sign-in/email: tambien
                // los logins exitosos consumen cupo (un usuario que entra y
                // sale 10 veces en 15 min espera a que la ventana deslizante
                // libere hueco; tradeoff aceptado, ventana corta).
                // Clave del freno por identificador normalizado; el prefijo
                // separa el espacio de usernames del de emails. Alternar
                // email y username da como mucho el doble de cupo (20/15
                // min), acotado igualmente por el límite por IP.
                const normalized = byUsername
                    ? (typeof identifier === 'string' ? normalizeUsername(identifier) : '')
                    : (normalizeSignInEmail(identifier) ?? '');
                const limitKey = normalized
                    ? (byUsername ? `username:${normalized}` : normalized)
                    : null;
                if (limitKey && signInEmailLimited(limitKey)) {
                    throw new APIError(429, { message: 'TOO_MANY_ATTEMPTS', code: 'TOO_MANY_ATTEMPTS' });
                }
                if (!normalized) return;
                const mongoose = await connectToDatabase();
                const db = mongoose?.connection?.db;
                if (!db) return;
                // El username se guarda normalizado (lib/auth/username-policy).
                const existing = await db.collection('user').findOne(
                    byUsername ? { username: normalized } : { email: normalized },
                    { projection: { accountStatus: 1 } },
                );
                const status = normalizeAccountStatus(existing?.accountStatus);
                if (status === 'pending') {
                    throw new APIError(403, { message: ACCOUNT_PENDING_MESSAGE, code: ACCOUNT_PENDING_CODE });
                }
                if (status === 'rejected') {
                    throw new APIError(403, { message: ACCOUNT_REJECTED_MESSAGE, code: ACCOUNT_REJECTED_CODE });
                }
            }
        }),
    },
    // Tras crear la cuenta: registro de aprobación + correo a Nico con los
    // enlaces firmados de un solo uso. Un fallo aquí NUNCA rompe el alta ni
    // aprueba la cuenta: fail-closed, el respaldo es /api/admin/approvals.
    databaseHooks: {
        user: {
            create: {
                before: async (user, ctx) => {
                    // Alta OAuth (Google/Apple/GitHub): la cuenta se crea
                    // automáticamente y aprobada, sin aprobación manual
                    // (orden de Nico 2026-12-15). Condiciones: email
                    // verificado por el proveedor y política de alta no
                    // cerrada (la escotilla ALLOW_PUBLIC_SIGNUP=false y la
                    // lista de invitados siguen mandando). El texto bajo
                    // los botones («Al continuar aceptas…») es la
                    // aceptación legal que se sella aquí.
                    const oauthProvider = oauthProviderFromCallback(
                        ctx?.path,
                        (ctx as { params?: Record<string, unknown> } | null | undefined)?.params,
                    );
                    if (oauthProvider) {
                        const rawEmail = typeof user.email === 'string' ? user.email.trim().toLowerCase() : '';
                        const decision = decideOAuthSignup({
                            email: user.email,
                            emailVerified: (user as { emailVerified?: unknown }).emailVerified,
                            name: user.name,
                            emailAllowed: isEmailAllowedToSignUp(rawEmail, signupPolicy),
                        });
                        if (!decision.ok) {
                            throw new APIError(403, {
                                message: decision.code === 'OAUTH_EMAIL_NOT_VERIFIED'
                                    ? 'El proveedor no ha verificado este email.'
                                    : SIGNUP_NOT_INVITED_MESSAGE,
                                code: decision.code,
                            });
                        }
                        return {
                            data: {
                                ...user,
                                email: decision.email,
                                emailVerified: true,
                                name: decision.name,
                                accountStatus: 'approved' as const,
                                ...legalAcceptanceStamp(),
                            },
                        };
                    }
                    // Internal account creation is not evidence of acceptance.
                    // Only the explicit email signup can record it.
                    if (ctx?.path !== '/sign-up/email') return;
                    if (!hasLegalAcceptance(ctx.body)) {
                        throw new APIError(400, { code: LEGAL_ACCEPTANCE_REQUIRED_CODE, message: LEGAL_ACCEPTANCE_REQUIRED_CODE });
                    }
                    // Username elegido al crear la cuenta: se sella cuándo
                    // se eligió; cambiarlo en Ajustes no tiene cooldown.
                    const chosen = typeof (user as { username?: unknown }).username === 'string'
                        ? { usernameChangedAt: new Date() }
                        : {};
                    // Puerta de autoaprobacion (lib/auth/signup-gate.ts): fail-closed.
                    // Solo en prod: en dev/e2e manda SIGNUP_AUTO_APPROVE como siempre.
                    let accountStatus: { accountStatus: 'approved' } | Record<string, never> = {};
                    if (!autoApprove) {
                        const { decision, attemptId } = await decideSignup({
                            body: ctx.body,
                            headers: ctx.headers ?? ctx.request?.headers,
                            env: process.env,
                            deps: {
                                readSwitchMode: () => gateStore.readSwitchMode(),
                                mailboxAlreadyUsed: gateStore.mailboxAlreadyUsed,
                                incrementCounter: gateStore.incrementCounter,
                                releaseCounter: gateStore.releaseCounter,
                                consumeFormToken: gateStore.consumeFormToken,
                                recordAttempt: gateStore.recordAttempt,
                            },
                        });
                        if (decision.action === 'reject') {
                            throw new APIError(decision.status, { message: decision.message, code: decision.code });
                        }
                        const key = (typeof user.email === 'string' ? user.email : '').trim().toLowerCase();
                        if (key && attemptId !== null) rememberGate(key, { attemptId, approved: decision.action === 'approve' });
                        if (decision.action === 'approve') accountStatus = { accountStatus: 'approved' };
                    }
                    return { data: { ...user, ...legalAcceptanceStamp(), ...chosen, ...accountStatus } };
                },
                // Sin anotaciones en los parámetros: anotar `ctx` con una forma
                // propia no encajaba con GenericEndpointContext | null y TS
                // degradaba la inferencia de Options de betterAuth, con lo que
                // los endpoints del plugin twoFactor desaparecían de auth.api
                // (enableTwoFactor/verifyTOTP/disableTwoFactor). Inferidos, el
                // usuario creado y el contexto llegan con su tipo real.
                after: async (createdUser, ctx) => {
                    if (autoApprove) return;
                    // Alta OAuth: ya nació aprobada; no se crea registro
                    // de aprobación ni se avisa a Nico como pendiente.
                    if (oauthProviderFromCallback(ctx?.path, ctx?.params)) return;
                    try {
                        const email = (createdUser.email ?? '').trim().toLowerCase();
                        const approvedByGate = await finishGate({
                            user: createdUser,
                            attachUser: gateStore.attachUser,
                            notifyApproved: notifyAccountApproved,
                            createApproval: ({ userId, email: approvedEmail, name, userNotified }) => AccountApproval.create({
                                userId,
                                email: approvedEmail,
                                name,
                                expiresAt: new Date(),
                                decidedAt: new Date(),
                                decision: 'approved',
                                appliedAt: new Date(),
                                userNotifiedAt: userNotified ? new Date() : null,
                            }),
                        });
                        if (approvedByGate) return;
                        // getAuth ya exige BETTER_AUTH_SECRET al arrancar; si el
                        // tipo dice opcional, aquí se confirma antes de firmar.
                        const secret = env.BETTER_AUTH_SECRET;
                        if (!createdUser.id || !email || !secret) return;
                        const approval = await AccountApproval.create({
                            userId: createdUser.id,
                            email,
                            name: createdUser.name ?? '',
                            expiresAt: new Date(Date.now() + approvalTokenTtlMs(process.env)),
                        });
                        const sent = await notifyPendingAccount({
                            approvalId: String(approval._id),
                            email,
                            name: createdUser.name,
                            secret,
                        });
                        if (sent) {
                            await AccountApproval.updateOne(
                                { _id: approval._id },
                                { $set: { notifiedAt: new Date() } },
                            );
                        } else {
                            console.warn(`[auth] cuenta pendiente ${createdUser.id}: aviso a Nico NO enviado (SMTP sin configurar o caído); respaldo: /api/admin/approvals`);
                        }
                    } catch (error: unknown) {
                        console.error('[auth] alta con aprobación: registro/aviso falló (la cuenta sigue pending):', toAppError(error).code);
                    }
                },
            },
            update: {
                // Sello del cambio de username: vale para /update-user y
                // cualquier vía del plugin (lib/auth/username-update-hook).
                before: async (userData, ctx) => usernameUpdateBefore(
                    userData as { username?: unknown } & Record<string, unknown>,
                    ctx as unknown as Parameters<typeof usernameUpdateBefore>[1],
                ),
            },
        },
        session: {
            create: {
                // Una cuenta pending/rejected nunca obtiene sesión, tampoco
                // entrando por OAuth con una identidad ya vinculada (el
                // alta OAuth nace aprobada, pero una cuenta creada por
                // email y aún pendiente no se salta la aprobación
                // vinculando Google después). Sin base de datos (build/
                // tests con adapter en memoria) no se bloquea aquí: el
                // gate central sigue en lib/auth/require-user.ts.
                before: async (session) => {
                    const userId = (session as { userId?: unknown }).userId;
                    if (typeof userId !== 'string' || !userId) return;
                    const mongoose = await connectToDatabase().catch(() => null);
                    const db = mongoose?.connection?.db;
                    if (!db) return;
                    const existing = await db.collection('user').findOne(
                        { _id: ObjectId.isValid(userId) ? new ObjectId(userId) : userId } as Record<string, unknown>,
                        { projection: { accountStatus: 1 } },
                    );
                    const status = normalizeAccountStatus(existing?.accountStatus);
                    if (status === 'pending') {
                        throw new APIError(403, { message: ACCOUNT_PENDING_MESSAGE, code: ACCOUNT_PENDING_CODE });
                    }
                    if (status === 'rejected') {
                        throw new APIError(403, { message: ACCOUNT_REJECTED_MESSAGE, code: ACCOUNT_REJECTED_CODE });
                    }
                },
            },
        },
    },
    // Caducidad/renovación de sesión fijadas en código, no a merced de los
    // valores por defecto de la librería (ver lib/better-auth/session-policy.ts).
    session: buildSessionPolicy(),
    // Contadores compartidos entre instancias (ver lib/better-auth/rate-limit.ts).
    rateLimit: buildAuthRateLimit({
        hasDatabase: Boolean(database),
        env: {
            NODE_ENV: env.NODE_ENV,
            APP_ENV: process.env.APP_ENV,
            AUTH_RATE_LIMIT_ENABLED: process.env.AUTH_RATE_LIMIT_ENABLED,
        },
    }),
    // Perfil inversor persistido en el documento `user` de MongoDB.
    // Mongo es schemaless: additionalFields no requiere migraciones SQL,
    // better-auth los persiste y los devuelve en sesion cuando se piden.
    user: {
        additionalFields: {
            // Alta abierta con aprobación: input:false + defaultValue hacen que
            // el alta fuerce este valor y el cliente no pueda fijarlo
            // (verificado en la fuente de better-auth 1.7.7, db/schema.mjs).
            accountStatus: {
                type: 'string',
                required: false,
                input: false,
                defaultValue: autoApprove ? 'approved' : 'pending',
            },
            // Optional for old accounts. No defaults or backfill: absence means
            // unknown, not accepted. Clients cannot write or edit this evidence.
            termsVersion: { type: 'string', required: false, input: false, returned: false },
            privacyVersion: { type: 'string', required: false, input: false, returned: false },
            legalAcceptedAt: { type: 'date', required: false, input: false, returned: false },
            // When the username was chosen/last changed: stamped server-side only.
            usernameChangedAt: { type: 'date', required: false, input: false },
            country: { type: 'string', required: false },
            investmentGoals: { type: 'string', required: false },
            riskTolerance: { type: 'string', required: false },
            preferredIndustry: { type: 'string', required: false },
            // Horizonte: intradia/corto/medio/largo (lib/profile/horizon).
            tradingHorizon: { type: 'string', required: false },
            // Nivel de detalle: principiante (Simple)/intermedio/avanzado
            // (Experto), lib/ui/experience-mode; sin campo, no ha elegido.
            experienceMode: { type: 'string', required: false },
            // Tamaño de letra: pequena/normal/grande/muy-grande
            // (lib/ui/text-size); sin campo, normal.
            textSize: { type: 'string', required: false },
            // Referencia de comparación elegida (preset o custom:..., máx. 64).
            benchmarkPreference: { type: 'string', required: false },
            // Inicio configurable: spec v1:<vista>:<orden>:<ocultos>
            // (lib/home/home-layout); sin campo, orden por defecto.
            homeLayout: { type: 'string', required: false },
            // Favoritos/recientes/comparador: spec v1|F:..|R:..|C:..
            // (lib/search/saved-stocks-spec); sin campo, solo local.
            savedStocks: { type: 'string', required: false },
            // Columnas/filtros por vista: spec v1|clave=valor;…
            // (lib/ui/view-prefs-spec); sin campo, solo local.
            viewPrefs: { type: 'string', required: false },
            // Diferenciadores P13: objetivos del gemelo + diario manual,
            // spec v1:<json> (lib/diferenciadores/persistencia).
            diferenciadores: { type: 'string', required: false },
        },
        // Autoservicio real: delete-user borra user, sessions y accounts de
        // Mongo. El endpoint publico NO acepta una sesion fresca como unica
        // prueba: exige un token de reautenticacion firmado que solo emite la
        // accion de servidor despues de verificar la contrasena. Ademas se
        // limpian el secreto TOTP/codigos y las verificaciones pendientes.
        deleteUser: {
            enabled: true,
            beforeDelete: async (deletedUser, request) => {
                const token = request?.headers.get(DELETE_REAUTH_HEADER);
                if (!verifyDeleteReauthToken(
                    token,
                    deletedUser.id,
                    env.BETTER_AUTH_SECRET,
                )) {
                    throw new APIError(401, {
                        message: 'Reautenticación requerida para borrar la cuenta',
                    });
                }
            },
            afterDelete: async (deletedUser) => {
                try {
                    const mongoose = await connectToDatabase();
                    const db = mongoose?.connection?.db;
                    if (!db) {
                        throw new Error('MongoDB is required to clean account residue');
                    }
                    await deleteAuthAccountResidue(db, deletedUser);
                } catch (error: unknown) {
                    console.error(
                        'Better Auth residue cleanup failed:',
                        toAppError(error).code,
                    );
                }
            },
        },
    },
    // nextCookies() SIEMPRE el ultimo: su hook `after` copia a next/headers los
    // Set-Cookie acumulados hasta ese momento. Si va antes de twoFactor(), el
    // navegador recibe el session_token previo al 2FA y nunca la cookie
    // two_factor (ni el borrado de sesion), y el paso TOTP no puede completarse.
    plugins: [
        twoFactor({
            issuer: "GerarAI",
        }),
        // Username público (fase 3): opcional en cuentas antiguas (el schema
        // del plugin lo marca required:false). Misma política que el formulario
        // (lib/auth/username-policy); la carrera la cierra el índice de Mongo.
        username({
            minUsernameLength: USERNAME_MIN,
            maxUsernameLength: USERNAME_MAX,
            usernameValidator: (value) => validateUsernameForClaim(value).ok,
        }),
        nextCookies(),
    ],
});

type AuthInstance = ReturnType<typeof createAuthInstance>;

let authInstance: AuthInstance | null = null;

let usernameIndexPromise: Promise<unknown> | null = null;

/** Índice único sparse sobre user.username (ver getAuth). El fallo se logea
 * y no tumba el arranque. */
function ensureUsernameUniqueIndex(db: { collection: (name: string) => { createIndex: (keys: Record<string, number>, options: Record<string, unknown>) => Promise<unknown> } }): Promise<unknown> {
    usernameIndexPromise ??= db.collection('user').createIndex(
        { username: 1 },
        { unique: true, sparse: true, name: 'user_username_unique' },
    ).catch((error: unknown) => {
        console.error('[auth] could not create the unique username index:', error);
    });
    return usernameIndexPromise;
}


export const getAuth = async (): Promise<AuthInstance> => {
    if(authInstance) {
        return authInstance;
    }

    try {
        // Validar que BETTER_AUTH_SECRET existe y no es un valor por defecto inseguro
        if (!env.BETTER_AUTH_SECRET) {
            throw new Error('BETTER_AUTH_SECRET is required. Please configure it in your .env file.');
        }

        const mongoose = await connectToDatabase();
        
        // Durante el build, si connectToDatabase retorna null, creamos una instancia sin base de datos
        // Esto permite que el build complete sin necesidad de MongoDB
        if (!mongoose || !mongoose.connection) {
            const isBuildTime = process.env.NEXT_PHASE === 'phase-production-build' || 
                               process.env.NEXT_PHASE === 'phase-development-build';
            
            if (isBuildTime) {
                // Durante el build, creamos una instancia mock sin base de datos
                // Esto permite que Next.js complete el build
                authInstance = createAuthInstance();
                
                return authInstance;
            }
            
            throw new DatabaseError('MongoDB connection is required at runtime');
        }

        // mongodbAdapter espera el Db NATIVO del driver, no la Connection de
        // mongoose (antes pasaba la Connection porque connectToDatabase
        // devolvía any; funcionaba por duck-typing de .collection()).
        const db = mongoose.connection.db;
        if (!db) {
            throw new DatabaseError('MongoDB native database handle is not available');
        }

        // Unicidad real de user.username (sparse: las cuentas antiguas sin
        // username no chocan). Una vez por proceso; no-op si ya existe.
        void ensureUsernameUniqueIndex(db);

        authInstance = createAuthInstance(mongodbAdapter(db));

        return authInstance;
    } catch (error: unknown) {
        const appError = toAppError(error);
        
        // Proporcionar mensaje más útil para errores de MongoDB
        if (appError.message.includes('MongoDB') || appError.message.includes('could not connect')) {
            console.error('\n❌ Error de conexión a MongoDB Atlas');
            console.error('📋 Pasos para solucionar:');
            console.error('1. Ve a: https://cloud.mongodb.com/');
            console.error('2. Selecciona tu proyecto');
            console.error('3. Ve a "Network Access" en el menú lateral');
            console.error('4. Click en "Add IP Address"');
            console.error('5. Para desarrollo: agrega "0.0.0.0/0" (permite todas las IPs)');
            console.error('   Para producción: agrega tu IP específica');
            console.error('6. Espera 1-2 minutos y vuelve a intentar\n');
            
            throw new DatabaseError('MongoDB connection is required at runtime', appError);
        }
        
        throw appError;
    }
}