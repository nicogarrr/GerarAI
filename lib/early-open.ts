/** Retiene los clics sobre HTML visible antes de hidratar los onClick.
 * El layout sirve este script con nonce antes de los gatillos. Cada gatillo
 * se marca al montar; desde entonces React es el único dueño del clic.
 * Se detiene la propagación temprana para evitar la reproducción de React.
 * Los consumidores borran la intención al abrir, nunca en la próxima ruta.
 */
import { BRAIN_OWNER_ATTR, OPEN_BRAIN_PENDING_KEY } from '@/lib/brain/open-brain';

/** Marca de apertura pendiente del menú móvil (no la consume nadie más). */
export const EARLY_OPEN_NAV_KEY = 'gerarai:open-nav:pending';

/** Marca de apertura pendiente de la alerta rápida de la ficha de research. */
export const EARLY_OPEN_ALERT_KEY = 'gerarai:open-alert:pending';

/** Marca de apertura pendiente del buscador (lupa móvil / botón / texto). */
export const EARLY_OPEN_SEARCH_KEY = 'gerarai:open-search:pending';

/** Atributo que marca un gatillo cubierto por la captura pre-hidratación. */
export const EARLY_OPEN_ATTR = 'data-early-open';

/** Detalle opcional del gatillo (JSON ya escapado por React al pintar). */
export const EARLY_OPEN_DETAIL_ATTR = 'data-early-open-detail';

/** Nombre del input del formulario cuyo valor vivo completa el detalle. */
export const EARLY_OPEN_QUESTION_ATTR = 'data-early-open-question';

/**
 * Fuente única del script inline: se evalúa tal cual en jsdom en los tests,
 * así lo probado es exactamente lo que se sirve en el HTML. Sin imports ni
 * sintaxis moderna: tiene que correr en el primer tick del documento.
 */
export const EARLY_OPEN_CAPTURE_JS = `(function(){
    // Detalle retenido de un gatillo brain: el JSON del atributo mas la
    // pregunta viva del formulario, cuando el gatillo declara su input. El
    // valor del input SI existe antes de hidratar (el DOM nativo acepta
    // texto); solo falta el handler de React. undefined = sin intento.
    function brainDetail(trigger) {
        var detail = trigger.getAttribute('${EARLY_OPEN_DETAIL_ATTR}');
        var parsed = null;
        if (detail) {
            try {
                var candidate = JSON.parse(detail);
                if (candidate && typeof candidate === 'object' && !Array.isArray(candidate)) parsed = candidate;
            } catch (err) {}
        }
        var questionName = trigger.getAttribute('${EARLY_OPEN_QUESTION_ATTR}');
        if (questionName) {
            var form = trigger.closest('form');
            var field = form && form.elements ? form.elements.namedItem(questionName) : null;
            var text = field && typeof field.value === 'string' ? field.value.trim() : '';
            // El mismo contrato que el submit hidratado: trim y menos de 3
            // letras no es intento; el tope del input es 2000.
            if (text.length < 3) return undefined;
            parsed = parsed || {};
            parsed.question = text.slice(0, 2000);
        }
        return parsed;
    }
    function retainBrain(trigger) {
        var parsed = brainDetail(trigger);
        if (parsed === undefined) return;
        // GlobalBrain ya hidratado: va por evento directo; si no, handoff
        // en sessionStorage (lo recoge al montar). Nunca los dos a la vez.
        if (document.documentElement.hasAttribute('data-brain-ready')) {
            window.dispatchEvent(new CustomEvent('gerarai:open-brain', { detail: parsed }));
            return;
        }
        var root = document.querySelector('[${BRAIN_OWNER_ATTR}]');
        var owner = root && root.getAttribute('${BRAIN_OWNER_ATTR}');
        if (!owner) return;
        var path = window.location.pathname;
        try { window.sessionStorage.setItem(${JSON.stringify(OPEN_BRAIN_PENDING_KEY)}, JSON.stringify({ owner: owner, source: path, target: path, at: Date.now(), detail: parsed })); } catch (err) {}
    }
    document.addEventListener('click', function (event) {
        var target = event.target;
        var trigger = target && target.closest ? target.closest('[${EARLY_OPEN_ATTR}]') : null;
        if (!trigger) return;
        // Gatillo ya hidratado: React atiende el clic; escribir la marca
        // abriria el panel DOS veces (o una, en la siguiente navegacion).
        if (trigger.closest('[data-hydrated="1"]')) return;
        var kind = trigger.getAttribute('${EARLY_OPEN_ATTR}');
        if (kind !== 'brain' && kind !== 'mobile-nav' && kind !== 'alert' && kind !== 'search') return;
        // Este clic ya tiene dueño: no dejar que React lo reproduzca además
        // cuando hidrate su raíz. El siguiente clic hidratado sí llega a React.
        // preventDefault frena el submit nativo de un formulario aún sin
        // onSubmit hidratado (BrainAskForm): la página no recarga y la
        // apertura retenida ocurre aquí mismo.
        event.stopPropagation();
        event.preventDefault();
        if (kind === 'brain') {
            retainBrain(trigger);
        } else if (kind === 'mobile-nav') {
            try { window.sessionStorage.setItem(${JSON.stringify(EARLY_OPEN_NAV_KEY)}, '1'); } catch (err) {}
            // sessionStorage bloqueado: el usuario reintenta ya hidratado.
        } else if (kind === 'search') {
            // La lupa móvil es el gesto de búsqueda en pantallas estrechas y
            // era el único gatillo de cabecera sin retención: tocarla antes
            // de hidratar (red lenta) no hacía nada y el toque se perdía.
            // Se guarda la variante del gatillo (icon/button/text) para que
            // solo esa instancia abra la paleta al montar —en móvil conviven
            // el botón de escritorio oculto y la lupa— y la ruta, para que
            // una intención abandonada no abra el buscador en otra página.
            var variant = trigger.getAttribute('${EARLY_OPEN_DETAIL_ATTR}') || '';
            try { window.sessionStorage.setItem(${JSON.stringify(EARLY_OPEN_SEARCH_KEY)}, JSON.stringify({ variant: variant, path: window.location.pathname, at: Date.now() })); } catch (err) {}
        } else if (kind === 'alert') {
            // Alerta rápida de la ficha: la intención guarda la IDENTIDAD del
            // gatillo (data-early-open-detail con {ticker}). Si el usuario
            // navega a otra ficha antes de hidratar, el montaje de aquella la
            // descarta: solo el ticker retenido abre su popover.
            var alertDetail = trigger.getAttribute('${EARLY_OPEN_DETAIL_ATTR}');
            try { window.sessionStorage.setItem(${JSON.stringify(EARLY_OPEN_ALERT_KEY)}, alertDetail || '{}'); } catch (err) {}
        }
    }, true);
    // Enter en el input de un formulario aún sin onSubmit hidratado: no hay
    // clic, el submit nativo recargaría la página. Mismo reten y contrato.
    document.addEventListener('submit', function (event) {
        var form = event.target;
        var trigger = form && form.querySelector ? form.querySelector('[${EARLY_OPEN_ATTR}="brain"]') : null;
        if (!trigger) return;
        if (trigger.closest('[data-hydrated="1"]')) return;
        event.stopPropagation();
        event.preventDefault();
        retainBrain(trigger);
    }, true);
})();`;

/** Callback-ref que marca un gatillo como hidratado al hacer commit React. */
export function markEarlyOpenHydrated(el: Element | null): void {
    el?.setAttribute('data-hydrated', '1');
}

/**
 * Consume la intención de buscador retenida pre-hidratación: true solo si
 * la variante retenida es la de ESTA instancia y sigue en la misma ruta.
 * Otra variante no la consume (la suya monta en el mismo commit de
 * cabecera); una intención de otra ruta o caducada se descarta.
 */
export function consumeEarlySearchOpen(variant: string): boolean {
    if (typeof window === 'undefined') return false;
    let raw: string | null;
    try {
        raw = window.sessionStorage.getItem(EARLY_OPEN_SEARCH_KEY);
    } catch {
        return false;
    }
    if (!raw) return false;
    try {
        const parsed: unknown = JSON.parse(raw);
        const pending = parsed as { variant?: unknown; path?: unknown; at?: unknown } | null;
        const fresh = typeof pending?.at === 'number' && Date.now() - pending.at < 30_000;
        if (!fresh || pending?.path !== window.location.pathname) {
            window.sessionStorage.removeItem(EARLY_OPEN_SEARCH_KEY);
            return false;
        }
        if (pending?.variant !== variant) return false;
        window.sessionStorage.removeItem(EARLY_OPEN_SEARCH_KEY);
        return true;
    } catch {
        try { window.sessionStorage.removeItem(EARLY_OPEN_SEARCH_KEY); } catch { /* bloqueado */ }
        return false;
    }
}

/** Lee y borra una marca de apertura pendiente (una sola vez); null si no hay. */
function takePendingOpen(key: string): string | null {
    if (typeof window === 'undefined') return null;
    try {
        const raw = window.sessionStorage.getItem(key);
        if (raw) window.sessionStorage.removeItem(key);
        return raw;
    } catch {
        // sessionStorage bloqueado: nada que consumir.
        return null;
    }
}

/** Lee y borra la marca de apertura pendiente del menú móvil (una sola vez). */
export function consumeEarlyNavOpen(): boolean {
    return Boolean(takePendingOpen(EARLY_OPEN_NAV_KEY));
}

/**
 * Consume la intención de alerta retenida pre-hidratación (una sola vez):
 * devuelve true solo si el ticker retenido es el de ESTE gatillo. La
 * intención de otra ficha se descarta (se borra igualmente), nunca se aplaza.
 */
export function consumeEarlyAlertOpen(ticker: string): boolean {
    const raw = takePendingOpen(EARLY_OPEN_ALERT_KEY);
    if (!raw) return false;
    try {
        const parsed: unknown = JSON.parse(raw);
        const pending = (parsed as { ticker?: unknown } | null)?.ticker;
        return typeof pending === 'string' && pending.trim().toUpperCase() === ticker.trim().toUpperCase();
    } catch {
        return false;
    }
}
