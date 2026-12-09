# Migracion de la biblioteca legacy a `knowledge_rag_v2` (2026-12-09)

## Alcance

- Tenant: 2 (biblioteca real del propietario).
- 124 documentos de doctrina (`fund_letter`, `book`, `article`,
  `third_party_thesis`) y 5.889 chunks legacy.
- Se excluyen 725 `own_thesis`: su version publicada se sincroniza por
  `app://theses/<TICKER>/v<N>` y migrarlas duplicaria versiones. El script
  admite `--include-own-thesis` si se decide incluirlas.
- La parte 3/3 de la antologia de Howard Marks (documento 976, 998 chunks) se
  ingirio en la biblioteca legacy antes de la migracion; las tres partes entran
  en el lote.

## Procedencia

- `source_sha256`: checksum del fichero original cuando existe; si no, sha256
  del texto migrado.
- `rights`: los tipos privados y `visibility=tenant_private` quedan en
  `private_use`; `public=true` con licencia declarada pasa a `open_license` (o
  `public_domain` si la licencia lo dice); el resto queda en `unknown`.
- `published_date` solo si el legacy la tenia. `as_of` no se rellena.
- No se re-extrajo ningun PDF con Docling: se reconstruyo un
  `ExtractedDocument` desde `knowledge_chunks` (seccion y pagina incluidas).
- La corrida usa `--direct-chunks`: cada chunk legacy (<=2.500 caracteres,
  dentro de la ventana de e5-large) se guarda 1:1 como padre e hijo. Es el
  `shortcut` declarado para evitar 20.391 hijos (3.344 padres) y quedarse en
  5.889 puntos, manteniendo offsets, pagina y cita exacta. El re-chunking
  200/900 queda disponible para un reindex de precision posterior.

## Backup previo

- Postgres: `/home/ubuntu/backups/rag-v2-20261209/rag_backup_20261209.dump`
  (`pg_dump -Fc` de `knowledge_documents`, `knowledge_chunks`,
  `knowledge_rag_sources`, `knowledge_rag_parents`; 16 MB).
- Qdrant:
  `/home/ubuntu/backups/rag-v2-20261209/knowledge_rag_v2-3540884085123082-2026-12-09-12-57-04.snapshot`
  (43 MB; checksum Qdrant `8466104c...e7315f7` verificado con `sha256sum`).

## Comandos

```bash
cd data-engine
python scripts/migrate_legacy_knowledge_to_rag_v2.py --tenant-id 2          # dry-run
python scripts/migrate_legacy_knowledge_to_rag_v2.py --tenant-id 2 --apply
python scripts/verify_knowledge_migration.py --tenant-id 2
python scripts/run_knowledge_eval.py --tenant-id 2 --out /tmp/prod-eval.json
```

El lote se ejecuto en dos shards (`--document-ids-file`) con procesos de baja
prioridad para no quitar CPU a produccion. Cada documento es idempotente: una
fuente ya `indexed` se salta y un fallo se marca `failed` sin detener el lote.

El chunking de control sobre esos 124 documentos da **3.344 padres y
20.391 hijos** con el modo de precision; las 27 citas literales del golden
set se comprobaron contra los padres resultantes: **0 fallos**. Con
`--direct-chunks` el indice queda en 5.889 padres/hijos 1:1.

## Resultados

[pendiente de cerrar tras la corrida]
