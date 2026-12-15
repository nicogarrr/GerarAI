/**
 * Resúmenes de sesión: antes de la apertura, a mediodía, al cierre y
 * semanal. Horario en hora de Madrid, pensado para quien sigue Europa
 * y Estados Unidos desde España:
 * - antes de la apertura (08:30, lunes a viernes): cómo viene el día;
 * - mediodía (14:00): Europa en marcha y futuros de EE. UU. antes de
 *   su apertura;
 * - cierre (22:15): Europa cerrada y EE. UU. recién cerrado;
 * - semanal (domingo 19:00): balance de la semana y semana entrante.
 *
 * El resumen de datos es determinista (sale del pulso de índices, sin
 * modelo). La parte redactada por IA es opcional y se pide a mano:
 * si el Cerebro no puede arrancar (cuota, pausa), el estado se declara
 * tal cual con su motivo y su fecha de vuelta si el backend la conoce.
 * Nunca se presenta un texto de plantilla como si lo hubiera escrito
 * el modelo.
 *
 * Módulo puro, sin imports de servidor: se prueba con vitest.
 */

export type ResumenSlot = 'preapertura' | 'mediodia' | 'cierre' | 'semanal';

export interface ResumenHorario {
    slot: ResumenSlot;
    /** Hora de Madrid en formato HH:MM. */
    hora: string;
    /** Días de la semana (0 = domingo) en que toca este resumen. */
    dias: readonly number[];
}

export const RESUMENES_HORARIO: readonly ResumenHorario[] = [
    { slot: 'preapertura', hora: '08:30', dias: [1, 2, 3, 4, 5] },
    { slot: 'mediodia', hora: '14:00', dias: [1, 2, 3, 4, 5] },
    { slot: 'cierre', hora: '22:15', dias: [1, 2, 3, 4, 5] },
    { slot: 'semanal', hora: '19:00', dias: [0] },
];

export function isResumenSlot(value: unknown): value is ResumenSlot {
    return value === 'preapertura' || value === 'mediodia' || value === 'cierre' || value === 'semanal';
}

/**
 * Plazos de espera de /resumenes (carga fría): la página no puede quedar
 * bloqueada tras el pulso ni tras la sonda de IA.
 *
 * - Pulso: en caliente la caché de live-quotes responde al instante
 *   (TTL 55 s + stale-while-revalidate 600 s, con su fecha a la vista).
 *   En frío son ~40 símbolos a Yahoo con concurrencia 6 y 8 s por
 *   símbolo: el peor caso ronda los 56 s esperando a la última oleada.
 *   Pasados 3 s se pinta el vacío honesto con reintento manual; la
 *   carga NO se cancela, sigue en segundo plano y puebla la caché, así
 *   que el reintento (o la siguiente visita) ya encuentra la foto.
 * - Disponibilidad IA: es solo una sonda para declarar la pausa al
 *   entrar; sin plazo heredaba el presupuesto global del motor
 *   (15 s + reintento de timeout = hasta 24 s) bloqueando una página
 *   cuyo contenido útil (horario + pulso) no depende de ella. A los
 *   1,5 s se sigue sin afirmar nada, como cuando la sonda falla.
 */
export const RESUMENES_PULSO_PLAZO_MS = 3_000;
export const RESUMENES_DISPONIBILIDAD_PLAZO_MS = 1_500;

/**
 * Espera `promesa` como mucho `plazoMs`; si vence el plazo o la promesa
 * rechaza, devuelve `respaldo`. La promesa subyacente no se cancela
 * (su resultado tardío puede poblar la caché compartida) y su rechazo
 * tardío queda absorbido: nunca un unhandled rejection por dejar de
 * esperar. Un plazo no positivo o no finito espera sin límite.
 */
export async function conPlazo<T>(promesa: Promise<T>, plazoMs: number, respaldo: T): Promise<T> {
    const segura = promesa.catch(() => respaldo);
    if (!Number.isFinite(plazoMs) || plazoMs <= 0) return segura;
    let temporizador: ReturnType<typeof setTimeout> | undefined;
    try {
        return await Promise.race([
            segura,
            new Promise<T>((resolve) => {
                temporizador = setTimeout(() => resolve(respaldo), plazoMs);
            }),
        ]);
    } finally {
        if (temporizador !== undefined) clearTimeout(temporizador);
    }
}

interface MadridAhora {
    /** 0 = domingo … 6 = sábado, en Madrid. */
    diaSemana: number;
    /** Minutos desde medianoche en Madrid. */
    minutos: number;
}

export function madridAhora(ahora: Date): MadridAhora {
    const partes = new Intl.DateTimeFormat('en-US', {
        timeZone: 'Europe/Madrid',
        weekday: 'short',
        hour: '2-digit',
        minute: '2-digit',
        hourCycle: 'h23',
    }).formatToParts(ahora);
    const get = (type: string) => partes.find((p) => p.type === type)?.value ?? '';
    const dias: Record<string, number> = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
    return {
        diaSemana: dias[get('weekday')] ?? 0,
        minutos: Number(get('hour')) * 60 + Number(get('minute')),
    };
}

function minutosDe(hora: string): number {
    const [h, m] = hora.split(':').map(Number);
    return h * 60 + m;
}

export interface ResumenMomento {
    /** Último resumen cuyo momento ya ha llegado; null si aún no toca ninguno esta semana. */
    vigente: ResumenSlot | null;
    /** Próximo resumen programado. */
    siguiente: ResumenSlot;
    /** Días que faltan para el siguiente (0 = hoy), en Madrid. */
    siguienteEnDias: number;
    /** Hora de Madrid del siguiente resumen. */
    siguienteHora: string;
}

/**
 * Qué resumen toca ahora y cuál viene después, recorriendo la semana
 * hacia atrás (vigente) y hacia adelante (siguiente) desde el momento
 * actual en Madrid. El sábado, el vigente es el cierre del viernes y
 * el siguiente el semanal del domingo.
 */
export function resumenMomento(ahora: Date): ResumenMomento {
    const { diaSemana, minutos } = madridAhora(ahora);
    let vigente: ResumenSlot | null = null;
    let vigenteDistancia = Infinity;
    let siguiente: ResumenSlot = 'preapertura';
    let siguienteEnDias = 0;
    let siguienteHora = '08:30';
    let siguienteDistancia = Infinity;
    for (const horario of RESUMENES_HORARIO) {
        for (const dia of horario.dias) {
            const deltaDias = dia - diaSemana;
            const deltaMinutos = deltaDias * 1440 + minutosDe(horario.hora) - minutos;
            if (deltaMinutos <= 0 && -deltaMinutos < vigenteDistancia) {
                vigenteDistancia = -deltaMinutos;
                vigente = horario.slot;
            }
            const haciaAdelante = deltaMinutos > 0 ? deltaMinutos : deltaMinutos + 7 * 1440;
            if (haciaAdelante < siguienteDistancia) {
                siguienteDistancia = haciaAdelante;
                siguiente = horario.slot;
                siguienteHora = horario.hora;
                siguienteEnDias = Math.floor((minutos + haciaAdelante) / 1440);
            }
        }
    }
    // El vigente de la semana anterior (p. ej. lunes 07:00: el semanal
    // del domingo) también cuenta si no ha llegado ninguno esta semana.
    if (vigente === null) {
        let mejor = Infinity;
        for (const horario of RESUMENES_HORARIO) {
            for (const dia of horario.dias) {
                const deltaMinutos = (dia - diaSemana) * 1440 + minutosDe(horario.hora) - minutos - 7 * 1440;
                if (-deltaMinutos < mejor) {
                    mejor = -deltaMinutos;
                    vigente = horario.slot;
                }
            }
        }
    }
    return { vigente, siguiente, siguienteEnDias, siguienteHora };
}

/** Disponibilidad del Cerebro, en la forma que devuelve el backend. */
export interface DisponibilidadIA {
    can_start: boolean;
    state: string;
    reason: string;
    resets_at: string | null;
    retry_after_seconds: number | null;
}

export type EstadoResumenIA =
    | { estado: 'disponible' }
    | {
          estado: 'en_pausa';
          reason: string;
          resetsAt: string | null;
          retryAfterSeconds: number | null;
      };

/**
 * Traduce la disponibilidad a estado visible. Si el backend no
 * responde (null), se declara la pausa sin motivo inventado: la
 * pantalla muestra el resumen de datos y dice que la redacción IA no
 * está disponible ahora.
 */
export function estadoResumenIA(disponibilidad: DisponibilidadIA | null): EstadoResumenIA {
    if (disponibilidad?.can_start) return { estado: 'disponible' };
    return {
        estado: 'en_pausa',
        reason: disponibilidad?.reason ?? 'not_probed',
        resetsAt: disponibilidad?.resets_at ?? null,
        retryAfterSeconds: disponibilidad?.retry_after_seconds ?? null,
    };
}
