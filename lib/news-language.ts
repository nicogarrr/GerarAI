// Regla espejo de needs_translation (data-engine/app/services/public_headline_translation.py):
// el botón «Traducir» aparece exactamente cuando el backend intentará traducir.
// Tester 4 nº6 (19-oct-2026): filas Yahoo con y sin botón por huecos de la
// heurística inglesa. Decisión del auditor: sin marcas claras NO es traducible
// («Inditex bate previsiones» no gasta presupuesto), salvo señal latina-inglesa
// explícita: titular en Title Case de >=3 palabras, convención de prensa anglosajona.
// Paridad con Python (objeción del auditor, 19-oct): el \b de JS es ASCII y rompe
// con acentos («compañías» casaba «as» como palabra inglesa); se usan lookarounds
// Unicode con flag u en lugar de \b, equivalentes al \b Unicode de Python.
const WORD_L = String.raw`(?<![\p{L}\p{N}_])`;
const WORD_R = String.raw`(?![\p{L}\p{N}_])`;
const NON_LATIN = /[\u0370-\u03ff\u0400-\u052f\u0600-\u06ff\u0900-\u097f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/;
const ENGLISH_MARK = new RegExp(WORD_L + '(the|with|says|shares|stocks|earnings|reports|raises|falls|after|amid|outlook|growth|investors|market|billion|million|revenue|warns|cuts|for|and|as|to|in|unveils|launches|signs|wins|beats|misses|tops|plunges|soars|jumps|slides|drops|gains|rises|appoints|acquires|expands|agrees|deal|partnership|subsidiary|chief|executive|quarterly|forecast|guidance|dividend|buyback|stake|new)' + WORD_R, 'iu');
const SPANISH_WORD_MARK = new RegExp(WORD_L + '(el|la|los|las|una?|de|del|que|en|para|por|con|sus|más|años?|empresa|acciones|según|tras|sobre|está|están|han|será|anuncia|sube|baja|informa)' + WORD_R + '|[¿¡]', 'iu');
// Tildes/ñ en palabra común (inicial minúscula, sin flag i): señal española siempre.
const ACCENTED_COMMON_WORD = new RegExp(WORD_L + '[a-záéíóúñü]*[áéíóúñ][a-záéíóúñü]*' + WORD_R, 'u');
// Tilde/ñ en cualquier palabra (incluidos nombres propios como Telefónica).
const ACCENTED_ANY_WORD = /[áéíóúñ]/;
const hasSpanishMarksIn = (text: string): boolean => {
    if (SPANISH_WORD_MARK.test(text) || ACCENTED_COMMON_WORD.test(text)) return true;
    // La tilde de un nombre propio solo cuenta como señal española si NO hay
    // marcas inglesas claras: una frase inequívocamente inglesa con
    // «Telefónica» dentro no es española ni gasta cuota (revisor, fixtures
    // 16-dic-2026); sin marcas inglesas se conserva el criterio histórico.
    ENGLISH_MARK.lastIndex = 0;
    return ACCENTED_ANY_WORD.test(text) && !ENGLISH_MARK.test(text.replace(NEW_PLACE, ' '));
};
const TITLE_CASE_WORD = new RegExp(WORD_L + '[A-ZÁÉÍÓÚÑ][a-záéíóúñü]{2,}' + WORD_R, 'gu');

const NEW_PLACE = /\bNew\s+(?:York|Jersey|Mexico|Hampshire|Orleans|Delhi|Zealand|England)\b/g;

export function isTranslatable(text: string): boolean {
    if (NON_LATIN.test(text)) return true;
    if (ENGLISH_MARK.test(text.replace(NEW_PLACE, ' '))) return true;
    if (hasSpanishMarksIn(text)) return false;
    TITLE_CASE_WORD.lastIndex = 0;
    return (text.match(TITLE_CASE_WORD) ?? []).length >= 3;
}

/**
 * Idioma detectable del titular, para etiquetarlo sin traducirlo:
 * 'en' cuando hay marcas inglesas claras y ninguna española.
 * Cualquier otro caso devuelve null: no se inventa un idioma (un titular en
 * Title Case o en escritura no latina no es necesariamente inglés).
 */
export function headlineLanguage(text: string): 'en' | null {
    if (hasSpanishMarksIn(text)) return null;
    return ENGLISH_MARK.test(text.replace(NEW_PLACE, ' ')) ? 'en' : null;
}

/**
 * Marcas inglesas claras en el texto, haya o no marcas españolas: una
 * «traducción» parcial («Apple sube after earnings») las conserva y no debe
 * pintarse como titular en español; se descarta y se muestra el original
 * etiquetado EN. Espejo de translation_still_english en el backend.
 */
export function hasEnglishMarks(text: string): boolean {
    // «New York» no es traducción parcial; «new» suelto sí marca
    // («presenta new AI model»). Espejo de translation_still_english.
    return ENGLISH_MARK.test(text.replace(NEW_PLACE, ' '));
}

/** Marcas españolas claras: espejo de translation_still_spanish del backend. */
export function hasSpanishMarks(text: string): boolean {
    return hasSpanishMarksIn(text);
}

/**
 * Regla por dirección, espejo de needs_translation_for del backend: con UI
 * en español se traduce lo no español (isTranslatable); con UI en inglés,
 * lo claramente español o no latino. El botón «Traducir» aparece exactamente
 * cuando el backend intentará traducir al idioma activo.
 */
export function isTranslatableFor(text: string, target: 'es' | 'en'): boolean {
    if (target === 'en') {
        if (NON_LATIN.test(text)) return true;
        if (hasSpanishMarksIn(text)) return true;
        if (ENGLISH_MARK.test(text.replace(NEW_PLACE, ' '))) return false;
        TITLE_CASE_WORD.lastIndex = 0;
        return (text.match(TITLE_CASE_WORD) ?? []).length >= 3;
    }
    return isTranslatable(text);
}

/** Puerta de salida por destino: una «traducción» que conserva marcas del
 * idioma origen no se pinta como texto en el idioma activo. */
export function hasWrongLanguageMarks(text: string, target: 'es' | 'en'): boolean {
    return target === 'en' ? hasSpanishMarks(text) : hasEnglishMarks(text);
}
