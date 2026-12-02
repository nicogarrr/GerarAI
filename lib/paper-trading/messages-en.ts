/**
 * Mensajes de la cuenta demo (validación de opciones, server actions de
 * órdenes y conversiones) en inglés para Ajustes → Idioma = English.
 * Las reglas y sus textos en español viven donde se validan; aquí solo se
 * traduce el texto ya decidido. Lo que no se reconoce pasa tal cual.
 */

const EXACT_EN: Record<string, string> = {
  // lib/paper-trading/options.ts
  'Contrato de opción ausente.': 'The option contract is missing.',
  'Subyacente inválido.': 'Invalid underlying.',
  'Tipo debe ser call o put.': 'Type must be call or put.',
  'Strike debe ser un número mayor que 0.': 'Strike must be a number greater than 0.',
  'Vencimiento inválido (se espera yyyy-mm-dd real).': 'Invalid expiry (a real yyyy-mm-dd date is expected).',
  'Solo se admite entrega de acciones en fase 1.': 'Only share delivery is supported in phase 1.',
  'Contrato ajustado por una operacion corporativa: no soportado en fase 1 (el deliverable y el multiplicador cambian y no se modelan).':
    'Contract adjusted for a corporate action: not supported in phase 1 (the deliverable and multiplier change and are not modelled).',
  'Solo se admiten contratos estándar con multiplicador 100.': 'Only standard contracts with a 100 multiplier are supported.',
  'Fase 1 solo admite comprar para abrir y vender para cerrar (sin vender para abrir ni cortos).':
    'Phase 1 only supports buy to open and sell to close (no sell to open or short positions).',
  'Los contratos deben ser un entero mayor que 0.': 'Contracts must be a whole number greater than 0.',
  'La prima debe ser mayor que 0.': 'The premium must be greater than 0.',
  'Divisa no soportada.': 'Unsupported currency.',
  'La comisión no puede ser negativa.': 'The fee cannot be negative.',
  'Fecha de ejecución inválida.': 'Invalid execution date.',
  'Falta clientOrderId.': 'clientOrderId is missing.',
  'El contrato ya venció en la fecha de ejecución indicada.': 'The contract had already expired on the execution date given.',
  'Sin cierre fechado del subyacente: no se asume si venció dentro o fuera del dinero.':
    'No dated close for the underlying: in or out of the money at expiry is not assumed.',
  'Dentro del dinero al vencer: ejercicio/asignación no modelados en fase 1; registra el cierre manualmente.':
    'In the money at expiry: exercise/assignment is not modelled in phase 1; record the close manually.',
  // lib/actions/manual-demo.actions.ts
  'Inicia sesión para usar la cuenta demo.': 'Sign in to use the demo account.',
  'clientOrderId debe ser una cadena de 8 a 80 caracteres (letras, dígitos, - y _).':
    'clientOrderId must be a string of 8 to 80 characters (letters, digits, - and _).',
  'El precio debe ser mayor que 0, con 4 decimales como máximo.': 'The price must be greater than 0, with at most 4 decimals.',
  'La comisión no puede ser negativa y admite 2 decimales como máximo.': 'The fee cannot be negative and allows at most 2 decimals.',
  'executedAt debe ser la fecha de ejecución en milisegundos epoch UTC, no futura.':
    'executedAt must be the execution date in UTC epoch milliseconds, not in the future.',
  'Símbolo de acción inválido (letras, dígitos, punto y guion; máx. 20).': 'Invalid stock symbol (letters, digits, dot and hyphen; max. 20).',
  'La opción necesita su contrato completo.': 'The option needs its full contract.',
  'La conversión debe ser un objeto.': 'The conversion must be an object.',
  'Origen y destino no pueden ser la misma divisa: convertir EUR en EUR crearía dinero ficticio.':
    'Source and target cannot be the same currency: converting EUR into EUR would create fictitious money.',
  'El importe debe ser mayor que 0, con 2 decimales como máximo.': 'The amount must be greater than 0, with at most 2 decimals.',
  'El tipo de cambio debe ser mayor que 0, con 6 decimales como máximo.': 'The exchange rate must be greater than 0, with at most 6 decimals.',
  'Ese identificador de orden ya se usó con una operación distinta. Recarga la página para generar uno nuevo.':
    'That order ID was already used for a different operation. Reload the page to generate a new one.',
  'No se pudo completar la operación. Inténtalo de nuevo en unos minutos.': 'The operation could not be completed. Please retry in a few minutes.',
  'La orden debe ser un objeto.': 'The order must be an object.',
  'La cantidad debe ser un entero entre 1 y 1.000.000 (sin fracciones en fase 1).': 'The quantity must be a whole number between 1 and 1,000,000 (no fractions in phase 1).',
  'Falta el instrumento.': 'The instrument is missing.',
  'executedAt debe ser la fecha en milisegundos epoch UTC, no futura.': 'executedAt must be the date in UTC epoch milliseconds, not in the future.',
  'La cuenta demo no puede operar con seguridad en este despliegue (sin transacciones). Aviso registrado.':
    'The demo account cannot trade safely on this deployment (no transactions). Warning logged.',
  'Los datos de la orden no forman un fill válido.': 'The order data do not make a valid fill.',
  'La cuenta estaba procesando otra orden a la vez. Inténtalo de nuevo.': 'The account was processing another order at the same time. Please retry.',
  'La cuenta estaba procesando otra operación a la vez. Inténtalo de nuevo.': 'The account was processing another operation at the same time. Please retry.',
  "side debe ser 'buy' o 'sell'.": "side must be 'buy' or 'sell'.",
  "La divisa debe ser 'EUR' o 'USD'.": "The currency must be 'EUR' or 'USD'.",
  "En opciones, openClose debe ser 'open' o 'close'.": "For options, openClose must be 'open' or 'close'.",
  "instrument.kind debe ser 'accion' u 'opcion'.": "instrument.kind must be 'accion' or 'opcion'.",
  "La divisa origen debe ser 'EUR' o 'USD'.": "The source currency must be 'EUR' or 'USD'.",
  "La divisa destino debe ser 'EUR' o 'USD'.": "The target currency must be 'EUR' or 'USD'.",
  'Cursor de historial inválido.': 'Invalid history cursor.',
  // Avisos fijos que acompañan a toda respuesta de la cuenta demo (DEMO_NOTICES)
  'Cuenta demo manual: el dinero es ficticio y no toca tu broker real.':
    'Manual demo account: the money is fictitious and does not touch your real broker.',
  'Cada ejecución es un fill manual simulado: introduces tú el precio; no se comprueba contra ninguna cotización en vivo y no equivale a una ejecución real.':
    'Each execution is a simulated manual fill: you enter the price; it is not checked against any live quote and is not a real execution.',
  'Comisiones: las órdenes registradas desde este formulario se anotan con comisión 0 simulada (simplificación de la demo, no la tarifa de ningún bróker); las comisiones históricas registradas se conservan tal cual y solo mueven el efectivo.':
    'Fees: orders recorded from this form are booked with a simulated fee of 0 (a demo simplification, not any broker’s rate); recorded historical fees are kept as they are and only move cash.',
  'El libro solo aplica los splits de acciones que registres tú; dividendos y otras acciones corporativas no se aplican y una posición mantenida a través de ellas queda descuadrada.':
    'The ledger only applies stock splits you record yourself; dividends and other corporate actions are not applied and a position held through them is left out of balance.',
};

/** Textos con cifras: el patrón español y su versión inglesa. */
const PATTERNS_EN: Array<[RegExp, (m: RegExpMatchArray) => string]> = [
  [/^El split debe ser un objeto\.$/, () => 'The split must be an object.'],
  [/^Un split 1:1 no cambia nada\.$/, () => 'A 1:1 split changes nothing.'],
  [/^La razón del split debe ser dos enteros entre 1 y 1000\.$/, () => 'The split ratio must be two whole numbers between 1 and 1000.'],
  [/^split (\S+) \((.+?)\): no hay posición abierta en esa fecha; no aplicado$/, (m) => `split ${m[1]} (${m[2]}): position not open on that date; not applied`],
  [/^No hay posición abierta en (.+?): no hay nada que ajustar por el split\.$/, (m) => `Nothing to adjust for the split: ${m[1]} is not held.`],
  [/^split (\S+) \((.+?)\): razón inválida (\S+); no aplicado$/, (m) => `split ${m[1]} (${m[2]}): invalid ratio ${m[3]}; not applied`],
  [/^split (\S+) \((.+?)\): (\S+) dejaría acciones fraccionarias; no aplicado$/, (m) => `split ${m[1]} (${m[2]}): ${m[3]} would leave fractional shares; not applied`],
  [/^split (\S+) \((.+?)\): hay opciones abiertas sobre .+?; la demo no ajusta contratos$/, (m) => `split ${m[1]} (${m[2]}): there are open options on ${m[2]}; the demo does not adjust contracts`],
  [/^doc (.+?): split sin executedAt válido; no entra en el libro$/, (m) => `doc ${m[1]}: split without a valid executedAt; not entered in the ledger`],
  [/^doc (.+?): split con datos de precio, comisión, fx o contrato, o cantidad incoherente \(corrupción\); no entra en el libro$/, (m) => `doc ${m[1]}: split with price, fee, fx or contract data, or an inconsistent quantity (corruption); not entered in the ledger`],
  [/^doc (.+?): split inválido \(símbolo o razón\); no entra en el libro$/, (m) => `doc ${m[1]}: invalid split (symbol or ratio); not entered in the ledger`],
  [
    /^Saldo (\w+) insuficiente: la compra cuesta (.+?) y hay (.+?)\. Si es en USD, convierte EUR antes \(conversión manual simulada\)\.$/,
    (m) => `Insufficient ${m[1]} balance: the purchase costs ${m[2]} and there is ${m[3]}. If it is in USD, convert EUR first (simulated manual conversion).`,
  ],
  [
    // Singular y plural: el historial guarda el motivo ya grabado y puede
    // llevar la forma antigua («1 acciones»); ambas se traducen.
    /^No puedes vender (.+?) (?:acción|acciones) de (.+?): la posición en (\w+) es (.+?)\.$/,
    (m) => `You cannot sell ${m[1]} ${m[1] === '1' ? 'share' : 'shares'} of ${m[2]}: the ${m[3]} position is ${m[4]}.`,
  ],
  [
    /^Saldo (\w+) insuficiente: la compra cuesta (.+?) y hay (.+?)\.$/,
    (m) => `Insufficient ${m[1]} balance: the purchase costs ${m[2]} and there is ${m[3]}.`,
  ],
  [
    /^Saldo (\w+) insuficiente para convertir (.+?): hay (.+?)\.$/,
    (m) => `Insufficient ${m[1]} balance to convert ${m[2]}: there is ${m[3]}.`,
  ],
  [
    /^La comisión \((.+?)\) supera el efectivo disponible tras la venta \((.+?)\): la demo no admite sobregiro\.$/,
    (m) => `The fee (${m[1]}) exceeds the cash available after the sale (${m[2]}): the demo does not allow overdrafts.`,
  ],
  [
    /^La comisión \((.+?)\) supera el efectivo disponible tras el cierre \((.+?)\): la demo no admite sobregiro\.$/,
    (m) => `The fee (${m[1]}) exceeds the cash available after the close (${m[2]}): the demo does not allow overdrafts.`,
  ],
  [/^La prima admite como máximo (\d+) decimales\.$/, (m) => `The premium allows at most ${m[1]} decimals.`],
  [
    /^No se pueden cerrar (.+?) (?:contrato|contratos): solo hay (.+?) (?:abierto|abiertos)\.$/,
    (m) => `You cannot close ${m[1]} ${m[1] === '1' ? 'contract' : 'contracts'}: only ${m[2]} ${m[2] === '1' ? 'is' : 'are'} open.`,
  ],
  [
    /^La operación no cuadra en su fecha de ejecución \(el libro se recalcula por fecha, no por orden de alta\): ([\s\S]+)$/,
    (m) => `The operation does not balance on its execution date (the ledger is recalculated by date, not by entry order): ${paperTradingMessage(m[1], 'en')}`,
  ],
  // Violaciones del recálculo del libro (lib/paper-trading/accounting.ts), visibles en el resumen de la cuenta.
  [
    /^compra (\S+) \((.+?)\): saldo (\w+) insuficiente \((.+?)\)$/,
    (m) => `buy ${m[1]} (${m[2]}): insufficient ${m[3]} balance (${m[4]})`,
  ],
  [
    /^venta (\S+) \((.+?)\): pedida x(.+?), posición x(.+?); orden rechazada entera, sin movimiento$/,
    (m) => `sell ${m[1]} (${m[2]}): requested x${m[3]}, position x${m[4]}; whole order rejected, nothing moved`,
  ],
  [
    /^venta (\S+) \((.+?)\): comisión (.+?) supera el efectivo disponible tras la venta \((.+?)\); orden rechazada entera, sin movimiento$/,
    (m) => `sell ${m[1]} (${m[2]}): fee ${m[3]} exceeds the cash available after the sale (${m[4]}); whole order rejected, nothing moved`,
  ],
  [/^fx (\S+): saldo (\w+) insuficiente \((.+?)\)$/, (m) => `fx ${m[1]}: insufficient ${m[2]} balance (${m[3]})`],
  [/^fx (\S+): divisa origen y destino iguales \((.+?)\); rechazada$/, (m) => `fx ${m[1]}: same source and target currency (${m[2]}); rejected`],
  [/^fx (\S+): importe o tipo inválido$/, (m) => `fx ${m[1]}: invalid amount or rate`],
  [
    /^Caché de saldos descuadrada \(cuenta (.+?) frente a libro (.+?)\); reparada desde el libro\.$/,
    (m) => `Balance cache out of sync (account ${m[1]} versus ledger ${m[2]}); repaired from the ledger.`,
  ],
];

export function paperTradingMessage(text: string, locale: 'es' | 'en' = 'es'): string {
  if (locale !== 'en' || !text) return text;
  const exact = EXACT_EN[text];
  if (exact) return exact;
  for (const [pattern, render] of PATTERNS_EN) {
    const match = text.match(pattern);
    if (match) return render(match);
  }
  return text;
}

/**
 * Motivo listo para una plantilla i18n que ya añade el punto final
 * («Orden rechazada: {reason}.»): el motivo del servidor también acaba en
 * punto y sin este recorte salía duplicado («…es 0..»). El historial sigue
 * mostrando el motivo íntegro con su punto.
 */
export function paperTradingReason(text: string, locale: 'es' | 'en' = 'es'): string {
  return paperTradingMessage(text, locale).replace(/\.$/, '');
}
