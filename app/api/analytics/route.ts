import { createHash } from 'node:crypto';
import { NextResponse } from 'next/server';

import {
    analyticsDay,
    analyticsEnabled,
    analyticsExpiresAt,
    parseAnalyticsHit,
} from '@/lib/analytics/aggregate';
import { connectToDatabase } from '@/database/mongoose';

/**
 * Ingesta de analítica agregada (ver lib/analytics/aggregate.ts).
 *
 * Apagada por defecto: sin `ANALYTICS_AGGREGATE_ENABLED=true` responde 204
 * y no guarda nada. Encendida, solo incrementa el contador diario del
 * bucket: sin userId, sin IP, sin user-agent en el registro. La IP solo
 * alimenta un freno anti-abuso efímero en memoria (hash, ventana de un
 * minuto, nunca persistido); con varias instancias el freno es por
 * instancia, suficiente para que un bot no infle los contadores a placer.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const MAX_BODY_BYTES = 512;
const RATE_WINDOW_MS = 60_000;
const RATE_MAX_PER_WINDOW = 60;
const rateBuckets = new Map<string, { windowStart: number; count: number }>();

function rateLimited(request: Request): boolean {
    const forwarded = request.headers.get('x-forwarded-for')?.split(',')[0]?.trim() ?? '';
    const key = createHash('sha256').update(forwarded || 'unknown').digest('hex').slice(0, 16);
    const now = Date.now();
    const bucket = rateBuckets.get(key);
    if (!bucket || now - bucket.windowStart >= RATE_WINDOW_MS) {
        rateBuckets.set(key, { windowStart: now, count: 1 });
        if (rateBuckets.size > 10_000) rateBuckets.clear();
        return false;
    }
    bucket.count += 1;
    return bucket.count > RATE_MAX_PER_WINDOW;
}

let ttlIndexPromise: Promise<unknown> | null = null;

export async function POST(request: Request) {
    if (!analyticsEnabled(process.env)) {
        return new NextResponse(null, { status: 204 });
    }
    if (rateLimited(request)) {
        return new NextResponse(null, { status: 429 });
    }
    const raw = await request.text().catch(() => '');
    if (raw.length > MAX_BODY_BYTES) {
        return new NextResponse(null, { status: 413 });
    }
    let body: unknown = null;
    try {
        body = JSON.parse(raw);
    } catch {
        return new NextResponse(null, { status: 400 });
    }
    const hit = parseAnalyticsHit(body);
    if (!hit) {
        return new NextResponse(null, { status: 400 });
    }
    try {
        const mongoose = await connectToDatabase();
        const db = mongoose?.connection?.db;
        if (!db) return new NextResponse(null, { status: 503 });
        const collection = db.collection('analytics_daily');
        // Retención 90 días: TTL sobre expiresAt, creado una vez por proceso.
        ttlIndexPromise ??= collection.createIndex(
            { expiresAt: 1 },
            { expireAfterSeconds: 0, name: 'analytics_daily_ttl' },
        ).catch(() => null);
        await ttlIndexPromise;
        const now = new Date();
        const day = analyticsDay(now);
        await collection.updateOne(
            { _id: `${day}|${hit.event}|${hit.bucket}` as never },
            {
                $inc: { count: 1 },
                $setOnInsert: {
                    day,
                    event: hit.event,
                    bucket: hit.bucket,
                    expiresAt: analyticsExpiresAt(now),
                },
            },
            { upsert: true },
        );
        return new NextResponse(null, { status: 204 });
    } catch {
        // La analítica nunca rompe la navegación: fallo silencioso para el
        // cliente, visible en logs del servidor sin datos del hit.
        console.error('[analytics] aggregate counter write failed');
        return new NextResponse(null, { status: 503 });
    }
}
