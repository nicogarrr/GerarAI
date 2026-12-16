import { NextResponse, type NextRequest } from 'next/server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { withAuthErrors } from '@/lib/auth/route-auth';
import { siteUrl } from '@/lib/config/site';
import {
    OPENROUTER_OAUTH_COOKIE,
    finishOpenRouterOAuth,
    openRouterOAuthCookieOptions,
} from '@/lib/settings/openrouter-oauth';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/**
 * Vuelta de OpenRouter: valida state/sesión, guarda la clave cifrada en el
 * servidor y vuelve a Ajustes sin clave ni verifier en la URL. La cookie del
 * flujo se borra siempre (un solo uso).
 */
async function getHandler(request: NextRequest) {
    const user = await requireAuthenticatedUser();
    const secret = process.env.BETTER_AUTH_SECRET ?? '';
    const ok = secret
        ? await finishOpenRouterOAuth({
            userId: user.id,
            secret,
            cookieValue: request.cookies.get(OPENROUTER_OAUTH_COOKIE)?.value,
            code: request.nextUrl.searchParams.get('code'),
            state: request.nextUrl.searchParams.get('state'),
        })
        : false;
    const response = NextResponse.redirect(
        `${siteUrl()}/settings/ia?openrouter=${ok ? 'ok' : 'error'}`,
        { headers: { 'Cache-Control': 'no-store' } },
    );
    response.cookies.set(OPENROUTER_OAUTH_COOKIE, '', {
        ...openRouterOAuthCookieOptions(),
        maxAge: 0,
    });
    return response;
}

export const GET = withAuthErrors(getHandler);
