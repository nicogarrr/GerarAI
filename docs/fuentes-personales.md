# Fuentes personales (claves propias de datos)

Ajustes → Conexiones → **Fuentes personales**: cada espacio puede guardar
su propia clave de nueve fuentes de datos. La clave se guarda cifrada
(Fernet/MultiFernet, misma política que las claves LLM), solo la ve el
propietario del espacio y ninguna respuesta la devuelve: la vista pública
es `configured + last4`. Sustituir es pegar otra: la revisión avisa de que la anterior **sigue
viva en el proveedor hasta revocarla en su web**. Eliminar borra la copia
de GerarAI, **no revoca la clave en el proveedor** (eso se hace en su web).

## Qué promete y qué no

- Guardar **no verifica** la clave contra el proveedor: el estado es
  «guardada sin verificar» hasta que un consumidor la use y falle o acierte.
- Guardar **no programa tareas** ni activa todas las pantallas: cada fuente
  tiene su consumidor (o no lo tiene todavía, ver tabla).
- Sin clave propia se mantiene el comportamiento anterior: clave global de
  la plataforma donde la hay (`resolve_provider_key` devuelve
  `(None, "platform")`) y la vía pública donde existe. Las claves globales
  de Compose (FRED/EIA/Finnhub/FMP) y las de noticias (NewsAPI/Marketaux,
  fuera de este catálogo) **no se retiran**: son el fallback que mantiene
  la cobertura de quien no trae clave.
- Aislamiento: los datos pagados con la cuota de un espacio van bajo el
  namespace `t<tenant>:k<hash(clave)>` y nunca se sirven a otro espacio.
  La identidad viaja firmada (cabeceras de `researchRequest`); la clave
  viaja en el cuerpo de la petición, nunca en una URL.
- Importación pegando: solo líneas `NOMBRE=clave` de las nueve fuentes en
  un campo vacío. Cualquier otra línea (un `.env` completo, secretos
  ajenos) se rechaza y su valor no se conserva.

## Tabla por fuente

Clasificación verificada contra el código el 2026-12-16 (consumidores de
`resolve_provider_key` / `client_for_tenant`).

| Fuente | Alta oficial | Con clave del espacio | Sin clave |
|---|---|---|---|
| FRED | fred.stlouisfed.org/docs/api/api_key.html | **Solo se guarda**: el conector usa la clave global o el CSV público; aún no consume la del espacio | CSV público `fredgraph.csv` en series compatibles |
| EIA | eia.gov/opendata/register.php | Activa: flujos de energía (`energy_flows`) | Sin acceso autenticado desde el espacio |
| Companies House | developer.company-information.service.gov.uk/get-started | Activa: evidencia y conector por espacio | Sin acceso autenticado desde el espacio |
| OpenFIGI | openfigi.com/user/signup | Manual: script `sync_instruments --enrich-openfigi`; sin consumidor en la app ni refresco programado | Anónimo con límite menor (25 req/min) |
| FMP | site.financialmodelingprep.com/register | Activa: refresco FMP de ficha (`client_for_tenant`) | Sin contraste personal (fallback global si hay) |
| Finnhub | finnhub.io/register | Activa: backfill de perfiles del espacio | Sin cuota personal (fallback global si hay) |
| Tiingo | tiingo.com/account/api/token | Manual: actor `ingest_benchmark_etfs` sin cron | Se mantiene la serie pública DTB3; ETF de referencia sin ingerir |
| Twelve Data | twelvedata.com/register | Manual: actor `ingest_twelvedata_fx` sin cron | Se omite la ingesta |
| Alpha Vantage | alphavantage.co/support/#api-key | **Solo se guarda**: `client_for_tenant` existe sin consumidor (solo cuota en salud) | Sin cuota personal |

Licencias de planes gratis: FMP, Finnhub, Tiingo y Twelve Data limitan el
uso a personal/interno; la UI muestra la nota antes de guardar y los datos
traídos con la clave de un espacio no se sirven a otros.

## Limitaciones conocidas

- FRED y Alpha Vantage no consumen aún la clave del espacio; la UI lo dice
  («solo se guarda») en vez de venderlas como activas. Cablearlas es una
  fase posterior: FRED exige pasar el contexto de espacio a un conector
  hoy global/CSV, y Alpha Vantage exige un consumidor real antes que una
  cuota de 25/día gastada sin uso.
- OpenFIGI, Tiingo y Twelve Data dependen de lanzamientos manuales; no hay
  cron que los alimente por guardar la clave.
- No hay sonda de validez al guardar: una clave errónea se descubre en el
  primer consumo (429/401 del proveedor), no en Ajustes.
