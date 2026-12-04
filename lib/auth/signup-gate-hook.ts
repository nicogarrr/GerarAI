import { clientIp, hashIp } from '@/lib/access-request-ip';
import {
    evaluateSignup,
    resolveGateConfig,
    verifyFormToken,
    type GateDecision,
    type GateInputs,
} from '@/lib/auth/signup-gate';

type Env = Record<string, string | undefined>;

export type GateDeps = {
    readSwitchMode: () => Promise<GateInputs['switchMode']>;
    readCounters: (ipHash: string, email: unknown) => Promise<GateInputs['counters']>;
    recordAttempt: (args: {
        ipHash: string;
        email: unknown;
        outcome: 'rejected' | 'pending' | 'approved';
        reason: string;
    }) => Promise<string | null>;
};

/** Campos extra que el formulario manda junto al alta (nombres fijos del contrato). */
export const GATE_HONEYPOT_FIELD = 'website';
export const GATE_TOKEN_FIELD = 'formToken';

/** Tope de espera de la BD de la puerta: un Mongo lento nunca bloquea el alta (queda pending). */
export const GATE_IO_TIMEOUT_MS = 1500;

function withTimeout<T>(work: Promise<T>, ms: number): Promise<T> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error('gate_timeout')), ms);
    });
    return Promise.race([work, timeout]).finally(() => clearTimeout(timer));
}

/**
 * Decide un alta con los datos de la peticion y deja constancia del intento.
 * Nunca lanza: si algo falla por dentro, la cuenta queda pending (fail-closed).
 * Devuelve el id del intento para enlazarlo luego con el usuario creado.
 */
export async function decideSignup(args: {
    body: unknown;
    headers: Headers | undefined;
    env: Env;
    deps: GateDeps;
    nowMs?: number;
    ioTimeoutMs?: number;
}): Promise<{ decision: GateDecision; attemptId: string | null }> {
    const { body, headers, env, deps } = args;
    const config = resolveGateConfig(env);
    const fields = (body && typeof body === 'object' ? body : {}) as Record<string, unknown>;
    const email = fields.email;
    try {
        const ipHash = hashIp(
            clientIp(headers?.get('x-forwarded-for'), headers?.get('x-real-ip')),
            env.BETTER_AUTH_SECRET ?? '',
        );
        const [switchMode, counters] = await withTimeout(
            Promise.all([deps.readSwitchMode(), deps.readCounters(ipHash, email)]),
            args.ioTimeoutMs ?? GATE_IO_TIMEOUT_MS,
        );
        const decision = evaluateSignup({
            config,
            email,
            honeypot: fields[GATE_HONEYPOT_FIELD],
            formToken: verifyFormToken(fields[GATE_TOKEN_FIELD], env.BETTER_AUTH_SECRET, config, args.nowMs),
            switchMode,
            counters,
        });
        const attemptId = await withTimeout(
            deps.recordAttempt({
                ipHash,
                email,
                outcome: decision.action === 'reject' ? 'rejected' : decision.action === 'approve' ? 'approved' : 'pending',
                reason: decision.reason,
            }),
            args.ioTimeoutMs ?? GATE_IO_TIMEOUT_MS,
        ).catch(() => null);
        return { decision, attemptId };
    } catch {
        return { decision: { action: 'pending', reason: 'gate_error' }, attemptId: null };
    }
}
