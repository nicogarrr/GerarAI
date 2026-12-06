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
# SHA del commit desplegado: next.config.ts lo incrusta como NEXT_PUBLIC_BUILD_SHA (client-errors).
ARG APP_BUILD_SHA

ENV NEXT_PUBLIC_APP_URL=$NEXT_PUBLIC_APP_URL
ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL
ENV NEXT_PUBLIC_FINNHUB_API_KEY=$NEXT_PUBLIC_FINNHUB_API_KEY
ENV NEXT_PUBLIC_SUPPORT_EMAIL=$NEXT_PUBLIC_SUPPORT_EMAIL
ENV APP_BUILD_SHA=$APP_BUILD_SHA

# Build de producción
RUN npm run build

# Runner - imagen final de producción
FROM base AS runner
WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1

# Crear usuario no-root
RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

# Copiar archivos necesarios
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000

ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

CMD ["node", "server.js"]
