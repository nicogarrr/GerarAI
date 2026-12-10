# Cripto: términos de las fuentes de datos de mercado

Lectura del 2026-12-10 (CET). Resumen: las cuatro fuentes limitan el uso al
propio o personal. Hoy `/cripto` mercado lo sirve solo al tenant personal de
Nico (`cripto_market_open_to_all = False`, por defecto cerrado). Abrirlo a otros
usuarios exige permiso escrito de cada fuente o cambiar a fuentes con licencia
de redistribución. Esa decisión es de Nico.

Cada cita es literal de la página indicada. Si una página no se pudo leer
completa, se dice.

## Coinbase (verificado)

Fuente: https://www.coinbase.com/legal/market_data, "Last updated: August 7,
2026". "Market Data" = "all data made available to you by Coinbase", lo que
incluye el endpoint público `GET /products/{id}/stats` que usa el conector.

- §2: "Your use of Market Data is exclusively for you or your entity's personal
  or research purposes and may not be used to build an application intended for
  use by end users other than for you or your officers/employees."
- §3: sin consentimiento escrito no puedes "Redistribute, display, or
  disseminate the Market Data—or any data, charts, analytics, research, or other
  works based on, referring to, or derived from the Market Data ... to any third
  party outside of your organization by electronic means or otherwise".
- §3 también prohíbe crear con el dato "generic or fair value prices" y
  valoraciones de activos cripto.

## Deribit (verificado)

Fuente: https://statics.deribit.com/files/TermsofServiceDeribit.pdf, art. 4.6:
"The use of Market Data and/or Derived Data is for personal use only. You are
not allowed to aggregate, resell, publish, forward or in any other way process
Market Data and/or Derived Data (except for personal use) without explicit
approval from us. In case you wish to make use of this Market Data and/or
Derived Data for any non-personal use, please contact info@deribit.com."

Su política de uso de la API (https://docs.deribit.com/articles/api-usage-policy)
solo regula tráfico: recomienda WebSocket en vez de sondeo y avisa de que los
errores repetidos o superar el rate limit pueden acabar en bloqueo de IP.
Deribit no está cableado todavía.

## Kraken (parcial, NO verificado del todo)

- https://www.kraken.com/legal/global-terms ("Last updated: December 2, 2026"):
  la lectura llegó TRUNCADA y sin la sección 16 (Propiedad Intelectual). No se
  cita nada de esa página como cláusula de uso de datos.
- https://www.kraken.com/legal/eea-terms (mismo "Last updated"), §11.1, leído
  solo por un extracto de búsqueda, no la página entera: "We or our licensors own
  ... all content, materials, software, and trademarks found on them (including,
  for example, our pricing data) ... we permit you to use our services, and Our
  Content made available to you as part of our services, but only for approved
  purposes as permitted by us and for your own benefit. ... If you wish to use
  Our Content for any other purpose you must seek prior permission".
- No se encontró cláusula propia de la API pública de mercado. Queda sin
  verificar si existe un texto más permisivo específico de la API.

## OKX (funding y OI): verificado

Fuente: https://www.okx.com/en-us/help/okx-api-agreement ("Published on Mar
26, 2026", "Last Updated: 28 July 2026"). Es el acuerdo de la API y manda
sobre los ToS generales en lo que toca a la API ("this Agreement controls
solely with respect to API Services"). "Market Data" (§1.8) incluye "funding
rate ... open interest, trading volume, or other market information ... made
available through the API Services or through OKX's publicly accessible
endpoints, whether accessed with or without authentication".

- §9.4: "You may access and use Market Data solely for your own personal,
  non-commercial trading and account management purposes."
- §9.4(a): sin consentimiento escrito no puedes "resell, redistribute,
  publish, display, or otherwise make Market Data available to any third
  party, whether for commercial gain or otherwise".
- §9.4 (Public Endpoint Data): "The restrictions in this Section 9.4 apply
  equally to Market Data accessed through public endpoints as to Market Data
  accessed through authenticated endpoints. The fact that Market Data is
  publicly accessible does not grant any right to redistribute, resell, or
  commercially exploit that data."
- §9.4(c): prohíbe usar Market Data para entrenar modelos de ML "intended to
  be commercialized or made available to third parties".
- El acceso automatizado no puede superar lo "reasonably necessary for your
  personal trading use" (encaja con el sondeo con backoff y caché).

Misma conclusión que Kraken y Coinbase: solo el tenant de Nico (decisión 1:
funding/OI permitido, nunca mostrado a otros). El candado de
`/cripto` mercado (PR 2) aplica; las señales con funding/OI heredan ese
candado.

## Límites de verificación

- Las sondas de los conectores se hicieron desde una IP que no es la VM de
  producción; el comportamiento desde la VM (egress distinto) se comprueba en
  staging o en el despliegue.
- Estos términos pueden cambiar; la fecha de lectura es la de arriba.
