# Servidor MCP de solo lectura

GerarAI expone un servidor MCP (Model Context Protocol) de solo lectura en
`POST /api/mcp`, en la línea de los servidores de OpenBB, Ghostfolio y
Wealthfolio: un cliente MCP (asistente, editor o script) puede consultar el
maestro de empresas y los cierres registrados, con fecha y fuente en cada
precio. No existe ninguna herramienta de escritura ni de administración.

## Estado por defecto

Apagado. Sin configuración, el endpoint responde 404 como si no existiera.
Activarlo es una decisión del operador y exige token propio:

```bash
MCP_SOLO_LECTURA_ENABLED=true
MCP_SOLO_LECTURA_TOKEN=<token de al menos 32 caracteres>
```

Con el flag encendido y sin token válido, el endpoint responde 503
(fail-closed): nunca queda abierto por una configuración a medias.

## Autenticación y límites

- Token Bearer propio, distinto de cualquier otro secreto del sistema,
  comparado en tiempo constante. Token ausente o incorrecto: 401.
- Origen de navegador no declarado: 403. Si un cliente web legítimo lo
  necesita, se declara con `MCP_SOLO_LECTURA_ALLOWED_ORIGIN`.
- Límite de ritmo por IP y huella del token, 60 peticiones por minuto por
  defecto (`MCP_SOLO_LECTURA_RATE_LIMIT_PER_MINUTE`, entre 1 y 600): 429 al
  superarlo.
- Cuerpo máximo de 64 KB, sin peticiones por lote, solo POST.

## Herramientas

| Herramienta | Argumentos | Devuelve |
| --- | --- | --- |
| `consultar_empresas` | `query`, `limit` (máx. 20) | Empresas del maestro (ticker, nombre, bolsa, divisa, sector, industria) |
| `consultar_empresa` | `ticker` | Ficha básica de la empresa |
| `consultar_ultimo_cierre` | `ticker` | Último cierre registrado con fecha, fuente y hora de registro |
| `consultar_historico_precios` | `ticker`, `limit` (máx. 60) | Cierres recientes con fecha y fuente |
| `consultar_cartera` | — | Solo con el permiso de cartera descrito abajo |

Los campos devueltos son una lista blanca: no salen identificadores internos
(ISIN, CIK), notas de listado, costes ni ningún secreto. Una fuente registrada
sin nombre comercial catalogado se declara como «Fuente registrada».

Cualquier nombre de herramienta fuera de la lista —incluidos intentos de
escritura o administración— se rechaza sin tocar la base de datos, igual que
cualquier método JSON-RPC distinto de `initialize`, `ping`, `tools/list` y
`tools/call`.

## Cartera: segundo permiso

La cartera no forma parte de la superficie por defecto. Solo existe si el
operador la habilita aparte y declara qué cuenta autoriza:

```bash
MCP_SOLO_LECTURA_CARTERA_ENABLED=true
MCP_SOLO_LECTURA_CARTERA_TENANT_ID=<id de la cuenta autorizada>
```

Sin ambas condiciones la herramienta ni se anuncia en `tools/list` ni
responde. El cliente no puede elegir cuenta: no es un argumento. El resumen
incluye ticker, cantidad, valor en divisa base y fecha; no incluye costes.

## Ejemplo

```bash
curl -s https://<tu-dominio>/api/mcp \
  -H "Authorization: Bearer $MCP_SOLO_LECTURA_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"consultar_ultimo_cierre","arguments":{"ticker":"SAN"}}}'
```
