# Calidad de investigación (Prioridad 1, frente B)

Qué añade y qué no promete:

- **Comparables automáticos**: cada benchmark lleva cuartiles/IQR,
  percentil del objetivo, dispersión y años de ejercicio mezclados, con
  aviso si el grupo mezcla periodos o dispersa demasiado. La selección
  ya no puntúa divisa/bolsa ni la etiqueta `adr` (describe la
  cotización, no el negocio), en línea con la regla de elegibilidad.
- **Expectativas implícitas**: la nota de crecimiento descontado clasifica
  el hueco frente al histórico (por debajo / en línea / por encima /
  muy por encima) y rechaza valores no finitos del solver. Es dato
  informativo; no cambia la señal ni es recomendación.
- **Seguimiento de directivos**: resumen de historial desde la evidencia
  persistida (dilución compuesta solo con años consecutivos, SBC/ingresos
  mediano, flujo insider 6/12 m) con completitud de evidencia. No es una
  nota de calidad directiva.
- **Cambios documentales**: nuevas secciones comparables (liquidez/deuda,
  políticas contables, procedimientos legales, controles internos, en
  inglés y español) y señales de triaje por cambio (cifras
  nuevas/retiradas, inversión de negación, vocabulario de atención).
  La prioridad ordena la lectura; nunca afirma materialidad financiera.
- **Cobertura internacional**: registro en
  `data-engine/app/services/international_coverage.py` con fuente oficial,
  tipo de acceso y estado real de integración por mercado (SEC, CNMV,
  ESEF parcial, FCA NSM/Companies House parcial, AMF cortos; SEDAR+,
  EDINET, HKEXnews, ASX, SIX, nórdicos y CVM declarados no integrados).
  Acceso público no equivale a licencia de redistribución: los términos
  se verifican antes de servir una fuente nueva, y sin licencia de bolsa
  ningún precio se presenta como tiempo real.

Límites: sin despliegue en esta PR; la UI aún no pinta los campos nuevos
de comparables (el tipo ya los declara) ni el registro de cobertura.
