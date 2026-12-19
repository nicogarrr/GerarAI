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
| FRED | fred.stlouisfed.org/docs/api/api_key.html | Activa para el tipo libre de riesgo del WACC, con caché por espacio y clave | Clave de plataforma si existe o CSV público en series compatibles |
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

- Alpha Vantage solo guarda la clave. Las consultas FRED fuera del WACC mantienen su comportamiento anterior.
- Finnhub puede actualizar los hechos y documentos del espacio sin clave global.
  Cuando usa una clave personal no modifica el directorio de empresas compartido.
- Las credenciales globales deben estar autorizadas para uso compartido. Antes de retirar
  una, comprobar la cobertura sin ella en un entorno de prueba. Revisar WACC y series
  macro para FRED, flujos de energía para EIA, contraste financiero para FMP y perfiles,
  noticias y cotizaciones para Finnhub. NewsAPI y Marketaux aún no admiten claves por espacio.
- OpenFIGI, Tiingo y Twelve Data dependen de lanzamientos manuales; no hay
  cron que los alimente por guardar la clave.
- No hay sonda de validez al guardar: una clave errónea se descubre en el
  primer consumo (429/401 del proveedor), no en Ajustes.

## Tus fuentes de datos (catálogo buscable y sonda)

Ajustes → Conexiones → **Tus fuentes de datos** permite buscar por nombre,
categoría (precios, fundamentales, noticias, macro…) o palabra clave, escoger
la fuente, pegar la clave y pulsar **Comprobar conexión**. La sonda usa solo
la clave guardada de tu espacio —nunca la de la plataforma—, hace una llamada
mínima, no escribe caché ni datos y clasifica el resultado (correcta, no
válida, sin cuota, fuera de plan o inalcanzable) sin mostrar la clave.

Catálogo ampliado con Massive (antes Polygon.io), EODHD, Marketaux e
Intrinio. Hoy esas cuatro se guardan cifradas y se comprueban; todavía no
nutren pantallas, y la propia tarjeta lo declara como «solo se guarda». Las
que ya nutren consultas son las marcadas activas en la tabla (FRED/WACC, EIA,
Companies House, FMP fundamentales y Finnhub perfiles), siempre con
namespace por espacio y clave: ningún dato pagado con tu cuota se sirve a
otro espacio ni entra en caché compartida.
