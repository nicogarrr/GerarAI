# ============================================
# Dockerfile para Frontend Next.js
# ============================================

FROM node:22-alpine AS base

# Alpine fixes CVE-2026-4738 in zlib 1.4-r0. All stages inherit it.
RUN apk add --no-cache --upgrade "zlib>=1.4-r0"

# Instalar dependencias solo cuando sea necesario
FROM base AS deps
RUN apk add --no-cache libc6-compat
WORKDIR /app

# Copiar archivos de dependencias
COPY package.json package-lock.json* ./
# npm prepare runs before the source tree is copied.
COPY scripts/install-hooks.mjs ./scripts/install-hooks.mjs
RUN npm ci

# Builder - compilar la aplicación
FROM base AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Desactivar telemetría de Next.js
ENV NEXT_TELEMETRY_DISABLED=1

# Variables públicas en tiempo de compilación (incrustadas estáticamente en el bundle de cliente Next.js)
ARG NEXT_PUBLIC_APP_URL
ARG NEXT_PUBLIC_SITE_URL
ARG NEXT_PUBLIC_FINNHUB_API_KEY
ARG NEXT_PUBLIC_SUPPORT_EMAIL
ARG NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY
# Procedencia de precio encendida por defecto en codigo; este arg es su
# apagado de emergencia en build (=false). Analitica agregada: cableada
# pero sin valor por defecto (decision de privacidad del dueno).
ARG NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED
ARG NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED
# SHA del commit desplegado: next.config.ts lo incrusta como NEXT_PUBLIC_BUILD_SHA (client-errors).
ARG APP_BUILD_SHA

ENV NEXT_PUBLIC_APP_URL=$NEXT_PUBLIC_APP_URL
ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL
ENV NEXT_PUBLIC_FINNHUB_API_KEY=$NEXT_PUBLIC_FINNHUB_API_KEY
ENV NEXT_PUBLIC_SUPPORT_EMAIL=$NEXT_PUBLIC_SUPPORT_EMAIL
ENV NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY=$NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY
ENV NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED=$NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED
ENV NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED=$NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED
ENV APP_BUILD_SHA=$APP_BUILD_SHA

# La fase TypeScript de `next build` (ignoreBuildErrors=false) supera el heap
# por defecto de Node (~2 GB) y muere por OOM sin errores de tipo (medido en
# A14 sobre 20cf15f5: compila, OOM en «Running TypeScript»; con 4096 MB pasa
# en 68 s). Sin esto el pipeline necesita el workaround ignoreBuildErrors=true
# y el build deja de type-checkear. Mismo techo que scripts/typecheck.mjs.
ENV NODE_OPTIONS=--max-old-space-size=4096

# Build de producción
RUN npm run build

# Runner - imagen final de producción
FROM base AS runner
WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
# El SHA ya va horneado en el bundle (NEXT_PUBLIC_BUILD_SHA, ver builder);
# repetirlo en runtime lo hace verificable con `docker exec ... env` sin
# abrir la UI. Sin esto, APP_BUILD_SHA no existe en el contenedor final
# (el ARG/ENV del builder no cruza de stage) y parece que el deploy no lo
# exporto (anomalia A13/A14).
ARG APP_BUILD_SHA
ENV APP_BUILD_SHA=$APP_BUILD_SHA

# Crear usuario no-root
RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

# Copiar archivos necesarios
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

# CVE-2026-140229..140252 (node-tar < 8.0): ninguna imagen base de node ni npm
# publicado trae tar 8 (npm 12.2.3 empaqueta 7.5.22), asi que el fix es no
# distribuir esas copias. El runtime solo ejecuta `node server.js`: npm, npx,
# corepack y yarn sobran, y next/dist/compiled/tar solo lo usa download-swc.js
# (build/dev), nunca el servidor standalone. El stage builder no llega a la imagen final.
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
      /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
      /usr/local/bin/yarn /usr/local/bin/yarnpkg /opt/yarn-* \
    && find /app -type d -path '*/next/dist/compiled/tar' -prune -exec rm -rf {} +

# Historial de /estado en volumen (docker-compose.frontend.yml): el
# directorio nace con dueno nextjs para que el volumen nuevo herede ese
# dueno y el proceso pueda escribir sin correr como root.
RUN mkdir -p /data/status && chown nextjs:nodejs /data/status

USER nextjs

EXPOSE 3000

ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

CMD ["node", "server.js"]
