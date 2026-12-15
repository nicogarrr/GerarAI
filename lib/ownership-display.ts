/** Nombres de presentación; el CIK y el nombre oficial de SEC no se alteran. */
// Import relativo con atributo: este módulo también se ejecuta en tests con
// node --experimental-strip-types, que no resuelve el alias `@/`.
import esOwnership from './i18n/messages/es/ownership.json' with { type: 'json' };
import enOwnership from './i18n/messages/en/ownership.json' with { type: 'json' };

const MANAGER_NAMES: Record<string, string> = {
  '0001067983': 'Berkshire Hathaway',
  '0002026053': 'Pershing Square',
  '0001709323': 'Himalaya Capital',
  '0000783412': 'Daily Journal',
  '0001549575': 'Dalal Street',
  '0001112520': 'Akre Capital Management',
  '0001061768': 'Baupost Group',
  '0001536411': 'Duquesne Family Office',
  '0001656456': 'Appaloosa',
  '0001040273': 'Third Point',
  '0001056831': 'Fairholme Capital',
  '0000732905': 'Tweedy, Browne',
  '0000813917': 'Harris Associates',
  '0001345471': 'Trian Fund Management',
  '0001061165': 'Lone Pine Capital',
  '0000807985': 'Southeastern',
  '0001167483': 'Tiger Global Management',
  '0001034524': 'Polen Capital',
  '0001569205': 'Fundsmith',
  '0001096343': 'Markel Group',
  '0001166559': 'Gates Foundation Trust',
  '0001317588': 'Abrams Bison Investments',
  '0001376879': 'AKO Capital',
  '0001063296': 'Atlantic Investment Management',
  '0001350694': 'Bridgewater Associates',
  '0000921669': 'Carl Icahn',
  '0001029160': 'Soros Fund Management',
  '0001135730': 'Coatue Management',
  '0001103804': 'Viking Global Investors',
};

export function ownershipManagerName(cik: string, officialName: string): string {
  return MANAGER_NAMES[cik] ?? officialName;
}

/**
 * Aviso para un 13F servido sin verificar (Auditoría A): la API ya no dice
 * «ok» cuando los totales no cuadran con el resumen del propio filing o no se
 * pudieron contrastar. Las cifras se muestran, pero nunca como verificadas.
 * Los textos viven en los diccionarios (ownership.verification.*).
 */
const VERIFICATION_KEYS = ['mismatch', 'unverified', 'partial', 'snapshot'] as const;
// Uso por literal para el guard de i18n (claves consumidas por iteración).
export const OWNERSHIP_VERIFICATION_KEY_LITERALS = [
    'ownership.verification.mismatch',
    'ownership.verification.unverified',
    'ownership.verification.partial',
    'ownership.verification.snapshot',
] as const;
const VERIFICATION_NOTE_EN: Record<string, string> = enOwnership.verification;
const VERIFICATION_NOTE_ES: Record<string, string> = esOwnership.verification;

export function holdingsVerificationNote(status: string, locale: 'es' | 'en' = 'es'): string | null {
  const table = locale === 'en' ? VERIFICATION_NOTE_EN : VERIFICATION_NOTE_ES;
  return table[status] ?? null;
}

// Uso por literal para el guard de i18n (claves consumidas por iteración).
export const OWNERSHIP_HOLDING_TYPE_KEY_LITERALS = [
    'ownership.page.type.put',
    'ownership.page.type.call',
    'ownership.page.type.shares',
    'ownership.page.type.principal',
] as const;
const HOLDING_TYPE_EN: Record<string, string> = enOwnership.page.type;
const HOLDING_TYPE_ES: Record<string, string> = esOwnership.page.type;

/**
 * Tipo de una posición 13F legible: put_call manda sobre share_type (como
 * ya hacía la página) y los códigos SEC («SH», «PRN», «PUT», «CALL») se
 * traducen; un código desconocido se muestra crudo, nunca inventado.
 */
export function holdingTypeLabel(putCall: string | null | undefined, shareType: string | null | undefined, locale: 'es' | 'en' = 'es'): string | null {
  const raw = (putCall ?? shareType)?.trim();
  if (!raw) return null;
  const table = locale === 'en' ? HOLDING_TYPE_EN : HOLDING_TYPE_ES;
  const key = raw.toUpperCase() === 'SH' ? 'shares' : raw.toUpperCase() === 'PRN' ? 'principal' : raw.toUpperCase() === 'PUT' ? 'put' : raw.toUpperCase() === 'CALL' ? 'call' : null;
  return key ? table[key] : raw;
}

/** Códigos SEC de clase (title_of_class) legibles; lo desconocido se
 *  separa y traduce («FP;P» -> «Preferentes») en vez de pintarse como código. */
const CLASS_LABELS: Record<'es' | 'en', Record<string, string>> = {
  es: {
    COM: 'Acciones ordinarias', COMMON: 'Acciones ordinarias', 'COM STK': 'Acciones ordinarias',
    'CL A': 'Clase A', 'CL B': 'Clase B', 'CL C': 'Clase C', CLASSA: 'Clase A', CLASSB: 'Clase B',
    PFD: 'Preferentes', PRF: 'Preferentes', PREF: 'Preferentes', PREFERRED: 'Preferentes',
    FP: 'Preferentes', P: 'Preferentes', RP: 'Preferentes rescatables',
    ADR: 'ADR', ADS: 'ADS', NOTE: 'Nota', NOTES: 'Notas', BOND: 'Bono', BONDS: 'Bonos',
    UNIT: 'Unidades', UNITS: 'Unidades', WTS: 'Warrants', WARRANT: 'Warrants', WARRANTS: 'Warrants',
    RIGHT: 'Derechos', RIGHTS: 'Derechos', RTS: 'Derechos', ETF: 'ETF', SHS: 'Acciones', SHARES: 'Acciones',
  },
  en: {
    COM: 'Common shares', COMMON: 'Common shares', 'COM STK': 'Common shares',
    'CL A': 'Class A', 'CL B': 'Class B', 'CL C': 'Class C', CLASSA: 'Class A', CLASSB: 'Class B',
    PFD: 'Preferred', PRF: 'Preferred', PREF: 'Preferred', PREFERRED: 'Preferred',
    FP: 'Preferred', P: 'Preferred', RP: 'Redeemable preferred',
    ADR: 'ADR', ADS: 'ADS', NOTE: 'Note', NOTES: 'Notes', BOND: 'Bond', BONDS: 'Bonds',
    UNIT: 'Units', UNITS: 'Units', WTS: 'Warrants', WARRANT: 'Warrants', WARRANTS: 'Warrants',
    RIGHT: 'Rights', RIGHTS: 'Rights', RTS: 'Rights', ETF: 'ETF', SHS: 'Shares', SHARES: 'Shares',
  },
};

export function holdingClassLabel(raw: string | null | undefined, locale: 'es' | 'en' = 'es'): string | null {
  const text = raw?.trim();
  if (!text) return null;
  const table = CLASS_LABELS[locale];
  const whole = table[text.toUpperCase().replace(/\s+/g, ' ')];
  if (whole) return whole;
  const generic = locale === 'en' ? 'Class as filed' : 'Clase declarada en el filing';
  // Código corto desconocido («FP», «P», «XYZ»): genérico, nunca el código
  // crudo. Un título descriptivo largo sí es texto legible y se conserva.
  const tokenLabel = (token: string): string =>
    table[token.toUpperCase()] ?? (/^[A-Za-z]{1,4}$/.test(token) ? generic : token);
  if (/[;\/]/.test(text)) {
    return [...new Set(text.split(/[;\/]+/).map((part) => tokenLabel(part.trim())).filter(Boolean))].join(' · ');
  }
  return tokenLabel(text);
}
