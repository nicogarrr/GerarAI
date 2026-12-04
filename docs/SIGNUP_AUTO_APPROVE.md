# Autoaprobacion de altas: de donde sale la IP y como operarla

Codigo: `lib/auth/signup-gate*.ts`. La puerta esta apagada salvo `ALLOW_AUTO_APPROVE=true` en el entorno del front.

## Origen de la IP (verificado)

La puerta usa solo el ULTIMO valor de `x-forwarded-for`. `x-real-ip` no se usa: el cliente puede fijarlo.
Sin `x-forwarded-for` la alta queda pending (`ip_unknown`).

| Despliegue | Quien escribe `x-forwarded-for` | Evidencia |
| --- | --- | --- |
| VM Oracle: Caddy (`caddy:2-alpine`, `docker-compose.prod.yml`) -> frontend | Caddy. Sin `trusted_proxies` (el `infra/caddy/Caddyfile` no lo define) Caddy ignora el valor entrante y lo reemplaza por la IP del socket | https://github.com/caddyserver/caddy/blob/master/modules/caddyhttp/reverseproxy/reverseproxy.go ("By default, no proxies are trusted, so existing values will be ignored") y PR https://github.com/caddyserver/caddy/pull/4507 |
| Vercel | Vercel sobrescribe la cabecera con la IP publica del cliente | https://vercel.com/docs/headers/request-headers |

Condiciones que rompen esta garantia (y `tests/unit/infra/caddy-forwarded-for.test.ts` falla si se dan en el Caddyfile):
- anadir `trusted_proxies` (global o en `reverse_proxy`): Caddy pasaria a conservar el valor del cliente;
- reescribir `X-Forwarded-For` con `header_up`.
Si algun dia hay otro proxy delante de Caddy (CDN), la IP que ve la puerta sera la del CDN: todos los usuarios compartirian cupo por IP. Entonces hay que configurar `trusted_proxies` con los rangos del CDN Y revisar este documento y la funcion `gateClientIp`.

No verificado aqui: el comportamiento de Caddy en la VM real (no hay acceso desde este entorno); la evidencia es la documentacion y el codigo fuente de Caddy, mas la lectura del Caddyfile.

## Limites (todos por hora, por defecto)

- 10 autoaprobaciones globales (`AUTO_APPROVE_MAX_PER_HOUR`).
- 2 autoaprobaciones por IP (`SIGNUP_MAX_APPROVED_PER_IP_PER_HOUR`): una IP no puede agotar el cupo global.
- 5 intentos de alta por IP, el resto 429 (`SIGNUP_MAX_PER_IP_PER_HOUR`).
- Un intento que acaba pending devuelve su reserva del cupo global (record_failed o tope horario).
- Limite que no cubre: una alta que la puerta aprueba pero que luego falla dentro de better-auth (por ejemplo, contrasena invalida) no devuelve su reserva; lo acota el tope por IP.

## Kill switch

`scripts/mint-signup-gate-token.mjs` genera un token de 24 h con alcance propio. `POST /api/admin/signup-gate` con `Authorization: Bearer <token>` y `Content-Type: application/json` cambia el modo a `pending` o `auto`.
