# Panel /mercados: verificación de cobertura y retraso

Cómo se admite, mide y readmite un símbolo del panel en vivo
(`lib/market/live-quotes.ts`). Todo número de este documento sale de
`npm run verify:markets` (red real contra la chart API de Yahoo, fuera de
CI) en la fecha indicada; no hay estimaciones.

## Regla de admisión del catálogo

Un símbolo entra solo si la verificación en vivo demuestra, en sesión:

1. **Precio utilizable** (regular/post/pre mercado, en ese orden).
2. **Cierre de referencia real**: barras diarias suficientes para calcular
   el cambio. Sin referencia, el cambio sale N/D permanentemente y el
   símbolo NO se admite (medido 10-dic-2026: USDCNH=X, EURCNH=X y SR3=F
   tienen barras intradía pero una sola barra diaria; descartados).
3. **Unidad honesta**: la divisa que declara Yahoo (`meta.currency`) debe
   casar con la unidad del catálogo. Los granos, el café, el azúcar, el
   algodón, el ganado y el zumo de naranja se informan en CENTAVOS de
   dólar (USX): unidad `USC` con sufijo ¢, nunca USD (error de 100x).
   El guard en runtime (`currencyMatchesSpec` en parseYahooQuote) descarta
   la fila si el proveedor cambia la divisa declarada.
4. **Retraso coherente con la nota de su grupo** (ver clases abajo).

Los símbolos descartados quedan pineados en
`scripts/live-quotes-guard.test.ts` con el motivo; readmitir uno exige
re-verificarlo y tocar el guard.

## Clases de retraso medidas

Con la herramienta interna, por grupo (la nota de cada grupo declara su
clase; el guard `live-markets-delay-notes-guard.test.ts` la pinea):

| Grupo | Clase declarada | Medida 10-dic-2026 |
|---|---|---|
| divisa | sin retraso apreciable | 0-46 s en majors; 0-1 min en las 51 divisas (03:03 CET) |
| futuro | ~10 minutos | ~10 min (US) |
| materia | ~10 minutos | ~10 min (US); CBOT ~10-13 min (~03:00 CET) |
| accion | ~15 minutos | ~15 min (.MC, sesión) |
| indice | sin retraso (S&P 500/Nasdaq/Dow) / ~15 min (VIX y europeos) / "pueden llegar con retraso" (resto) | Asia ~15-20 min; DXY ~10 min en horario activo y ~100 min fuera de pico (ambas medidas 10-dic-2026, madrugada CET) |

Fuera de sesión la antigüedad mostrada es la edad del último cierre:
honesta, no un fallo. La frescura la dice cada fila (hora del proveedor
y antigüedad); ninguna superficie afirma "tiempo real".

## Re-medición

```
npm run verify:markets
```

El resumen desglosa por grupo (filas OK, N/D, antigüedad máxima). Si un
grupo mide por encima de su clase declarada, la nota y el guard se
cambian juntos. Re-medir: tras tocar el catálogo, tras un cambio de
proveedor, y en cada sesión europea si hubo símbolos añadidos fuera de
sesión (los retrasos solo se miden con el mercado abierto).

Las magnitudes de retraso cambian con la sesión: toda medida de este
documento lleva la hora del probe (ej.: USDIDR=X midió ~8 min a las
03:03 CET y ~127 min una hora después, ambas fuera de la nota del
grupo). Sin hora, la cifra no es reproducible.

Regla derivada (10-dic-2026): los cruces con monedas de sesión local
(BRL, INR, MXN...) pueden medir bien en sus horas y degradarse de
madrugada. EURBRL=X entró con 0-14 s (~01:56 CET) y remidió 19-22 min
(03:42-03:44 CET): salió del catálogo. USDINR=X midió 0 min con India
abierta (04:47 CET) pero 14 min antes de abrir: sigue fuera. Para
admitir un cruce así hacen falta las dos ventanas, la local y la
nocturna.

Estado medido 10-dic-2026 ~05:14 CET: 166 símbolos (39 índices,
8 futuros, 39 acciones, 26 materias, 54 divisas), 166/166 OK, 0 N/D,
en 2,0 s de verificación completa.

## Descartados con evidencia (10-dic-2026)

- `FESX=F`, `^V2TX`, `NI=F`, `FGBL=F`, `^GD.AT`, `LTOS.MC`, `^MCX`: error HTTP.
- `^HSI`: feed congelado (re-confirmado tras la apertura de Hong Kong,
  02:30 CET: 1041 min, misma cotización, 0 barras).
- `^PSI20`, `^MERV` (~54 días), `^CASE30`: feed muerto o sin barras.
- `USDCNH=X`, `EURCNH=X`, `SR3=F`, `USDCLP=X`: sin cierre diario de
  referencia (cambio N/D permanente).
- `USDBRL=X` (~28 min), `USDINR=X` (~3 min): retraso incompatible con la
  nota "sin retraso apreciable" del grupo divisas.
- `MGC=F` (duplica al oro en microcontrato) y `ETH=F` (colisiona con el
  símbolo de Ethereum): decisión de producto, no de verificación.
- `^BEL20`, `^NZ50G`, `^VN30.HM`: HTTP 404 sin datos (02:54 CET).
- `ZO=F` (~44 min, 02:57 CET), `ZR=F` (~29 min, 02:57 CET), `GF=F`
  (~7 h, 02:57 CET), `DC=F` (~5 h, 02:57 CET): retraso incompatible con
  la nota de ~10 min del grupo materias. `RS=F`: sin datos.
- `MXNJPY=X` (~5 min, 02:58 CET), `USDIDR=X` (~8 min, 03:03 CET),
  `EURTHB=X` y `TRYJPY=X` (~4 min, 03:17 CET), `EURINR=X` (~4 min,
  04:12 CET), `EURBRL=X` (19-22 min, 03:42-03:44 CET; había entrado
  con 0-14 s): retraso incompatible con la nota del grupo divisas.
  `EURRON=X`: `meta.currency` vacío (el guard de unidad la dejaría N/D).
- `^BSESN` (Sensex): sin barras intradía con India abierta (precio =
  cierre anterior, 04:47-04:48 CET); `^NSEBANK`, de la misma plaza,
  cotiza en vivo y sí entró. `TIO=F`: sin barras intradía (03:12 CET).
- `000300.SS` (CSI 300), `^TASI.SR`, `DFMGI.AE`: una sola barra diaria
  (cambio N/D permanente, 03:15/04:12 CET). `^QE30.QA`, `^TADAWUL.SR`:
  HTTP 404 (04:12 CET).
- Cripto (BTC/ETH/SOL verificados en tiempo real): NO entra hasta tener
  fuente con licencia clara; la sección cripto del i18n lo declara.

## Política de UI

Sin etiquetas de fuente en la interfaz (veto de Nico, 31-oct-2026). La
veracidad se sostiene por fila: hora del proveedor, antigüedad calculada
y notas de clase de retraso por grupo.
