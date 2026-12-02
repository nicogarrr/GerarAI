# Catálisis clínicas y evidencia regulatoria (fuentes gratuitas)

Servicio: `app/services/clinical_catalysts_service.py`.
Script: `scripts/enrich_clinical_catalysts.py`.
Sin proveedores de pago, sin claves y sin modelo.

## Qué entra como catalizador futuro

Solo **ClinicalTrials.gov API v2** (`/api/v2/studies`), y solo si se cumplen
las tres condiciones a la vez:

1. Estado activo: `RECRUITING`, `ACTIVE_NOT_RECRUITING`,
   `ENROLLING_BY_INVITATION` o `NOT_YET_RECRUITING`.
2. `leadSponsor.name` normalizado **exactamente igual** al nombre de la
   compañía normalizado. La normalización quita acentos, mayúsculas,
   puntuación y sufijos societarios (`Inc`, `Corp`, `plc`, `Ltd`, `LLC`,
   `Holdings`, `Group`...). No hay coincidencia difusa, por ticker ni por
   colaborador: una filial o un socio no cuentan.
3. `primaryCompletionDateStruct.date` es una fecha ISO **futura**, con un
   máximo de 3 años (`MAX_FUTURE_DAYS = 1095`). Si la fecha falta, no parsea o
   ya pasó, el ensayo se descarta. Las fechas de tipo `ESTIMATED` se marcan
   `estimated: true`.

Se guardan como máximo 3 ensayos nuevos por tesis, deduplicados por NCT.

## Qué es solo evidencia fechada

- **openFDA Drugs@FDA**: envíos con `submission_status == "AP"`, fecha real y
  patrocinador normalizado exacto, dentro de la ventana reciente (365 días por
  defecto).
- **SEC EDGAR submissions**: 8-K/8-K/A con items `1.01`, `2.01`, `2.02` o
  `5.02`, con la fecha real del filing.

Ambas fuentes son eventos **pasados**. El servicio las devuelve con
`past: true` y `future: false`; el script las incluye en el informe como
`evidence_sample`, pero **no** las escribe en `ThesisVersion.catalysts` para no
presentarlas como próximos catalizadores.

## Fallos y datos existentes

Cada fuente se consulta por separado. Un error de red, HTTP o de esquema se
registra en `sources`/`errors` y esa fuente no aporta filas. Si
ClinicalTrials.gov falla, el script conserva los catalizadores clínicos que ya
hubiera en la tesis: un fallo no borra datos. Si la consulta funciona, los
ensayos clínicos previos se sustituyen por los frescos (los ya vencidos dejan
de mostrarse) y el resto de catalizadores se mantiene.

## Uso del script

```bash
cd data-engine

# Dry-run pequeño (por defecto no escribe nada)
python scripts/enrich_clinical_catalysts.py --tenant 2 --limit 5

# Aplicar solo a tickers concretos
python scripts/enrich_clinical_catalysts.py --tenant 2 --tickers PFE,LLY --confirm
```

Alcance: solo tesis `published`/`final` del tenant indicado (por defecto 2),
de empresas con sector/industria sanitarios. No lee ni escribe cartera,
posiciones ni watchlist. `--limit 0` quita el tope de empresas; para producción
conviene revisar primero el dry-run.
