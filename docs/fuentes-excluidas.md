# Fuentes excluidas

Auditoría de fuentes de datos de GerarAI, 2026-12-08.

Etiquetas: **[medido]** = llamada real ejecutada ese día con respuesta medida. **[leído]** = documentación o términos oficiales leídos ese día, con cita. **[sin verificar]** = no se pudo medir o leer, con la razón.

Criterio del proyecto: 0 EUR, datos verificables, nada inventado, fuente y periodo visibles en la UI en español. Si la licencia no queda clara leyendo la fuente oficial, la fuente no entra.

## Excluidas por licencia

### BIS statistics (#54)

- **Motivo:** los términos solo permiten uso no comercial y exigen cita. No podemos garantizar que GerarAI siga siendo gratis, así que queda fuera. Condición si algún día entra: debe salir en el momento en que GerarAI cobre.
- **Cita** [leído 2026-12-08, https://www.bis.org/terms_conditions.htm, sección "Copyright and permissions", cláusulas 2.a y 2.b]:
  > "Users may download, display, print out, photocopy or redistribute any BIS Material for non-commercial purposes."
  > "Users may reproduce a limited extract of BIS Material [...] free of charge, provided the BIS is cited as the source."

### SimFin (#34)

- **Motivo:** el Open Dataset (bulk CSV gratuito) se publica bajo CC BY-NC 4.0, que prohíbe el uso comercial. El uso comercial exige plan de pago. Además la Web API v3 exige plan de pago [medido 2026-12-08 al crear la cuenta gratuita]; el bulk gratuito solo cubre 5 años de historia con 12 meses de retraso y sigue siendo NC.
- **Cita:** licencia CC BY-NC 4.0 en sus condiciones de datos [leído 2026-12-08]. Nota: al re-verificarlo el mismo día, la web actual de simfin.com (rediseñada) ya no muestra el texto de licencia al crawler, así que el enlace exacto de la cita queda **[sin verificar]**; la lectura de la mañana sí lo mostraba.
- **Resto:** la cuenta gratuita creada con el Gmail de Nico queda sin uso (clave en el vault).

### Coinbase Exchange (mercado cripto)

- **Motivo:** sus Market Data Terms prohíben mostrar o redistribuir los datos a usuarios finales.
- **Cita** [leído 2026-12-08, https://www.coinbase.com/legal/market_data, términos actualizados 2026-08-07, cláusulas 2 y 3]:
  > Cláusula 3: prohibido "Redistribute, display, or disseminate the Market Data [...] to any third party outside of your organization" sin consentimiento escrito.
  > Cláusula 2: el uso se limita a fines personales o de investigación y prohíbe "build an application intended for use by end users".

### Kraken (mercado cripto)

- **Motivo:** sus términos EEA no contienen permiso explícito de redistribución o muestra del market data de la API a usuarios finales. Regla del proyecto: si no está claro, no se muestra.
- **Cita** [leído 2026-12-08, https://www.kraken.com/legal/eea-terms, términos actualizados 2026-12-02]: ninguna cláusula concede ese permiso.

### Deribit (mercado cripto)

- **Motivo:** sus términos limitan el market data a uso personal.
- **Cita** [leído 2026-12-08, https://statics.deribit.com/files/TermsofServiceDeribit.pdf, art. 4.6]:
  > "The use of Market Data and/or Derived Data is for personal use only. You are not allowed to aggregate, resell, publish, forward or in any other way process Market Data and/or Derived Data (except for personal use) without explicit approval from us."

## Excluidas por licencia no verificable

### IMF Data / DataMapper (#56)

- **Motivo:** su página de copyright devuelve 403 a bots, así que la licencia queda **[sin verificar]**. La API responde [medido 2026-12-08: 200, 121 KB], pero sin licencia clara no entra.
- **Reactivable** cuando se confirme la licencia.

### Economic Policy Uncertainty (#60)

- **Motivo:** su página de términos devuelve 404, licencia **[sin verificar]** (se espera cita académica). No evaluada a fondo por estar fuera de la cola de trabajo.

### Cboe VIX history (#5)

- **Motivo:** términos **[sin verificar]** (404 en su página de términos). No evaluada a fondo por estar fuera de la cola. El VIX sigue entrando vía Yahoo/FRED.

## Excluidas por decisión (no por licencia)

### Ken French data library (#62) y AQR

- **Motivo:** decisión de Nico. Bloqueadas por falta de permiso de uso público explícito.

### CoinGecko, DefiLlama y Binance

- **Motivo:** excluidas por diseño, no por licencia: no hay lane de mercado cripto en el producto (la revisión de las 69 fuentes las marca "fuera de alcance actual"). Reactivables si algún día existe ese lane.

### FRED como vía para SOFR

- **Motivo:** decisión de Nico: esa zona pertenece a su auto-WACC (solo hay diseño en el cuerpo del PR #7226). SOFR entró por NY Fed directo (#7236). FRED como fuente ya integrada no se toca.

## A revisar (ya integradas)

Estas dos fuentes ya están integradas y sus términos actuales limitan el uso a personal y prohíben redistribución. Con GerarAI abierto a más usuarios conviene revisar el plan contratado o pedir aprobación escrita.

### Finnhub (#36)

- **Cita** [leído 2026-12-08, https://finnhub.io/terms-of-service, sección "Redistribution Rights and Personal Use"]:
  > "You hereby agree to not redistribute or share access to data or derived results from the data obtained from Finnhub with anyone or any 3rd party without written approval from Finnhub. All plan listed on Finnhub website is strictly for personal use unless explicitly stated otherwise. Personal plan can't be used by any business even internally without a written approval."

### FMP (#35)

- **Cita** [leído 2026-12-08, https://site.financialmodelingprep.com/terms-of-service (Effective Date: November 17, 2026), §2.2 y §2.3.1]:
  > §2.2: "FMP grants you a limited, revocable, non-exclusive, non-transferable and non-sublicensable right to access and use the Services and FMP Data during the Subscription Term solely for your own personal, non-business and non-commercial purposes. [...] If you wish to use the Services or FMP Data for any business, commercial, professional, institutional or organizational purpose [...] you must enter into a separate commercial or enterprise agreement with FMP."
  > §2.3.1: prohibido "sell, resell, license, sublicense, rent, lease, distribute, transfer, publish, display or otherwise make available the Services, FMP Data or access to the Services or FMP Data to any other person or entity".
