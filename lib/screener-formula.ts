/**
 * Fórmula segura de columna calculada, espejo en cliente del
 * `SafeFormula` del backend (data-engine/app/services/screener_service.py).
 *
 * Hasta ahora la fórmula se escribía a ciegas en un input de texto y el
 * primer aviso llegaba tras enviar el formulario, con el error genérico
 * del servidor. Este módulo valida la misma gramática al teclear:
 * números, claves de métrica, + - * / % **, paréntesis, signo unario y
 * min/max/abs con su aridad. Nada de eval ni Function: un parser
 * descendente propio, sin ejecutar código del usuario.
 *
 * Las reglas que se replican del backend, para que «válida aquí» sea
 * «válida allí»:
 * - máximo 1000 caracteres;
 * - clave de métrica `[a-z][a-z0-9_]{1,159}` (mínimo 2 caracteres);
 * - números que float no representa (1e999, 1e-400) se rechazan;
 * - abs lleva 1 argumento; min/max, al menos 2;
 * - el exponente de ** no supera 10 en valor absoluto al evaluar.
 */

export type FormulaErrorCode =
    | 'empty'
    | 'tooLong'
    | 'syntax'
    | 'badName'
    | 'badFunction'
    | 'arity'
    | 'outOfRange'
    | 'tooNested';

export type FormulaCheck =
    | { ok: true; names: string[] }
    | { ok: false; code: FormulaErrorCode; detail?: string };

export const FORMULA_MAX_LENGTH = 1000;
const MAX_DEPTH = 64;
const NAME_RE = /^[a-z][a-z0-9_]{1,159}$/;
const FUNCTIONS = new Set(['min', 'max', 'abs']);

type Token =
    | { kind: 'number'; value: number; raw: string }
    | { kind: 'name'; value: string }
    | { kind: 'op'; value: string }
    | { kind: 'open' }
    | { kind: 'close' }
    | { kind: 'comma' };

class FormulaError extends Error {
    readonly code: FormulaErrorCode;
    readonly detail?: string;
    constructor(code: FormulaErrorCode, detail?: string) {
        super(code);
        this.code = code;
        this.detail = detail;
    }
}

function tokenize(expression: string): Token[] {
    const tokens: Token[] = [];
    let i = 0;
    while (i < expression.length) {
        const ch = expression[i];
        if (ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r') { i += 1; continue; }
        if (ch === '(') { tokens.push({ kind: 'open' }); i += 1; continue; }
        if (ch === ')') { tokens.push({ kind: 'close' }); i += 1; continue; }
        if (ch === ',') { tokens.push({ kind: 'comma' }); i += 1; continue; }
        if (ch === '*' && expression[i + 1] === '*') { tokens.push({ kind: 'op', value: '**' }); i += 2; continue; }
        if ('+-*/%'.includes(ch)) { tokens.push({ kind: 'op', value: ch }); i += 1; continue; }
        if (/[0-9]/.test(ch) || (ch === '.' && /[0-9]/.test(expression[i + 1] ?? ''))) {
            const match = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/.exec(expression.slice(i));
            if (!match) throw new FormulaError('syntax');
            const raw = match[0];
            const value = Number(raw);
            // 1e999 es Infinity y 1e-400 es 0: el backend los rechaza al
            // guardar porque compararían contra un número que nadie escribió.
            if (!Number.isFinite(value) || (value === 0 && /[1-9]/.test(raw.replace(/[eE].*$/, '')))) {
                throw new FormulaError('outOfRange', raw);
            }
            tokens.push({ kind: 'number', value, raw });
            i += raw.length;
            continue;
        }
        if (/[A-Za-z_]/.test(ch)) {
            const match = /^[A-Za-z_][A-Za-z0-9_]*/.exec(expression.slice(i));
            const word = match![0];
            tokens.push({ kind: 'name', value: word });
            i += word.length;
            continue;
        }
        throw new FormulaError('syntax', ch);
    }
    return tokens;
}

type Node =
    | { kind: 'number'; value: number }
    | { kind: 'name'; value: string }
    | { kind: 'unary'; op: '+' | '-'; operand: Node }
    | { kind: 'binary'; op: string; left: Node; right: Node }
    | { kind: 'call'; fn: string; args: Node[] };

class Parser {
    private pos = 0;
    readonly names = new Set<string>();

    private readonly tokens: Token[];
    constructor(tokens: Token[]) {
        this.tokens = tokens;
    }

    parse(): Node {
        const node = this.parseSum(0);
        if (this.pos !== this.tokens.length) throw new FormulaError('syntax');
        return node;
    }

    private peek(): Token | undefined {
        return this.tokens[this.pos];
    }

    private parseSum(depth: number): Node {
        let left = this.parseProduct(depth);
        for (;;) {
            const token = this.peek();
            if (token?.kind !== 'op' || (token.value !== '+' && token.value !== '-')) return left;
            this.pos += 1;
            left = { kind: 'binary', op: token.value, left, right: this.parseProduct(depth) };
        }
    }

    private parseProduct(depth: number): Node {
        let left = this.parseUnary(depth);
        for (;;) {
            const token = this.peek();
            if (token?.kind !== 'op' || !['*', '/', '%'].includes(token.value)) return left;
            this.pos += 1;
            left = { kind: 'binary', op: token.value, left, right: this.parseUnary(depth) };
        }
    }

    private parsePower(depth: number): Node {
        // Como en Python, ** liga más que el signo: -2**2 es -(2**2).
        const base = this.parseAtom(depth);
        const token = this.peek();
        if (token?.kind === 'op' && token.value === '**') {
            this.pos += 1;
            // Asociativo a la derecha, como en Python: 2**3**2 = 2**(3**2).
            return { kind: 'binary', op: '**', left: base, right: this.parseUnary(depth) };
        }
        return base;
    }

    private parseUnary(depth: number): Node {
        const token = this.peek();
        if (token?.kind === 'op' && (token.value === '+' || token.value === '-')) {
            if (depth >= MAX_DEPTH) throw new FormulaError('tooNested');
            this.pos += 1;
            return { kind: 'unary', op: token.value, operand: this.parseUnary(depth + 1) };
        }
        return this.parsePower(depth);
    }

    private parseAtom(depth: number): Node {
        const token = this.peek();
        if (!token) throw new FormulaError('syntax');
        if (token.kind === 'number') {
            this.pos += 1;
            return { kind: 'number', value: token.value };
        }
        if (token.kind === 'open') {
            if (depth >= MAX_DEPTH) throw new FormulaError('tooNested');
            this.pos += 1;
            const node = this.parseSum(depth + 1);
            if (this.peek()?.kind !== 'close') throw new FormulaError('syntax');
            this.pos += 1;
            return node;
        }
        if (token.kind === 'name') {
            this.pos += 1;
            if (this.peek()?.kind === 'open') {
                if (!FUNCTIONS.has(token.value)) throw new FormulaError('badFunction', token.value);
                if (depth >= MAX_DEPTH) throw new FormulaError('tooNested');
                this.pos += 1;
                const args: Node[] = [];
                if (this.peek()?.kind !== 'close') {
                    args.push(this.parseSum(depth + 1));
                    while (this.peek()?.kind === 'comma') {
                        this.pos += 1;
                        args.push(this.parseSum(depth + 1));
                    }
                }
                if (this.peek()?.kind !== 'close') throw new FormulaError('syntax');
                this.pos += 1;
                if (token.value === 'abs' && args.length !== 1) throw new FormulaError('arity', 'abs');
                if (token.value !== 'abs' && args.length < 2) throw new FormulaError('arity', token.value);
                return { kind: 'call', fn: token.value, args };
            }
            if (!NAME_RE.test(token.value)) throw new FormulaError('badName', token.value);
            this.names.add(token.value);
            return { kind: 'name', value: token.value };
        }
        throw new FormulaError('syntax');
    }
}

function parseFormula(expression: string): { node: Node; names: string[] } {
    const trimmed = expression.trim();
    if (!trimmed) throw new FormulaError('empty');
    if (expression.length > FORMULA_MAX_LENGTH) throw new FormulaError('tooLong');
    const parser = new Parser(tokenize(trimmed));
    const node = parser.parse();
    return { node, names: [...parser.names].sort() };
}

/** ¿La fórmula pasaría la validación del backend? Con las métricas que usa. */
export function checkFormula(expression: string): FormulaCheck {
    try {
        const { names } = parseFormula(expression);
        return { ok: true, names };
    } catch (error) {
        if (error instanceof FormulaError) return { ok: false, code: error.code, detail: error.detail };
        return { ok: false, code: 'syntax' };
    }
}

/**
 * Evalúa con valores dados (vista previa). Null si la fórmula no es
 * válida, falta alguna métrica o el resultado no es finito: nunca un
 * número inventado.
 */
export function evaluateFormula(
    expression: string,
    values: Readonly<Record<string, number>>,
): number | null {
    let node: Node;
    try {
        node = parseFormula(expression).node;
    } catch {
        return null;
    }
    const evaluate = (current: Node): number | null => {
        switch (current.kind) {
            case 'number':
                return current.value;
            case 'name': {
                const value = values[current.value];
                return typeof value === 'number' && Number.isFinite(value) ? value : null;
            }
            case 'unary': {
                const operand = evaluate(current.operand);
                return operand === null ? null : current.op === '-' ? -operand : operand;
            }
            case 'binary': {
                const left = evaluate(current.left);
                const right = evaluate(current.right);
                if (left === null || right === null) return null;
                if (current.op === '**' && Math.abs(right) > 10) return null;
                const result = current.op === '+' ? left + right
                    : current.op === '-' ? left - right
                    : current.op === '*' ? left * right
                    : current.op === '/' ? left / right
                    : current.op === '%' ? left % right
                    : left ** right;
                return Number.isFinite(result) ? result : null;
            }
            case 'call': {
                const args = current.args.map(evaluate);
                if (args.some((arg) => arg === null)) return null;
                const numbers = args as number[];
                return current.fn === 'abs' ? Math.abs(numbers[0])
                    : current.fn === 'min' ? Math.min(...numbers)
                    : Math.max(...numbers);
            }
        }
    };
    return evaluate(node);
}

/**
 * Inserta una clave de métrica al final de la fórmula, con el operador
 * que falte: tras un valor pone « - » listo para cambiar, tras un
 * operador o paréntesis abierto solo la clave. Así construir la columna
 * no exige teclear claves de memoria ni dejar la fórmula a medias.
 */
export function appendMetricToFormula(expression: string, metricKey: string): string {
    const trimmed = expression.trimEnd();
    if (!trimmed) return metricKey;
    const last = trimmed[trimmed.length - 1];
    if ('+-*/%('.includes(last) || trimmed.endsWith('**')) return `${trimmed} ${metricKey}`;
    if (last === ',') return `${trimmed} ${metricKey}`;
    return `${trimmed} - ${metricKey}`;
}

/**
 * Plantillas de columna calculada con métricas del catálogo: punto de
 * partida editable, no fórmulas cerradas. Las claves existen en
 * lib/screener-metrics (grupos Rentabilidad/Márgenes/Flujo/Balance).
 */
export const FORMULA_TEMPLATES = [
    { id: 'excessReturn', formula: 'roic - wacc' },
    { id: 'qualitySpread', formula: 'max(roic, roe) - wacc' },
    { id: 'cashMargin', formula: 'free_cash_flow / revenue' },
    { id: 'debtBurden', formula: 'abs(net_debt) / ebitda' },
] as const;
export type FormulaTemplateId = (typeof FORMULA_TEMPLATES)[number]['id'];
