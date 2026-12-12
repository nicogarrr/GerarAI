/**
 * Sello Lean 4 de la tesis (Fase 1) y supuestos rivales de expertos (Fase 3).
 *
 * Contrato con el backend: el payload de tesis puede traer un sello opcional
 * `{ label_es, label_en, sha256, verified_at, evidence_identity, ticker,
 * version }` SOLO cuando la prueba Lean compiló, y los supuestos rivales como
 * lista `{ expert, label_es, label_en, sha256, compiled }`. El nombre del
 * campo contenedor aún puede variar entre equipos, así que se consume de
 * forma defensiva: ausente o mal formado = no se pinta nada y el
 * comportamiento es idéntico al de antes del sello. Nunca se inventa un
 * sello: sin un sha256 plausible no hay insignia.
 */

export type LeanSeal = {
    labelEs: string | null;
    labelEn: string | null;
    sha256: string;
    verifiedAt: string | null;
    evidenceIdentity: string | null;
    ticker: string | null;
    version: number | null;
    proofUrl: string | null;
};

export type RivalAssumptionSet = {
    expert: string;
    labelEs: string | null;
    labelEn: string | null;
    sha256: string | null;
    compiled: boolean;
};

const SEAL_FIELDS = ['lean_seal', 'leanSeal', 'formal_seal', 'verification_seal', 'seal'] as const;
const RIVAL_FIELDS = [
    'rival_assumptions',
    'expert_rival_assumptions',
    'rivalAssumptions',
    'lean_rivals',
    'rival_seals',
    'expert_dissent',
] as const;
const PROOF_URL_FIELDS = ['proof_url', 'lean_url', 'file_url', 'url', 'href'] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
    return typeof value === 'string' && value.trim() ? value.trim() : null;
}

/** Un sha256 de verdad: hex largo. Corto o con pinta de placeholder no sella nada. */
function sha256(value: unknown): string | null {
    const raw = text(value)?.toLowerCase();
    return raw && /^[a-f0-9]{32,64}$/.test(raw) ? raw : null;
}

/** Solo http(s) o ruta interna de la app: un enlace a la prueba nunca ejecuta nada. */
function safeProofUrl(value: unknown): string | null {
    const raw = text(value);
    if (!raw) return null;
    if (raw.startsWith('/') && !raw.startsWith('//')) return raw;
    try {
        const parsed = new URL(raw);
        return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.href : null;
    } catch {
        return null;
    }
}

function parseSeal(raw: unknown): LeanSeal | null {
    if (!isRecord(raw)) return null;
    const digest = sha256(raw.sha256);
    if (!digest) return null;
    const verifiedAt = text(raw.verified_at);
    const version = typeof raw.version === 'number' && Number.isFinite(raw.version) ? raw.version : null;
    let proofUrl: string | null = null;
    for (const field of PROOF_URL_FIELDS) {
        proofUrl = safeProofUrl(raw[field]);
        if (proofUrl) break;
    }
    return {
        labelEs: text(raw.label_es),
        labelEn: text(raw.label_en),
        sha256: digest,
        verifiedAt: verifiedAt && !Number.isNaN(Date.parse(verifiedAt)) ? verifiedAt : null,
        evidenceIdentity: text(raw.evidence_identity),
        ticker: text(raw.ticker),
        version,
        proofUrl,
    };
}

/** Sello de un payload de tesis (o del sello ya suelto); null si no hay prueba compilada. */
export function extractLeanSeal(payload: unknown): LeanSeal | null {
    if (!isRecord(payload)) return null;
    for (const field of SEAL_FIELDS) {
        const seal = parseSeal(payload[field]);
        if (seal) return seal;
    }
    // Contrato real del backend (8378): el sello viaja persistido en
    // valuation_basis.lean_seal dentro del payload de tesis.
    if (isRecord(payload.valuation_basis)) {
        const seal = parseSeal(payload.valuation_basis.lean_seal);
        if (seal) return seal;
    }
    // El propio payload puede ser el sello.
    return parseSeal(payload);
}

function parseRival(raw: unknown): RivalAssumptionSet | null {
    if (!isRecord(raw)) return null;
    const expert = text(raw.expert);
    if (!expert) return null;
    const digest = sha256(raw.sha256);
    return {
        expert,
        labelEs: text(raw.label_es),
        labelEn: text(raw.label_en),
        sha256: digest,
        // «Compilado» sin hash comprobable no se vende como verificado.
        compiled: raw.compiled === true && digest !== null,
    };
}

/** Supuestos rivales de expertos; [] si el payload no los trae (nada que pintar). */
export function extractRivalAssumptions(payload: unknown): RivalAssumptionSet[] {
    if (!isRecord(payload)) return [];
    for (const field of RIVAL_FIELDS) {
        const list = payload[field];
        if (Array.isArray(list)) {
            return list.map(parseRival).filter((rival): rival is RivalAssumptionSet => rival !== null);
        }
    }
    return [];
}

export function shortHash(digest: string): string {
    return digest.slice(0, 12);
}
