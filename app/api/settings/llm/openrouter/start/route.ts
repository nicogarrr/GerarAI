import { NextResponse } from 'next/server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { withAuthErrors } from '@/lib/auth/route-auth';
import { siteUrl } from '@/lib/config/site';
import {
    OPENROUTER_OAUTH_COOKIE,
    openRouterOAuthCookieOptions,
    startOpenRouterOAuth,
} from '@/lib/settings/openrouter-oauth';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/** Inicia «Conectar OpenRouter» (PKCE): exige sesión y redirige a OpenRouter. */
async function getHandler() {
    const user = await requireAuthenticatedUser();
    const secret = process.env.BETTER_AUTH_SECRET ?? '';
    if (!secret) {
        return NextResponse.redirect(`${siteUrl()}/settings/ia?openrouter=error`, {
            headers: { 'Cache-Control': 'no-store' },
        });
    }
    const { url, cookieValue } = startOpenRouterOAuth(user.id, secret);
    const response = NextResponse.redirect(url, {
        headers: { 'Cache-Control': 'no-store' },
    });
    response.cookies.set(OPENROUTER_OAUTH_COOKIE, cookieValue, openRouterOAuthCookieOptions());
    return response;
}

export const GET = withAuthErrors(getHandler);
