import type { Metadata } from 'next';
import Link from 'next/link';

import { getLocale, getT } from '@/lib/i18n/server';
import { publicPageMetadata } from '@/lib/public/public-pages';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    // Misma tarjeta social que el resto de públicas: sin esto faltaba
    // og:url y compartir /developers enseñaba la tarjeta genérica.
    return publicPageMetadata({
        title: t('settings.developers.metaTitle'),
        description: t('settings.developers.metaDescription'),
        path: '/developers',
        locale,
    });
}

const ENDPOINTS: Array<[string, string]> = [
    ['GET /api/v1/me', 'research:read · valuation:read · …'],
    ['GET /api/v1/companies?query=&sector=&limit=&offset=', 'research:read'],
    ['GET /api/v1/companies/{ticker}', 'research:read'],
    ['GET /api/v1/companies/{ticker}/valuation', 'valuation:read'],
    ['GET /api/v1/companies/{ticker}/thesis?include_markdown=false', 'thesis:read'],
    ['GET /api/v1/portfolio', 'portfolio:read'],
    ['GET /api/v1/propicks?limit=&offset=', 'research:read'],
    ['GET /api/v1/watchlist?limit=&offset=', 'watchlist:read'],
    ['GET /api/v1/screener/screens', 'screener:read'],
    ['GET /api/v1/screener/screens/{screen_id}/matches?limit=&offset=', 'screener:read'],
    ['GET /api/v1/community/theses?query=&limit=&offset=', 'community:read'],
    ['GET /api/v1/community/theses/{publication_id}?include_content=false', 'community:read'],
    ['GET /api/v1/openapi.json?format=raw', '—'],
];

const CURL = `export GERARAI_API_KEY="gerar_live_…"
curl -H "Authorization: Bearer $GERARAI_API_KEY" \\
  "https://gerarai.es/api/v1/companies/MSFT/valuation"`;

const JAVASCRIPT = `const response = await fetch(
  "https://gerarai.es/api/v1/watchlist",
  { headers: { Authorization: \`Bearer \${process.env.GERARAI_API_KEY}\` } },
);
const { data } = await response.json();
console.log(data.items);`;

const PYTHON = `import os, requests

response = requests.get(
    "https://gerarai.es/api/v1/portfolio",
    headers={"Authorization": f"Bearer {os.environ['GERARAI_API_KEY']}"},
    timeout=15,
)
print(response.json()["data"]["posiciones"])`;

const MCP = `curl -X POST "https://gerarai.es/api/mcp" \
  -H "Authorization: Bearer $GERARAI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`;

const CLI = `git clone https://github.com/nicogarrr/GerarAI.git
cd GerarAI && npm install -g ./cli
gerarai key set  # pide la clave oculta
gerarai doctor
gerarai whoami
gerarai valuation NVDA MSFT --json
gerarai screens && gerarai screen 1 --limit 20`;

function CodeBlock({ title, code }: { title: string; code: string }) {
    return (
        <div>
            <h3 className="text-base font-semibold text-gray-100">{title}</h3>
            <pre tabIndex={0} className="mt-2 overflow-x-auto rounded-xl border border-gray-700/70 bg-surface-1 p-4 text-sm leading-relaxed text-gray-200">
                <code>{code}</code>
            </pre>
        </div>
    );
}

export default async function DevelopersPage() {
    const t = await getT();
    const section = 'rounded-2xl border border-gray-700/70 bg-surface-1/80 p-4 sm:p-6';
    const heading = 'text-xl font-bold tracking-tight text-gray-100 sm:text-2xl';
    const body = 'mt-2 text-base leading-relaxed text-gray-400';

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-4xl flex-col gap-4 px-4 py-8 sm:gap-6 sm:py-12">
            <header>
                <h1 className="text-4xl font-bold tracking-tight text-gray-100">
                    {t('settings.developers.title')}
                </h1>
                <p className={body}>{t('settings.developers.intro')}</p>
            </header>

            <section className={section}>
                <h2 className={heading}>{t('settings.developers.createKeyTitle')}</h2>
                <p className={body}>{t('settings.developers.createKeyText')}</p>
                <Link
                    href="/settings/conexiones#api"
                    className="mt-4 inline-flex min-h-11 items-center rounded-lg bg-teal-500 px-4 text-base font-semibold text-gray-950"
                >
                    {t('settings.developers.createKeyCta')}
                </Link>
            </section>

            <section className={section}>
                <h2 className={heading}>{t('settings.developers.authTitle')}</h2>
                <p className={body}>{t('settings.developers.authText')}</p>
                <pre tabIndex={0} className="mt-3 overflow-x-auto rounded-xl border border-gray-700/70 bg-surface-1 p-4 text-sm text-gray-200">
                    <code>{'Authorization: Bearer gerar_live_<prefijo>.<secreto>\nX-API-Key: gerar_live_<prefijo>.<secreto>'}</code>
                </pre>
            </section>

            <section className={section}>
                <h2 className={heading}>{t('settings.developers.endpointsTitle')}</h2>
                <p className={body}>{t('settings.developers.endpointsText')}</p>
                <ul className="mt-4 flex flex-col divide-y divide-gray-800">
                    {ENDPOINTS.map(([endpoint, scope]) => (
                        <li key={endpoint} className="flex flex-wrap items-baseline justify-between gap-2 py-2.5">
                            <code className="min-w-0 break-all text-sm text-gray-100">{endpoint}</code>
                            <code className="text-sm text-teal-300">{scope}</code>
                        </li>
                    ))}
                </ul>
                <a
                    href="/api/v1/openapi.json?format=raw"
                    className="mt-4 inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-4 text-base font-medium text-gray-100 hover:border-teal-500/50"
                >
                    {t('settings.developers.openapiCta')}
                </a>
            </section>

            <section className={section}>
                <h2 className={heading}>{t('settings.developers.limitsTitle')}</h2>
                <p className={body}>{t('settings.developers.limitsText')}</p>
            </section>

            <section className={`${section} flex flex-col gap-5`}>
                <h2 className={heading}>{t('settings.developers.examplesTitle')}</h2>
                <CodeBlock title={t('settings.developers.curlTitle')} code={CURL} />
                <CodeBlock title={t('settings.developers.jsTitle')} code={JAVASCRIPT} />
                <CodeBlock title={t('settings.developers.pythonTitle')} code={PYTHON} />
            </section>

            <section className={`${section} flex flex-col gap-5`}>
                <div>
                    <h2 className={heading}>{t('settings.developers.cliTitle')}</h2>
                    <p className={body}>{t('settings.developers.cliText')}</p>
                </div>
                <CodeBlock title={t('settings.developers.cliCodeTitle')} code={CLI} />
            </section>

            <section className={`${section} flex flex-col gap-5`}>
                <div>
                    <h2 className={heading}>{t('settings.developers.mcpTitle')}</h2>
                    <p className={body}>{t('settings.developers.mcpText')}</p>
                </div>
                <CodeBlock title={t('settings.developers.mcpCodeTitle')} code={MCP} />
            </section>

            <section className={section}>
                <h2 className={heading}>{t('settings.developers.blocksTitle')}</h2>
                <p className={body}>{t('settings.developers.blocksText')}</p>
                <p className="mt-3 text-base leading-7 text-gray-400">{t('settings.developers.note')}</p>
            </section>
        </main>
    );
}
