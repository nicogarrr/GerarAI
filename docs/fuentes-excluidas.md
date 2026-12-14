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

### Coinbase Exchange (mercado cripto)

- **Motivo:** sus Market Data Terms limitan la licencia al uso personal o de investigación dentro de la propia organización y prohíben mostrar o redistribuir los datos a terceros.
- **Cita** [leído 2026-12-08, https://www.coinbase.com/legal/market_data, términos actualizados 2026-08-07, cláusulas numeradas 2 y 3, visibles en el texto extraído]:
  > Cláusula 2 ("Permission to Use Market Data"): "Your use of Market Data is exclusively for you or your entity's personal or research purposes and may not be used to build an application intended for use by end users other than for you or your officers/employees."
  > Cláusula 3 ("Restrictions and Responsibilities"): "Absent prior express written consent from Coinbase, you may not: [...] Redistribute, display, or disseminate the Market Data—or any data, charts, analytics, research, or other works based on, referring to, or derived from the Market Data ('Derived Works')— to any third party outside of your organization by electronic means or otherwise".

### Kraken (mercado cripto)

- **Motivo:** ausencia de permiso, no una prohibición explícita. En sus términos EEA [leído 2026-12-08, https://www.kraken.com/legal/eea-terms, actualizados 2026-12-02] no hay ninguna cláusula que permita redistribuir o mostrar el market data de la API a usuarios finales: la búsqueda de "market data" y "redistribut" en el texto devuelve 0 resultados. Regla del proyecto: si no está claro, no se muestra.

### Deribit (mercado cripto)

- **Motivo:** sus términos limitan el market data a uso personal.
- **Cita** [leído 2026-12-08, https://statics.deribit.com/files/TermsofServiceDeribit.pdf, art. 4.6]:
  > "The use of Market Data and/or Derived Data is for personal use only. You are not allowed to aggregate, resell, publish, forward or in any other way process Market Data and/or Derived Data (except for personal use) without explicit approval from us."

## Excluidas por licencia no verificable

### IMF Data / DataMapper (#56)

- **Motivo:** licencia **[sin verificar]**. Su página de copyright no es legible por bots (https://www.imf.org/en/Copyright-and-Usage: 403 a bots; reintento el 2026-12-08 agotado por timeout). Una medición propia de la API DataMapper devolvió 200 (121 KB), pero una comprobación posterior obtuvo 403, así que también la API queda **[sin verificar]**.
- **Reactivable** cuando se confirme la licencia.

### Economic Policy Uncertainty (#60)

- **Motivo:** no hay licencia de reutilización, solo una petición de cita. "Una cita no es un permiso" (decisión de main, 2026-12-08).
- **Cita** [leído 2026-12-08, https://www.policyuncertainty.com/all_country_data.html]: "If you use the EPU indices in this data file, please cite the appropriate sources" (Baker, Bloom and Davis 2016). Ni esa página ni https://www.policyuncertainty.com/us_monthly.html hablan de uso comercial ni de redistribución. La ficha de FRED (https://fred.stlouisfed.org/series/USEPUINDXM) solo trae una cita sugerida, sin aviso de copyright. (https://www.policyuncertainty.com/terms.html devuelve 404.)
- **Reactivable** si Nico decide que la cita basta, o si los autores conceden un permiso por escrito.

### Cboe VIX history (#5)

- **Motivo:** términos **[sin verificar]**. URL probada el 2026-12-08: https://www.cboe.com/terms-of-use, devuelve 404. No evaluada a fondo por estar fuera de la cola. El VIX sigue entrando vía Yahoo/FRED.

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

### Holdings de emisores ETF (iShares, Vanguard, SPDR, Amundi, Xtrackers) — P11, 2026-12-14

- **Motivo:** los ficheros de holdings son públicos para el inversor, pero los términos del emisor limitan el uso a personal/interno y no conceden redistribución en una app (iShares UK: uso personal e interno, no comercial; Vanguard: licencia personal, informativa y no comercial; SSGA: sin uso público/comercial sin permiso escrito). Amundi/Xtrackers: términos de reuso **[sin verificar]** en fuente primaria. Fichas no mostrables en el catálogo keyless (`etf_*`, `visible_en_app=False`) y sin ingesta nueva.
- **Vía oficial redistribuible:** SEC N-PORT vía EDGAR para fondos US (ya cableada); CNMV para fondos españoles.
- **A revisar:** los holdings temáticos ya ingeridos (Procure/Tema/VanEck, tira de noticias y look-through) tienen los derechos sin acreditar: revisar antes de cobrar o ampliar superficie.
- **ESEF:** sin términos de reuso publicados en filings.xbrl.org; ficha no mostrable y catalogado sin servir hasta cerrar derechos.
