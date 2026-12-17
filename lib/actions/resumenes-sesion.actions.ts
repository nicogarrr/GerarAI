'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { isResumenesSesionEnabled } from '@/lib/config/hoy-resumenes';
import { getAiAvailability } from '@/lib/actions/ai-availability.actions';
import { chatWithPortfolio } from '@/lib/actions/brain.actions';
import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { pulsoHoy, textoBases } from '@/lib/market/pulso-hoy';
import { createTranslator } from '@/lib/i18n/translate';
import {
    RESUMENES_DISPONIBILIDAD_PLAZO_MS,
    RESUMENES_PULSO_PLAZO_MS,
    conPlazo,
    estadoResumenIA,
    isResumenSlot,
    type ResumenSlot,
} from '@/lib/market/resumenes-sesion';

export type GenerarResumenResult =
    | { estado: 'ok'; texto: string; fuentes: number }
    | { estado: 'en_pausa'; reason: string; resetsAt: string | null }
    | { estado: 'error' };

const ENFOQUE: Record<ResumenSlot, string> = {
    preapertura: 'antes de la apertura europea: qué ha pasado en Asia y en los futuros, y qué vigilar hoy',
    mediodia: 'a mediodía: cómo va Europa y qué anticipan los futuros de Estados Unidos antes de su apertura',
    cierre: 'al cierre: balance de la sesión europea y estadounidense y qué queda abierto para mañana',
    semanal: 'semanal: balance de la semana y principales referencias de la semana entrante',
};

/**
 * Redacción IA de un resumen de sesión, solo a petición del usuario
 * (nunca al cargar la página: no se gasta cuota sin que lo pida).
 *
 * Degradación honesta: si el Cerebro no puede arrancar —cuota agotada
 * incluida— se devuelve el estado en pausa con su motivo y su fecha
 * de renovación si el backend la conoce, sin generar texto. Si puede
 * arrancar, la petición lleva las cifras del pulso calculadas en el
 * servidor para que la redacción parta de los datos de la pantalla.
 */
export async function generarResumenIA(slot: ResumenSlot): Promise<GenerarResumenResult> {
    if (!isResumenesSesionEnabled() || !isResumenSlot(slot)) return { estado: 'error' };
    const user = await requireAuthenticatedUser();
    // Sonda acotada: sin plazo heredaba 15 s + reintento del motor y el
    // botón quedaba «generando» sin generar nada. Si la sonda no
    // responde a tiempo (null) no se inventa una pausa: decide la
    // propia llamada al Cerebro, que ya declara cuota agotada con su
    // fecha. Solo una pausa conocida bloquea de entrada.
    const disponibilidad = await conPlazo(
        getAiAvailability('analysis'),
        RESUMENES_DISPONIBILIDAD_PLAZO_MS,
        null,
    );
    if (disponibilidad !== null) {
        const estado = estadoResumenIA(disponibilidad);
        if (estado.estado === 'en_pausa') {
            return { estado: 'en_pausa', reason: estado.reason, resetsAt: estado.resetsAt };
        }
    }
    // Pulso acotado igual que en la página: en frío no se espera a las
    // ~40 cotizaciones para redactar; sin foto, las cifras se declaran
    // ausentes y la carga sigue poblando la caché en segundo plano.
    const snapshot = await conPlazo(getLiveMarketGroup('indice'), RESUMENES_PULSO_PLAZO_MS, null);
    const pulso = pulsoHoy(snapshot?.groups[0]?.quotes ?? []);
    const cifras = pulso.tono === 'sin_datos'
        ? 'Ahora mismo no hay índices con cambio medible en el panel de mercados.'
        : `Pulso de índices del ${pulso.fechaSesion} (Madrid): ${pulso.suben} suben y ${pulso.bajan} bajan de ${pulso.medidos} medidos; `
            + `variación mediana ${pulso.medianaPct?.toFixed(2)} %; tono ${pulso.tono}. `
            + textoBases(pulso, createTranslator('es'), day => day)
            + (pulso.sesionVerificada ? '.' : '. Cita las bases y no presentes estos cambios como diarios.');
    try {
        const respuesta = await chatWithPortfolio(
            `Redacta el resumen de mercado ${ENFOQUE[slot]}. ${cifras} `
            + 'Usa solo datos con fuente, cita las fuentes y separa hechos de interpretación. '
            + 'Es investigación de mercado, no una recomendación de inversión.',
            user.id,
        );
        if (!respuesta.success || !respuesta.message.trim()) {
            if (respuesta.quotaExhausted) {
                return { estado: 'en_pausa', reason: 'quota', resetsAt: respuesta.quotaResetsAt };
            }
            return { estado: 'error' };
        }
        return { estado: 'ok', texto: respuesta.message, fuentes: respuesta.citations.length };
    } catch {
        return { estado: 'error' };
    }
}
