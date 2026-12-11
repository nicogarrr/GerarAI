/**
 * Causa legible del fallo de una generación de tesis a partir del
 * `error_class` que devuelve el backend (nombre de la excepción Python que
 * mató el job, p. ej. `InternalError`).
 *
 * El mensaje anterior pintaba la clase cruda — «La generación falló
 * (InternalError)» — sin explicar nada (auditoría 6, hallazgo 9; auditoría
 * 7, hallazgo 11). La clase sí distingue cuota, proveedor, timeout, cola y
 * error interno del servidor, así que se traduce a lenguaje claro; cuando
 * no se reconoce (o no hay clase), no se inventa la causa. NO se toca el motor: solo el mensaje.
 */

/** Clases de error del backend (data-engine/app/llm/*, thesis_job_service). */
const CAUSE_BY_ERROR_CLASS = {
  // Cuota / saldo del proveedor de IA agotados.
  ThesisInferenceQuotaError: 'research.thesisGenerate.failedCause.quota',
  JevCreditExhausted: 'research.thesisGenerate.failedCause.quota',
  provider_unavailable: 'research.thesisGenerate.failedCause.unavailable',
  FreeLLMUnavailable: 'research.thesisGenerate.failedCause.unavailable',
  // El proveedor respondió, pero con error (incluye sus 429/5xx).
  ProviderHTTPError: 'research.thesisGenerate.failedCause.provider',
  ProviderResponseError: 'research.thesisGenerate.failedCause.provider',
  ProviderEmptyResponseError: 'research.thesisGenerate.failedCause.provider',
  StructuredOutputError: 'research.thesisGenerate.failedCause.provider',
  // Error interno del servidor (p. ej. InternalError de SQLAlchemy:
  // transacción de base de datos abortada al guardar el trabajo).
  InternalError: 'research.thesisGenerate.failedCause.server',
  // El servicio de IA tardó demasiado o no se pudo contactar con él.
  ProviderTransportError: 'research.thesisGenerate.failedCause.timeout',
  ChatDeadlineExpired: 'research.thesisGenerate.failedCause.timeout',
  ConnectError: 'research.thesisGenerate.failedCause.timeout',
  ConnectTimeout: 'research.thesisGenerate.failedCause.timeout',
  ReadTimeout: 'research.thesisGenerate.failedCause.timeout',
  WriteTimeout: 'research.thesisGenerate.failedCause.timeout',
  PoolTimeout: 'research.thesisGenerate.failedCause.timeout',
  TimeoutError: 'research.thesisGenerate.failedCause.timeout',
  TimeoutException: 'research.thesisGenerate.failedCause.timeout',
  NetworkError: 'research.thesisGenerate.failedCause.timeout',
  RemoteProtocolError: 'research.thesisGenerate.failedCause.timeout',
  ReadError: 'research.thesisGenerate.failedCause.timeout',
  // Se alcanzó el límite de reenvíos, no necesariamente la capacidad de la cola.
  DispatchFailedCapReached: 'research.thesisGenerate.failedCause.queue',
  RedispatchCapReached: 'research.thesisGenerate.failedCause.queue',
  // El trabajo anterior quedó en un estado inconsistente.
  StaleRun: 'research.thesisGenerate.failedCause.stale',
  RecoverableRunningState: 'research.thesisGenerate.failedCause.stale',
  // Problema de acceso a la cuenta.
  TenantAccessError: 'research.thesisGenerate.failedCause.access',
} as const;

export function thesisFailureCauseKey(errorClass: string | null | undefined) {
  if (!errorClass || !Object.hasOwn(CAUSE_BY_ERROR_CLASS, errorClass)) return 'research.thesisGenerate.failedCause.unknown';
  return CAUSE_BY_ERROR_CLASS[errorClass as keyof typeof CAUSE_BY_ERROR_CLASS];
}
