import { writeFileSync } from 'node:fs';
import { CliError, describeCliError, sessionCookieFromHeaders } from './client.mjs';
import { maskSecret, normalizeBaseUrl, saveConfig } from './config.mjs';
import { cellText, findRows, printData, renderTable } from './format.mjs';

const enc = encodeURIComponent;

/** Con API key, los datos salen de la API pública v1 (scopes por bloque);
 *  sin ella, de las rutas de sesión de la web. */
const hasKey = (ctx) => Boolean(ctx.config.apiKey);

/** Error de uso: salida 2, para que un agente corrija los argumentos en vez
 *  de reintentar igual que ante un fallo de red o de autenticación (1). */
const usage = (message, hint = null) => new CliError(message, { code: 'usage_error', exitCode: 2, hint });

function needKey(ctx, comando, scope = 'screener:read') {
    if (!hasKey(ctx)) {
        throw new CliError(`«gerarai ${comando}» necesita una API key.`, {
            code: 'api_key_required',
            hint: `Créala en Ajustes → Conexiones → API pública (scope ${scope}) y guárdala con «gerarai key set <clave>».`,
        });
    }
}

function needTicker(args, usageText) {
    const ticker = args[0]?.trim().toUpperCase();
    if (!ticker || !/^[A-Z0-9.^=-]{1,32}$/.test(ticker)) {
        throw usage(`Falta un ticker válido. Uso: ${usageText}`);
    }
    return ticker;
}

// Techo por invocación: cada ticker es una petición a la API (con clave,
// una por ticker contra el límite de 60/min). Sin techo, un agente podía
// lanzar cientos en paralelo y agotar la cuota de la clave en un comando.
const MAX_TICKERS = 20;

function tickers(args, usageText) {
    const list = [...new Set(args.flatMap((a) => a.split(',')).map((t) => t.trim().toUpperCase()).filter(Boolean))];
    if (!list.length || list.some((t) => !/^[A-Z0-9.^=-]{1,32}$/.test(t))) {
        throw usage(`Faltan tickers válidos. Uso: ${usageText}`);
    }
    if (list.length > MAX_TICKERS) {
        throw usage(`Máximo ${MAX_TICKERS} tickers por comando (pediste ${list.length}); divídelo en tandas.`);
    }
    return list;
}

function intFlag(flags, name, fallback, { min = 1, max = 500 } = {}) {
    if (flags[name] === undefined) return fallback;
    // Number(true) es 1: un --limit sin valor no debe valer como limit=1.
    const value = typeof flags[name] === 'boolean' ? NaN : Number(flags[name]);
    if (!Number.isInteger(value) || value < min || value > max) {
        throw usage(`--${name} debe ser un entero entre ${min} y ${max}.`);
    }
    return value;
}

function offsetFlag(flags) {
    return intFlag(flags, 'offset', 0, { min: 0, max: 100000 });
}

export const COMMANDS = {
    async login(ctx, args, flags) {
        if (flags.email && args[0]) throw usage('Pasa el correo una sola vez: «gerarai login --email tu@correo.es».');
        const email = flags.email || args[0] || (await ctx.prompt('Correo: '));
        if (!email) throw usage('Falta el correo. Uso: gerarai login --email tu@correo.es');
        const password = ctx.env.GERARAI_PASSWORD || (await ctx.promptSecret('Contraseña: '));
        if (!password) throw usage('Falta la contraseña.');
        const { headers, text } = await ctx.client.request('/api/auth/sign-in/email', {
            method: 'POST',
            body: { email, password },
        });
        const cookie = sessionCookieFromHeaders(headers);
        if (!cookie) {
            throw new CliError('El servidor no devolvió cookie de sesión.', {
                code: 'no_session_cookie',
                hint: 'Si tu cuenta tiene verificación en dos pasos, inicia sesión en la web; el CLI aún no la soporta.',
            });
        }
        const user = safeJson(text)?.user ?? null;
        const path = saveConfig({
            baseUrl: ctx.config.baseUrl,
            sessionCookie: cookie, sessionOrigin: ctx.config.baseUrl, email,
        }, ctx.env);
        if (ctx.json) return printData({ ok: true, email, user: user?.name ?? null, config: path }, ctx);
        ctx.out(`Sesión iniciada como ${email}. Configuración guardada en ${path} (0600).`);
    },

    async logout(ctx) {
        try {
            await ctx.client.request('/api/auth/sign-out', { method: 'POST', body: {} });
        } catch {
            // Cerrar en local aunque el servidor no responda.
        }
        saveConfig({ sessionCookie: null, sessionOrigin: null }, ctx.env);
        ctx.out(ctx.json ? JSON.stringify({ ok: true }) : 'Sesión cerrada y cookie borrada de la configuración.');
    },

    async whoami(ctx) {
        if (hasKey(ctx)) {
            printData(await ctx.client.getJson('/api/v1/me'), ctx);
            return;
        }
        const session = await ctx.client.getJson('/api/auth/get-session');
        if (!session?.user) {
            throw new CliError('No hay sesión activa.', { code: 'no_session', hint: 'Inicia sesión con «gerarai login».' });
        }
        printData(ctx.json ? session : session.user, ctx);
    },

    async key(ctx, args) {
        const [action, value] = args;
        if (action === 'set') {
            // Sin argumento se pide oculta: en argv la clave queda en el
            // historial de la shell y en la lista de procesos.
            const secret = value || (await ctx.promptSecret('API key (gerar_live_…): '));
            if (!secret) throw usage('Uso: gerarai key set [clave] (sin clave la pide oculta)');
            const path = saveConfig({ apiKey: secret, apiKeyOrigin: ctx.config.baseUrl }, ctx.env);
            const formatoOk = /^gerar_live_[0-9a-f]+\..+/.test(secret);
            if (ctx.json) {
                return printData(
                    { ok: true, action: 'set', apiKey: maskSecret(secret), config: path, format_ok: formatoOk },
                    ctx,
                );
            }
            const formato = formatoOk
                ? 'Pruébala con «gerarai whoami» o «gerarai doctor».'
                : 'Ojo: no tiene el formato gerar_live_<prefijo>.<secreto> de las claves de GerarAI.';
            ctx.out(`API key guardada en ${path} (0600): ${maskSecret(secret)}\n${formato}`);
            return;
        }
        if (action === 'clear') {
            if (value) throw usage('Uso: gerarai key clear (sin argumentos)');
            const path = saveConfig({ apiKey: null, apiKeyOrigin: null }, ctx.env);
            if (ctx.json) return printData({ ok: true, action: 'clear', config: path }, ctx);
            ctx.out('API key borrada de la configuración.');
            return;
        }
        if (action === 'show' || action === undefined) {
            if (value) throw usage('Uso: gerarai key show (sin argumentos)');
            printData(
                { apiKey: maskSecret(ctx.config.apiKey), baseUrl: ctx.config.baseUrl, config: ctx.config.path },
                ctx,
            );
            return;
        }
        throw usage('Uso: gerarai key set <clave> | gerarai key show | gerarai key clear');
    },

    async config(ctx, args) {
        const [action, name, value] = args;
        if (action === 'set' && name === 'base-url' && value) {
            const baseUrl = normalizeBaseUrl(value);
            const path = saveConfig({ baseUrl }, ctx.env);
            if (ctx.json) {
                return printData({
                    ok: true, baseUrl, config: path,
                    credentials_need_reentry: Boolean(ctx.config.needsApiKeyEntry || ctx.config.needsSessionEntry),
                }, ctx);
            }
            ctx.out(`URL base: ${baseUrl}`);
            if (ctx.config.needsApiKeyEntry || ctx.config.needsSessionEntry) {
                ctx.out('Las credenciales antiguas sin origen siguen sin usarse. Guarda la clave o inicia sesión de nuevo en el origen de confianza.');
            }
            return;
        }
        if (action === 'show' || action === undefined) {
            if (name || value) throw usage('Uso: gerarai config show (sin argumentos)');
            printData(
                {
                    baseUrl: ctx.config.baseUrl,
                    email: ctx.config.email,
                    session: ctx.config.sessionCookie ? maskSecret(ctx.config.sessionCookie) : '(sin sesión)',
                    apiKey: maskSecret(ctx.config.apiKey),
                    config: ctx.config.path,
                },
                ctx,
            );
            return;
        }
        throw usage('Uso: gerarai config show | gerarai config set base-url <url>');
    },

    async doctor(ctx) {
        const checks = [];
        const probe = async (name, path, valid = () => true) => {
            try {
                const data = await ctx.client.getJson(path);
                if (!valid(data)) throw new CliError('Respuesta inesperada del servidor.', { code: 'invalid_response' });
                checks.push({ check: name, estado: 'ok', detalle: summarize(data) });
                return data;
            } catch (error) {
                checks.push({ check: name, estado: 'error', detalle: error.message });
                return null;
            }
        };
        await probe('salud (/api/health)', '/api/health');
        await probe('backend (/api/backend-status)', '/api/backend-status');
        const session = ctx.config.sessionCookie
            ? await probe('sesión (/api/auth/get-session)', '/api/auth/get-session', (data) => Boolean(data?.user))
            : null;
        const keyCheck = hasKey(ctx)
            ? await probe('API key (/api/v1/me)', '/api/v1/me', (data) => Boolean(data?.key && Array.isArray(data.scopes)))
            : null;
        checks.push({
            check: 'configuración',
            estado: 'ok',
            detalle: `${ctx.config.path} · base ${ctx.config.baseUrl} · sesión ${ctx.config.sessionCookie ? 'guardada' : (ctx.config.needsSessionEntry ? 'requiere nuevo login' : 'ausente')} · apiKey ${ctx.config.apiKey ? 'definida' : (ctx.config.needsApiKeyEntry ? 'requiere guardar de nuevo' : 'ausente')}`,
        });
        if (ctx.json) {
            printData(
                { checks, user: session?.user?.email ?? null, apiKey: keyCheck ? 'ok' : null },
                ctx,
            );
        } else {
            ctx.out(renderTable(checks));
            if (!ctx.config.sessionCookie && !hasKey(ctx)) {
                ctx.out(
                    '\nSin sesión ni API key: usa «gerarai login» o crea una clave en Ajustes → Conexiones → API pública y «gerarai key set <clave>».',
                );
            }
        }
        return checks.some((c) => c.estado === 'error') ? 1 : 0;
    },

    async search(ctx, args, flags) {
        const query = args.join(' ').trim().toLowerCase();
        const limit = intFlag(flags, 'limit', 25, { max: 100 });
        const offset = offsetFlag(flags);
        if (hasKey(ctx)) {
            const data = await ctx.client.getJson(
                `/api/v1/companies?query=${enc(query)}&limit=${limit}&offset=${offset}`,
            );
            printData(ctx.json ? data : (data?.companies ?? []), ctx);
            if (!ctx.json && data?.has_more) {
                ctx.out(`Hay más empresas: continúa con «gerarai search ${query} --limit ${limit} --offset ${data.next_offset}».`);
            }
            return;
        }
        const failed = Symbol('failed');
        const [popular, priority] = await Promise.all([
            ctx.client.getJson('/api/search/popular').catch(() => failed),
            ctx.client.getJson('/api/search/priority').catch(() => failed),
        ]);
        if (popular === failed && priority === failed) {
            // Antes: [] con salida 0 en --json, indistinguible de «no hay
            // empresas» cuando en realidad no se pudo consultar nada.
            throw new CliError('No se pudo consultar el buscador (populares ni cartera/watchlist).', {
                code: 'search_unavailable',
                hint: 'Comprueba la conexión con «gerarai doctor» o usa una API key («gerarai key set»).',
            });
        }
        let rows = [
            ...asRows(popular).map((r) => ({ fuente: 'popular', ...flattenSymbol(r) })),
            ...asRows(priority?.portfolio).map((r) => ({ fuente: 'cartera', ...flattenSymbol(r) })),
            ...asRows(priority?.watchlist).map((r) => ({ fuente: 'watchlist', ...flattenSymbol(r) })),
        ];
        if (query) {
            rows = rows.filter((row) => JSON.stringify(row).toLowerCase().includes(query));
        }
        rows = dedupe(rows).slice(offset, offset + limit);
        if (!ctx.json && !rows.length) {
            ctx.out(
                '(sin resultados) Sin API key se filtran populares, cartera y watchlist; con clave («gerarai key set») la búsqueda es en todo el catálogo.',
            );
            return;
        }
        printData(rows, ctx);
    },

    async company(ctx, args) {
        const ticker = needTicker(args, 'gerarai company NVDA');
        if (hasKey(ctx)) {
            const [company, valuation] = await Promise.all([
                ctx.client.getJson(`/api/v1/companies/${enc(ticker)}`),
                ctx.client
                    .getJson(`/api/v1/companies/${enc(ticker)}/valuation`)
                    .catch((error) => partialError(ctx, error)),
            ]);
            printData({ ticker, company, valuation }, ctx);
            // Fallo parcial visible también en el código de salida: un
            // agente no debe dar por buena una valoración que es un error.
            return valuation?.error ? 1 : 0;
        }
        const [quote, valuation] = await Promise.all([
            ctx.client.getJson(`/api/companies/${enc(ticker)}/extended-quote`).catch((error) => partialError(ctx, error)),
            ctx.client.getJson(`/api/valuation-summaries?symbols=${enc(ticker)}`).catch((error) => partialError(ctx, error)),
        ]);
        printData({ ticker, quote, valuation: valuation?.[ticker] ?? valuation }, ctx);
        // Sin sesión ambas llamadas son 401: antes salía 0 con dos errores
        // incrustados y un script lo tomaba por éxito. Un fallo parcial
        // también es 1, igual que con API key.
        return quote?.error || valuation?.error ? 1 : 0;
    },

    async valuation(ctx, args) {
        const list = tickers(args, 'gerarai valuation NVDA MSFT');
        if (hasKey(ctx)) return printValuationV1(ctx, list);
        const data = await ctx.client.getJson(`/api/valuation-summaries?symbols=${list.map(enc).join(',')}`);
        const missing = list.some((ticker) => !data?.[ticker]);
        if (ctx.json) {
            printData(data, ctx);
            return missing ? 1 : 0;
        }
        const rows = list.map((ticker) => ({ ticker, ...(data?.[ticker] ?? { estado: 'sin datos' }) }));
        ctx.out(renderTable(rows));
        return missing ? 1 : 0;
    },

    async thesis(ctx, args, flags) {
        const ticker = needTicker(args, 'gerarai thesis NVDA [--out tesis.md]');
        let markdown;
        let thesis = null;
        let textSource = 'session_memo';
        if (hasKey(ctx)) {
            const data = await ctx.client.getJson(
                `/api/v1/companies/${enc(ticker)}/thesis?include_markdown=true`,
            );
            const { markdown: rawMarkdown, ...metadata } = data ?? {};
            thesis = metadata;
            textSource = rawMarkdown ? 'thesis_markdown' : 'executive_summary';
            markdown = data?.markdown || data?.executive_summary || '';
            if (!markdown) throw new CliError(`La tesis de ${ticker} no trae texto.`, { code: 'empty_response' });
        } else {
            markdown = await ctx.client.getText(`/api/thesis-memo/${enc(ticker)}`);
        }
        if (flags.out) {
            try {
                writeFileSync(flags.out, markdown);
            } catch (error) {
                throw new CliError(`No se pudo escribir la tesis en ${flags.out} (${error.code ?? 'error de escritura'}).`, {
                    code: 'output_write_failed',
                    hint: 'Comprueba que la carpeta existe y tienes permiso de escritura.',
                });
            }
            ctx.out(ctx.json ? JSON.stringify({ ok: true, ticker, out: flags.out }) : `Tesis de ${ticker} guardada en ${flags.out} (${markdown.length} caracteres).`);
            return;
        }
        if (ctx.json) return printData({ ticker, markdown, text_source: textSource, thesis }, ctx);
        ctx.out(markdown);
    },

    async moat(ctx, args, flags) {
        const ticker = args[0] ? needTicker(args, 'gerarai moat [ticker]') : null;
        const rows = await moatRows(ctx, flags);
        const filtered = ticker
            ? rows.filter((row) => JSON.stringify(row).toUpperCase().includes(ticker))
            : rows;
        printData(filtered.slice(0, intFlag(flags, 'limit', ticker ? 5 : 25)), ctx);
    },

    async screener(ctx, _args, flags) {
        let rows = await moatRows(ctx, flags);
        if (flags.sort) {
            const field = flags.sort;
            const fields = [...new Set(rows.flatMap((row) => (row && typeof row === 'object' ? Object.keys(row) : [])))];
            if (rows.length && !fields.includes(field)) {
                throw usage(`--sort ${field} no es un campo de las filas (campos: ${fields.join(', ')}).`);
            }
            rows = [...rows].sort((a, b) => (Number(b[field]) || 0) - (Number(a[field]) || 0));
        }
        if (flags['min-score'] !== undefined) {
            const min = Number(flags['min-score']);
            if (!Number.isFinite(min)) throw usage('--min-score debe ser un número.');
            rows = rows.filter((row) => scoreOf(row) >= min);
        }
        printData(rows.slice(0, intFlag(flags, 'limit', 25)), ctx);
    },

    async screens(ctx, _args, flags) {
        needKey(ctx, 'screens');
        const data = await ctx.client.getJson('/api/v1/screener/screens');
        const rows = (data?.screens ?? []).slice(0, intFlag(flags, 'limit', 50, { max: 200 }));
        // --json respeta el mismo --limit que la tabla (antes lo ignoraba).
        printData(ctx.json ? { ...data, screens: rows } : rows, ctx);
    },

    async screen(ctx, args, flags) {
        needKey(ctx, 'screen <id>');
        const id = Number(args[0]);
        if (!Number.isInteger(id) || id < 1) {
            throw usage('Uso: gerarai screen <id> [--limit N]  (ids en «gerarai screens»)');
        }
        const limit = intFlag(flags, 'limit', 100, { max: 500 });
        const offset = offsetFlag(flags);
        const data = await ctx.client.getJson(
            `/api/v1/screener/screens/${id}/matches?limit=${limit}&offset=${offset}`,
        );
        if (ctx.json) return printData(data, ctx);
        const rows = (data?.matches ?? []).map((m) => ({
            ticker: m.ticker,
            nombre: m.name,
            resultado: cellText(m.result),
        }));
        if (data?.screen) {
            ctx.out(
                `${data.screen.name} (#${data.screen.id}) · última ejecución: ${data.screen.last_run_at ?? '—'} · ${data.total ?? rows.length} resultados`,
            );
        }
        ctx.out(renderTable(rows));
        if (data?.has_more) {
            ctx.out(`Hay más resultados: continúa con «gerarai screen ${id} --limit ${limit} --offset ${data.next_offset}».`);
        }
    },

    async community(ctx, args, flags) {
        needKey(ctx, 'community', 'community:read');
        const limit = intFlag(flags, 'limit', 20, { max: 100 });
        const offset = offsetFlag(flags);
        const query = args.join(' ').trim();
        const data = await ctx.client.getJson(
            `/api/v1/community/theses?limit=${limit}&offset=${offset}${query ? `&query=${enc(query)}` : ''}`,
        );
        if (ctx.json) return printData(data, ctx);
        const rows = (data?.items ?? []).map((item) => ({
            id: item.id, ticker: item.ticker ?? '—', titulo: item.title,
            autor: item.author ?? '—', visibilidad: item.visibility,
            me_gusta: item.like_count, comentarios: item.comment_count,
        }));
        ctx.out(renderTable(rows));
        if (data?.has_more) {
            ctx.out(`Hay más tesis: continúa con «gerarai community${query ? ` ${query}` : ''} --limit ${limit} --offset ${data.next_offset}».`);
        }
        ctx.out('Detalle: «gerarai community-thesis <id> [--content]».');
    },

    async 'community-thesis'(ctx, args, flags) {
        needKey(ctx, 'community-thesis <id>', 'community:read');
        const id = Number(args[0]);
        if (!Number.isInteger(id) || id < 1) {
            throw usage('Uso: gerarai community-thesis <id> [--content]  (ids en «gerarai community»)');
        }
        const data = await ctx.client.getJson(
            `/api/v1/community/theses/${id}?include_content=${flags.content ? 'true' : 'false'}`,
        );
        if (ctx.json) return printData(data, ctx);
        ctx.out(`${data.title} (#${data.id})${data.ticker ? ` · ${data.ticker}` : ''} · @${data.author ?? '—'} · ${data.visibility}`);
        if (data.summary) ctx.out(data.summary);
        if (data.content) ctx.out(`\n${data.content}${data.content_truncated ? '\n… (texto acotado; la tesis completa está en la web)' : ''}`);
        else if (!data.can_read_full) ctx.out('Sin acceso al texto completo de esta tesis.');
    },

    async propicks(ctx, _args, flags) {
        needKey(ctx, 'propicks', 'research:read');
        const limit = intFlag(flags, 'limit', 20, { max: 100 });
        const offset = offsetFlag(flags);
        const data = await ctx.client.getJson(`/api/v1/propicks?limit=${limit}&offset=${offset}`);
        if (ctx.json) return printData(data, ctx);
        if (!data?.run) {
            ctx.out(data?.note ?? '(sin selección ProPicks utilizable todavía)');
            return;
        }
        ctx.out(
            `ProPicks · run #${data.run.id} · ${data.run.as_of ?? '—'} · ` +
            `${data.total ?? data.picks?.length ?? 0} aptas de ${data.run.universe_size ?? '—'}` +
            `${data.shared ? ' · selección compartida' : ''}`,
        );
        ctx.out(renderTable((data.picks ?? []).map((p) => ({
            rank: p.rank, ticker: p.ticker, nombre: p.name,
            sector: p.sector, score: p.score,
        }))));
        if (data?.has_more) {
            ctx.out(`Hay más aptas: continúa con «gerarai propicks --limit ${limit} --offset ${data.next_offset}».`);
        }
    },

    async news(ctx, args, flags) {
        const ticker = needTicker(args, 'gerarai news NVDA [--days 14]');
        const days = intFlag(flags, 'days', 14, { min: 1, max: 30 });
        const data = await ctx.client.getJson(`/api/companies/${enc(ticker)}/novedades?days=${days}`);
        printData(data, ctx);
    },

    async watchlist(ctx, _args, flags) {
        const limit = intFlag(flags, 'limit', 25);
        const offset = offsetFlag(flags);
        if (hasKey(ctx)) {
            // La API pagina (limit 1-500 + offset + has_more/next_offset):
            // el --limit se pide al servidor, no se recorta en cliente, y
            // --json respeta la misma página que el modo humano.
            const data = await ctx.client.getJson(
                `/api/v1/watchlist?limit=${limit}&offset=${offset}`,
            );
            if (ctx.json) return printData(data, ctx);
            printData(data?.items ?? [], ctx);
            if (data?.has_more) {
                ctx.out(`Hay más en tu watchlist: continúa con «gerarai watchlist --limit ${limit} --offset ${data.next_offset}».`);
            }
            return;
        }
        if (offset > 0) {
            throw new CliError('«--offset» en watchlist necesita una API key (scope watchlist:read).', {
                code: 'api_key_required',
                hint: 'Créala en Ajustes → Conexiones → API pública y guárdala con «gerarai key set <clave>».',
            });
        }
        // La vista previa de sesión admite 1-24; pedir 25 la hacía caer
        // al defecto del servidor (3 filas) sin decir nada.
        printData(await ctx.client.getJson(`/api/home/watchlist?limit=${Math.min(limit, 24)}`), ctx);
    },

    async portfolio(ctx) {
        if (hasKey(ctx)) {
            printData(await ctx.client.getJson('/api/v1/portfolio'), ctx);
            return;
        }
        printData(await ctx.client.getJson('/api/home/portfolio'), ctx);
    },

    async alerts(ctx) {
        printData(await ctx.client.getJson('/api/alerts/overview'), ctx);
    },

    async compare(ctx, args) {
        const list = tickers(args, 'gerarai compare NVDA MSFT GOOGL');
        if (list.length < 2) throw usage('Compara al menos dos tickers: gerarai compare NVDA MSFT');
        if (hasKey(ctx)) return printValuationV1(ctx, list);
        const data = await ctx.client.getJson(`/api/valuation-summaries?symbols=${list.map(enc).join(',')}`);
        const missing = list.some((ticker) => !data?.[ticker]);
        if (ctx.json) {
            printData(data, ctx);
            return missing ? 1 : 0;
        }
        const metrics = [...new Set(list.flatMap((t) => Object.keys(data?.[t] ?? {})))];
        if (!metrics.length) {
            ctx.out('(sin datos de valoración para esos tickers)');
            return 1;
        }
        const rows = metrics.map((metric) => ({
            métrica: metric,
            ...Object.fromEntries(list.map((t) => [t, cellText(data?.[t]?.[metric])])),
        }));
        ctx.out(renderTable(rows));
        return missing ? 1 : 0;
    },
};

function partialError(ctx, error) {
    if (!ctx.json) return { error: error.message };
    const details = describeCliError(error);
    return { error: details.message, error_details: details };
}

async function printValuationV1(ctx, list) {
    const data = await valuationV1(ctx, list);
    if (ctx.json) printData(data, ctx);
    else ctx.out(renderTable(list.map((ticker) => valuationRow(ticker, data[ticker]))));
    return Object.values(data).some((value) => value?.error) ? 1 : 0;
}

async function valuationV1(ctx, list) {
    const entries = await Promise.all(
        list.map(async (ticker) => [
            ticker,
            await ctx.client
                .getJson(`/api/v1/companies/${enc(ticker)}/valuation`)
                .catch((error) => partialError(ctx, error)),
        ]),
    );
    return Object.fromEntries(entries);
}

function valuationRow(ticker, data) {
    if (!data || data.error) return { ticker, estado: data?.error ?? 'sin datos' };
    const t = data.thesis ?? {};
    const outputs = Object.fromEntries(
        (data.model_outputs ?? []).map((o) => [o.scenario, o]),
    );
    const pick = (...names) => {
        for (const name of names) {
            if (outputs[name]?.value_per_share != null) return outputs[name].value_per_share;
        }
        return null;
    };
    return {
        ticker,
        precio: t.current_price ?? null,
        bajista: t.bear_value ?? pick('bear', 'pesimista', 'downside'),
        base: t.base_value ?? pick('base', 'central'),
        alcista: t.bull_value ?? pick('bull', 'optimista', 'upside'),
        esperado: t.expected_value ?? null,
        margen_seguridad:
            t.margin_of_safety ?? outputs.base?.margin_of_safety ?? null,
        moneda: data.currency ?? null,
    };
}

async function moatRows(ctx, flags) {
    if (flags.csv && ctx.json) {
        throw usage('--csv y --json son excluyentes: elige un formato de salida.');
    }
    if (flags['min-confidence'] !== undefined && !Number.isFinite(Number(flags['min-confidence']))) {
        throw usage('--min-confidence debe ser un número.');
    }
    const params = new URLSearchParams();
    if (flags.sector) params.set('sector', flags.sector);
    if (flags['min-confidence'] !== undefined) params.set('min_confidence', flags['min-confidence']);
    if (flags.csv) {
        const csv = await ctx.client.getText(`/api/moat/ranking?format=csv&${params}`, 'text/csv');
        ctx.out(csv);
        throw new SilentExit();
    }
    const data = await ctx.client.getJson(`/api/moat/ranking${params.size ? `?${params}` : ''}`);
    return findRows(data) ?? asRows(data);
}

export class SilentExit extends Error {}

function asRows(value) {
    if (Array.isArray(value)) return value;
    return findRows(value) ?? [];
}

function flattenSymbol(row) {
    if (typeof row === 'string') return { ticker: row };
    return row && typeof row === 'object' ? row : { valor: row };
}

function dedupe(rows) {
    const seen = new Set();
    return rows.filter((row) => {
        const key = `${row.fuente}:${row.ticker ?? row.symbol ?? JSON.stringify(row)}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

function scoreOf(row) {
    for (const key of ['score', 'moatScore', 'moat_score', 'puntuacion', 'puntuación']) {
        if (Number.isFinite(Number(row?.[key]))) return Number(row[key]);
    }
    return 0;
}

function summarize(data) {
    if (!data || typeof data !== 'object') return cellText(data);
    const parts = ['estado', 'status', 'version', 'build']
        .filter((k) => data[k] !== undefined)
        .map((k) => `${k}=${data[k]}`);
    if (data.user?.email) parts.push(`usuario=${data.user.email}`);
    return parts.join(' ') || 'respuesta recibida';
}

function safeJson(text) {
    try {
        return JSON.parse(text);
    } catch {
        return null;
    }
}
