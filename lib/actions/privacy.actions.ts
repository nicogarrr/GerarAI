'use server';

import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { getCredentialState } from '@/lib/auth/credential-account';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import {
    DELETE_REAUTH_HEADER,
    createDeleteReauthToken,
} from '@/lib/auth/delete-reauth';
import { deleteAuthAccountResidue } from '@/lib/better-auth/account-residue';
import { researchIdentityHeaders } from '@/lib/auth/research-identity';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { connectToDatabase } from '@/database/mongoose';
import { env } from '@/lib/env';
import { AccessRequest } from '@/database/models/access-request.model';
import { AccountApproval } from '@/database/models/account-approval.model';
import { SignupAttempt } from '@/database/models/signup-gate.model';
import { BillingSubscription } from '@/database/models/billing-subscription.model';
import { emailMailboxKey } from '@/lib/auth/signup-gate';
import {
    ManualDemoAccount,
    ManualDemoTrade,
} from '@/database/models/manual-demo.model';
import { AppError, toAppError } from '@/lib/types/errors';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';

export type AccountExportResult = {
    filename: string;
    contentType: string;
    content: string;
};

export type PrivacyActionResult = {
    success: boolean;
    message: string;
};

function backendUrl(path: '/api/privacy/export' | '/api/privacy/account'): URL {
    const url = new URL(path, BACKEND_URL);
    if (url.origin !== new URL(BACKEND_URL).origin) {
        throw new AppError('Backend de privacidad mal configurado', 'CONFIG_ERROR', 500);
    }
    return url;
}

async function sessionProfile(fallback: {
    id: string;
    email?: string | null;
    name?: string | null;
}): Promise<Record<string, unknown>> {
    try {
        const auth = await getAuth();
        const session = await auth.api.getSession({ headers: await headers() });
        const user = session?.user as Record<string, unknown> | undefined;
        return {
            email: (user?.email as string | undefined) ?? fallback.email ?? null,
            name: (user?.name as string | undefined) ?? fallback.name ?? null,
            country: (user?.country as string | undefined) ?? null,
            investmentGoals: (user?.investmentGoals as string | undefined) ?? null,
            riskTolerance: (user?.riskTolerance as string | undefined) ?? null,
            preferredIndustry: (user?.preferredIndustry as string | undefined) ?? null,
            tradingHorizon: (user?.tradingHorizon as string | undefined) ?? null,
            experienceMode: (user?.experienceMode as string | undefined) ?? null,
            textSize: (user?.textSize as string | undefined) ?? null,
            benchmarkPreference: (user?.benchmarkPreference as string | undefined) ?? null,
            homeLayout: (user?.homeLayout as string | undefined) ?? null,
            savedStocks: (user?.savedStocks as string | undefined) ?? null,
            viewPrefs: (user?.viewPrefs as string | undefined) ?? null,
            diferenciadores: (user?.diferenciadores as string | undefined) ?? null,
        };
    } catch {
        return {
            email: fallback.email ?? null,
            name: fallback.name ?? null,
        };
    }
}

/** Quita campos internos de un documento Mongo antes de exportarlo. */
function portableDoc(doc: unknown): Record<string, unknown> | null {
    if (!doc || typeof doc !== 'object') return null;
    const { _id, __v, ipHash, mailboxKey, claimId, processingAt, processingAction,
        stripeCustomerId, stripeSubscriptionId, lastEventId, ...rest } =
        doc as Record<string, unknown>;
    void _id; void __v; void ipHash; void mailboxKey; void claimId;
    void processingAt; void processingAction;
    void stripeCustomerId; void stripeSubscriptionId; void lastEventId;
    return rest;
}

/**
 * Datos del usuario que viven en Mongo (fuera del backend de investigacion):
 * demo manual, solicitud de acceso, registro de aprobacion y la evidencia de
 * aceptacion legal guardada en el documento `user` (Better Auth no la devuelve
 * en sesion: `returned: false`). Sin esto el export decia «todos mis datos»
 * dejando fuera una parte real de la cuenta. Si Mongo no responde se falla en
 * voz alta: un export incompleto en silencio es peor que un error reintentable.
 */
async function mongoAccountData(user: { id: string; email?: string | null }) {
    const email = (user.email ?? '').trim().toLowerCase();
    try {
        const mongoose = await connectToDatabase();
        const db = mongoose?.connection?.db;
        if (!db) throw new Error('MongoDB unavailable');
        const mailboxKey = email ? emailMailboxKey(email) : null;
        const [demoAccount, demoTrades, accessRequest, approval, signupAttempts, billing, sessions, linkedAccounts, userDoc] =
            await Promise.all([
                ManualDemoAccount.findOne({ userId: user.id }).lean(),
                ManualDemoTrade.find({ userId: user.id }).lean(),
                email ? AccessRequest.findOne({ email }).lean() : null,
                AccountApproval.findOne({ userId: user.id }).lean(),
                // Intentos de alta del gate: el borrado ya los purgaba
                // (userId o clave de buzon), pero el export no los llevaba:
                // el titular no veia una parte de sus datos (resultado y
                // motivo del alta). ipHash/mailboxKey no viajan (portableDoc).
                SignupAttempt.find(
                    mailboxKey
                        ? { $or: [{ userId: user.id }, { mailboxKey }] }
                        : { userId: user.id },
                ).lean(),
                // Suscripcion: plan/estado/periodo son datos del titular;
                // los ids de Stripe no viajan (portableDoc). Solo export:
                // el borrado no toca facturacion en este frente.
                BillingSubscription.findOne({ userId: user.id }).lean(),
                // Sesiones (IP/UA/fechas, nunca el token) y proveedores
                // vinculados (nunca tokens OAuth): datos personales que el
                // export omitia.
                db.collection('session').find(
                    { userId: user.id },
                    { projection: { ipAddress: 1, userAgent: 1, createdAt: 1, updatedAt: 1, expiresAt: 1 } },
                ).toArray(),
                db.collection('account').find(
                    { userId: user.id },
                    { projection: { providerId: 1, createdAt: 1, updatedAt: 1 } },
                ).toArray(),
                db.collection('user').findOne(
                    { _id: user.id as never },
                    {
                        projection: {
                            username: 1, emailVerified: 1, twoFactorEnabled: 1,
                            accountStatus: 1, termsVersion: 1, privacyVersion: 1,
                            legalAcceptedAt: 1, createdAt: 1, updatedAt: 1,
                        },
                    },
                ),
            ]);
        return {
            account: portableDoc(userDoc),
            manualDemo: {
                account: portableDoc(demoAccount),
                trades: demoTrades.map(portableDoc),
            },
            accessRequest: portableDoc(accessRequest),
            accountApproval: portableDoc(approval),
            signupAttempts: signupAttempts.map(portableDoc),
            billingSubscription: portableDoc(billing),
            sessions: sessions.map(portableDoc),
            linkedAccounts: linkedAccounts.map(portableDoc),
        };
    } catch {
        throw new AppError(
            'No se pudieron leer todos tus datos para la exportación. Inténtalo de nuevo en unos minutos.',
            'PRIVACY_MONGO_UNAVAILABLE',
            503,
        );
    }
}

/**
 * Descarga el JSON completo del tenant firmado y le añade el perfil que vive
 * en Mongo/Better Auth. El backend solo devuelve datos del principal firmado.
 */
export async function exportAccountData(): Promise<AccountExportResult> {
    const user = await requireAuthenticatedUser();
    const path = '/api/privacy/export';
    const identityHeaders = await researchIdentityHeaders({ method: 'GET', path });
    let response: Response;
    try {
        response = await fetch(backendUrl(path), {
            headers: { ...identityHeaders },
            cache: 'no-store',
            signal: AbortSignal.timeout(60_000),
        });
    } catch {
        throw new AppError(
            'El servicio de datos no responde. Inténtalo de nuevo en unos minutos.',
            'PRIVACY_BACKEND_UNAVAILABLE',
            503,
        );
    }
    if (!response.ok) {
        console.error(`[exportAccountData] research engine respondió ${response.status}`);
        throw new AppError(
            `La exportación falló (${response.status}). Inténtalo de nuevo.`,
            'PRIVACY_EXPORT_FAILED',
            response.status,
        );
    }
    const payload = await response.json() as Record<string, unknown>;
    const profile = await sessionProfile(user);
    const mongo = await mongoAccountData(user);
    const content = JSON.stringify(
        {
            ...payload,
            profile: {
                ...(typeof payload.profile === 'object' && payload.profile !== null
                    ? payload.profile as Record<string, unknown>
                    : {}),
                account: profile,
                // Evidencia de aceptacion y estado de la cuenta (Mongo).
                accountRecord: mongo.account,
            },
            manualDemo: mongo.manualDemo,
            accessRequest: mongo.accessRequest,
            accountApproval: mongo.accountApproval,
            signupAttempts: mongo.signupAttempts,
            billingSubscription: mongo.billingSubscription,
            sessions: mongo.sessions,
            linkedAccounts: mongo.linkedAccounts,
        },
        null,
        2,
    );
    const stamp = new Date().toISOString().slice(0, 10);
    return {
        filename: `gerarai-datos-${stamp}.json`,
        contentType: 'application/json',
        content,
    };
}

/**
 * Borrado autoservicio con reautenticación y confirmación explícita.
 *
 * 1) La frase debe coincidir con el email de la sesión (servidor, no cliente).
 * 2) Se verifica la contraseña ANTES de destruir nada.
 * 3) El backend borra Postgres + MinIO/Garage + Qdrant y solo devuelve 200 si
 *    no quedan datos. Si falla, no se toca Mongo ni la cuenta.
 * 4) Se limpian datos auxiliares de Mongo y, por último, Better Auth borra
 *    user/sessions/accounts (revocando todas las sesiones).
 */
export async function deleteAccount(input: {
    confirmation: string;
    password: string;
}): Promise<PrivacyActionResult> {
    const user = await requireAuthenticatedUser();
    const email = (user.email ?? '').trim().toLowerCase();
    if (!email) {
        return {
            success: false,
            message: 'La sesión no tiene email; no se puede confirmar el borrado.',
        };
    }
    if (input.confirmation.trim().toLowerCase() !== email) {
        return {
            success: false,
            message: 'Escribe exactamente el email de tu cuenta para confirmar.',
        };
    }
    // Cuenta OAuth-only (PAS-01): no hay contraseña que verificar. La
    // reautenticación es una sesión creada hace <=15 min por el proveedor;
    // con una sesión vieja se pide volver a entrar, nunca se borra solo
    // con la cookie de 7 días. Si no se puede saber el estado credential
    // (null), manda el camino de siempre: contraseña.
    const credential = await getCredentialState();
    const oauthOnly = Boolean(credential && !credential.hasPassword);
    if (oauthOnly && !credential?.sessionFresh) {
        return {
            success: false,
            message: 'Por seguridad, cierra sesión, vuelve a entrar con tu proveedor y repite el borrado justo después. No se ha borrado nada.',
        };
    }
    if (!oauthOnly && !input.password) {
        return { success: false, message: 'Introduce tu contraseña para reautenticarte.' };
    }

    try {
        if (!oauthOnly) {
            await callAuthEndpoint('/verify-password', { password: input.password });
        }
    } catch (error: unknown) {
        const appError = toAppError(error);
        console.error('Account deletion reauth failed:', appError.code);
        return {
            success: false,
            message: appError.statusCode === 429
                ? 'Demasiados intentos. Espera un momento antes de volver a intentarlo.'
                : appError.statusCode === 400 || appError.statusCode === 401
                    ? 'Contraseña incorrecta. No se ha borrado nada.'
                    : 'No se pudo verificar la sesión. No se ha borrado nada; inténtalo de nuevo.',
        };
    }

    const path = '/api/privacy/account';
    const body = JSON.stringify({ confirmation: 'ELIMINAR MI CUENTA' });
    const identityHeaders = await researchIdentityHeaders({
        method: 'DELETE',
        path,
        body,
    });
    let response: Response;
    try {
        response = await fetch(backendUrl(path), {
            method: 'DELETE',
            headers: {
                ...identityHeaders,
                'Content-Type': 'application/json',
            },
            body,
            cache: 'no-store',
            signal: AbortSignal.timeout(60_000),
        });
    } catch {
        return {
            success: false,
            message:
                'El servicio de datos no responde; no se ha borrado nada. '
                + 'Inténtalo de nuevo en unos minutos.',
        };
    }
    if (!response.ok) {
        console.error(`[deleteAccount] research engine respondió ${response.status}`);
        return {
            success: false,
            message:
                response.status === 502
                    ? 'No se pudo limpiar todo el almacenamiento; no se ha confirmado el borrado. Reinténtalo.'
                    : 'No se pudo borrar la cuenta. No se ha eliminado nada. Inténtalo de nuevo.',
        };
    }

    try {
        await connectToDatabase();
        const mailboxKey = emailMailboxKey(email);
        await Promise.all([
            AccessRequest.deleteMany({ email }),
            ManualDemoAccount.deleteMany({ userId: user.id }),
            ManualDemoTrade.deleteMany({ userId: user.id }),
            // Registro de aprobacion (email+nombre) e intentos de alta del
            // gate (userId y clave de buzon): antes sobrevivian al borrado.
            AccountApproval.deleteMany({ userId: user.id }),
            SignupAttempt.deleteMany(
                mailboxKey
                    ? { $or: [{ userId: user.id }, { mailboxKey }] }
                    : { userId: user.id },
            ),
        ]);
    } catch (error: unknown) {
        // Los datos de investigación ya no existen; no se finge que la cuenta
        // sigue intacta. Se aborta antes de borrar el usuario para poder
        // reintentar el resto sin recrear el tenant.
        console.error('Mongo account cleanup failed:', toAppError(error).code);
        return {
            success: false,
            message:
                'Los datos de investigación se han borrado, pero no se pudieron limpiar '
                + 'los datos auxiliares. Vuelve a intentarlo para terminar de cerrar la cuenta.',
        };
    }

    try {
        const reauthToken = createDeleteReauthToken(
            user.id,
            env.BETTER_AUTH_SECRET,
        );
        await callAuthEndpoint(
            '/delete-user',
            // OAuth-only: sin contraseña que enviar; el token firmado de
            // reautenticación (emitido tras la sesión fresca) sigue siendo
            // la puerta en beforeDelete.
            oauthOnly ? {} : { password: input.password },
            { [DELETE_REAUTH_HEADER]: reauthToken },
        );
    } catch (error: unknown) {
        console.error('Better Auth user deletion failed:', toAppError(error).code);
        return {
            success: false,
            message:
                'Tus datos de investigación se han borrado, pero la cuenta de acceso sigue '
                + 'activa. Vuelve a intentarlo para cerrarla definitivamente.',
        };
    }

    try {
        const mongoose = await connectToDatabase();
        const db = mongoose?.connection?.db;
        if (!db) {
            throw new Error('MongoDB is required to clean account residue');
        }
        await deleteAuthAccountResidue(db, user);
    } catch (error: unknown) {
        console.error('Mongo auth residue cleanup failed:', toAppError(error).code);
        return {
            success: false,
            message:
                'La cuenta de acceso se ha cerrado, pero no se pudieron borrar todos '
                + 'los datos de doble factor. Contacta con soporte para completar la limpieza.',
        };
    }

    return {
        success: true,
        message: 'Cuenta y datos eliminados. Se han cerrado todas las sesiones.',
    };
}
