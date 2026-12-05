/**
 * Enrutado de preguntas "de biblioteca" del Cerebro global (sin contexto de
 * doctrina ni guía de ticker) al RAG de doctrina (/api/knowledge/chat).
 *
 * Informe QA 5-dic, Cerebro: «qué dice la biblioteca sobre el margen de
 * seguridad» se mandaba al chat general, que respondía desde otros datos en
 * vez de desde la doctrina con sus fuentes (autor, carta, página). Con esta
 * guarda esas preguntas usan el mismo endpoint que el modo biblioteca, cuyas
 * citas son literales y verificadas aunque la síntesis LLM no esté disponible.
 *
 * Espejo de `_DOCTRINE_CUE_RE` / `_DOCTRINE_QUALIFIED_RE` de
 * data-engine/app/services/chat_service.py: si cambian allí, cambian aquí.
 * `\b` en JS es ASCII (Python es Unicode), así que las fronteras se escriben
 * con `\p{L}` para que "inversión" cuente como palabra igual que en Python.
 */

const WORD_LEFT = /(^|[^\p{L}\p{N}_])/u;
const WORD_RIGHT = /(?=$|[^\p{L}\p{N}_])/u;

const withWordBoundaries = (body: string): RegExp =>
    new RegExp(`${WORD_LEFT.source}(?:${body})${WORD_RIGHT.source}`, 'iu');

// doctrina | biblioteca | buffett | munger | howard marks | fundsmith |
// smithson | numantia | azvalor | magallanes | value investing | inversión en valor
const DOCTRINE_CUE_RE = withWordBoundaries(
    'doctrina|biblioteca|buffett|munger|howard\\s+marks|fundsmith|smithson|numantia|azvalor|magallanes|value\\s+investing|inversi[oó]n\\s+en\\s+valor',
);

// carta(s) a (los) accionistas/inversores | carta(s) de inversión/fondos/gestores |
// principios/filosofía de (la) inversión. "carta a mi banco" o "a principios
// de año" NO casan: solo términos cualificados (misma regla que el backend).
const DOCTRINE_QUALIFIED_RE = withWordBoundaries(
    'cartas?\\s+(?:a\\s+(?:los\\s+)?)?(?:accionistas|inversores)|cartas?\\s+de\\s+(?:inversi[oó]n|fondos?|gestores?)|(?:principios|filosof[ií]a)\\s+de\\s+(?:la\\s+)?inversi[oó]n',
);

// "mi cartera / mis posiciones / my portfolio": doctrina + cartera la atiende
// el chat general por la ruta mixta (doctrina + posiciones guardadas), que el
// endpoint de biblioteca no puede reproducir.
const PORTFOLIO_SELF_RE = withWordBoundaries(
    '(?:mi|mis)\\s+(?:cartera|posici[oó]n(?:es)?|inversi[oó]n(?:es)?|acciones|holdings)|my\\s+(?:portfolio|positions|holdings)',
);

// Un ticker explícito (MSFT, SAN.MC): la pregunta pinta a empresa y el chat
// general aplica el contexto de empresa; la biblioteca no filtra por ticker.
// Mínimo 2 letras para no casar con la "A" que abre frase en castellano.
const TICKER_TOKEN_RE = /\b[A-Z]{2,5}(?:\.[A-Z]{1,3})?\b/;

/** Límite del endpoint de biblioteca (askKnowledge valida 3..1200). */
const MAX_QUESTION_LENGTH = 1200;

/**
 * True solo si la pregunta es claramente de doctrina/biblioteca y no mezcla
 * cartera ni ticker: esas van al chat general (ruta mixta o de empresa).
 */
export function isDoctrineLibraryQuestion(question: string): boolean {
    const text = (question ?? '').trim();
    if (text.length < 3 || text.length > MAX_QUESTION_LENGTH) return false;
    if (!DOCTRINE_CUE_RE.test(text) && !DOCTRINE_QUALIFIED_RE.test(text)) return false;
    if (PORTFOLIO_SELF_RE.test(text)) return false;
    if (TICKER_TOKEN_RE.test(text)) return false;
    return true;
}
