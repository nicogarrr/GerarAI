/**
 * Ajustes: datos fiscales, modelo de IA con clave propia y Telegram.
 * La API key jamas se renderiza desde el servidor: solo el last4.
 * Ejecucion: node --experimental-strip-types --test scripts/settings-page-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: Node ejecuta directamente el mapa de rutas en TypeScript.
import { legacyRedirect } from '../lib/routing/legacy-redirects.ts';

const read = (path: string) => readFileSync(path, 'utf8');

describe('ajustes', () => {
  const hub = read('app/(root)/settings/page.tsx');
  const ai = read('app/(root)/settings/ia/page.tsx');
  const tax = read('app/(root)/settings/fiscalidad/page.tsx');
  const connections = read('app/(root)/settings/conexiones/page.tsx');
  const form = read('components/settings/TaxDeclarantForm.tsx');
  const llmForm = read('components/settings/LlmSettingsForm.tsx');
  const llmAction = read('lib/actions/llm-settings.actions.ts');
  it('cada ajuste vive en su propia página, con su estado visible', () => {
    // El índice ya no es una página infinita: enlaza a las 5 páginas reales
    // y muestra el estado de cada integración.
    assert.match(hub, /requireAuthenticatedUser/);
    assert.match(hub, /SettingsNav/);
    for (const href of ['/settings/perfil', '/settings/conexiones', '/settings/dca-alertas', '/settings/ia', '/settings/fiscalidad']) {
      assert.ok(hub.includes(`href="${href}"`), `el índice no enlaza a ${href}`);
    }
    assert.match(hub, /ibkrSyncStatus/);
    assert.match(hub, /llmQuotaAlert/);
    // La página de IA ofrece el modelo y su cuota; la fiscal, los datos del declarante.
    assert.match(ai, /requireAuthenticatedUser/);
    assert.ok(ai.includes("title={t('settings.llm.title')}"));
    assert.match(ai, /LlmSettingsForm/);
    assert.match(ai, /LlmUsagePanel/);
    assert.match(ai, /llmQuotaAlert/);
    assert.match(tax, /requireAuthenticatedUser/);
    assert.ok(tax.includes("title={t('settings.tax.title')}"));
    // Conexiones muestra IBKR (con aviso si lleva días sin sincronizar) y Telegram.
    assert.match(connections, /requireAuthenticatedUser/);
    assert.match(connections, /IBKRConnectionForm/);
    assert.match(connections, /TelegramLinkPanel/);
    assert.match(connections, /ibkrSyncStatus/);
    for (const [locale, taxTitle, llmTitle] of [['es', 'Datos fiscales del declarante', 'Modelo de IA'], ['en', 'Declarant tax details', 'AI model']]) {
      const messages = JSON.parse(read(`lib/i18n/messages/${locale}/settings.json`));
      assert.equal(messages.tax.title, taxTitle);
      assert.equal(messages.llm.title, llmTitle);
    }
    assert.doesNotMatch(ai + tax + connections, /getResearchSettings|Conectores|Presupuesto|Entorno de ejecuci/);
    assert.doesNotMatch(ai + tax + connections, /TELEGRAM_(BOT_TOKEN|LINK_SECRET|CHAT_ID)/);
  });
  it('el formulario guarda lo que lee el Modelo 720', () => {
    for (const key of ['apellidos_nombre', 'nif', 'numero_declaracion', 'telefono']) {
      assert.match(form, new RegExp(`'${key}'`));
    }
    assert.match(form, /filed_720_before/);
    assert.match(form, /custody/);
    assert.match(form, /custody_entities/);
    assert.match(form, /first_acquisition_dates/);
    assert.match(form, /saveTaxDeclarant/);
  });
  it('el formulario LLM nunca pinta la clave del servidor', () => {
    assert.match(llmForm, /saveLlmSettings/);
    assert.match(llmForm, /testLlmConnection/);
    assert.match(llmForm, /api_key_last4/);
    assert.match(llmForm, /type="password"/);
    assert.doesNotMatch(llmForm, /initial\.api_key\b/);
    assert.doesNotMatch(llmForm, /defaultValue=\{[^}]*api[_-]?key/i);
    assert.ok(llmForm.includes("t('settings.llm.paidNote')"));
    for (const [locale, paid] of [['es', /Los proveedores de pago los paga el usuario/], ['en', /Paid providers are paid by the user/]] as const) {
      assert.match(JSON.parse(read(`lib/i18n/messages/${locale}/settings.json`)).llm.paidNote, paid);
    }
    assert.match(llmForm, /href="\/privacidad"/);
  });
  it('la accion solo devuelve la vista del backend (sin clave)', () => {
    assert.match(llmAction, /researchRequest<LlmSettings>\('\/api\/settings\/llm'/);
    assert.match(llmAction, /api_key_last4/);
    assert.doesNotMatch(llmAction, /api_key:\s*string;\s*\n\s*api_key_last4/);
  });
  it('reintento por sección, nombre sin confusión, Telegram con fin y modo DCA visible', () => {
    // Cada página con datos del servidor reintenta ella sola (router.refresh)
    // en vez de «No disponible ahora. Recarga la página.» sin botón.
    for (const page of ['perfil', 'conexiones', 'dca-alertas', 'ia', 'fiscalidad']) {
      const src = read(`app/(root)/settings/${page}/page.tsx`);
      assert.match(src, /SectionRetry/);
      assert.doesNotMatch(src, /settings\.unavailable/);
    }
    // El placeholder del nombre no parece un valor guardado («inversor_2026»)
    // y «Guardar» deshabilitado explica por qué.
    const username = read('components/settings/UsernameForm.tsx');
    assert.match(username, /settings\.username\.placeholder/);
    assert.doesNotMatch(username, /auth\.signUp\.usernamePlaceholder/);
    assert.match(username, /settings\.username\.unchangedHint/);
    // Telegram no se queda en «Comprobando…» para siempre: timeout con reintento.
    assert.match(read('components/settings/TelegramLinkPanel.tsx'), /STATUS_TIMEOUT_MS/);
    // El modo DCA por defecto tiene un control visible con su nombre.
    assert.match(read('components/settings/DcaAlertsForm.tsx'), /settings\.dca\.defaultModeTitle/);
    for (const locale of ['es', 'en']) {
      const messages = JSON.parse(read(`lib/i18n/messages/${locale}/settings.json`));
      assert.equal(typeof messages.common.retry, 'string');
      assert.equal(typeof messages.dca.defaultModeTitle, 'string');
      assert.equal(typeof messages.dca.defaultModeHint, 'string');
      assert.equal(typeof messages.username.placeholder, 'string');
      assert.equal(typeof messages.username.emptyHint, 'string');
      assert.equal(typeof messages.username.unchangedHint, 'string');
    }
  });
  it('las lecturas de Ajustes tienen techo de 10 s y el índice reintenta', () => {
    // Vivo 11-dic-2026: /settings tardó ~30 s y acabó en «No disponible» en
    // las 4 tarjetas sin botón de reintento. Causa: researchRequest 15 s +
    // reintento automático tras timeout = hasta ~24 s por lectura, sin
    // techo en la página. El techo vive en la página (no en las actions
    // compartidas) para no cambiar a otros llamadores.
    const timeout = read('lib/settings/with-timeout.ts');
    assert.match(timeout, /SETTINGS_READ_TIMEOUT_MS = 10_000/);
    assert.match(timeout, /withSettingsTimeout/);
    assert.match(timeout, /Promise\.race/);
    for (const page of ['page.tsx', 'perfil/page.tsx', 'conexiones/page.tsx', 'dca-alertas/page.tsx', 'ia/page.tsx', 'fiscalidad/page.tsx']) {
      assert.match(read(`app/(root)/settings/${page}`), /withSettingsTimeout/);
    }
    // El índice reintenta sin recargar la app cuando alguna lectura falla.
    assert.match(hub, /HubRetry/);
    const hubRetry = read('components/settings/HubRetry.tsx');
    assert.match(hubRetry, /router\.refresh/);
    assert.match(hubRetry, /settings\.common\.retry/);
    for (const locale of ['es', 'en']) {
      const messages = JSON.parse(read(`lib/i18n/messages/${locale}/settings.json`));
      assert.equal(typeof messages.common.retry, 'string');
    }
  });
  it('el menu del avatar enlaza a /settings y a la página de IA, y el enlace antiguo redirige', () => {
    // #7523: el menu del avatar se carga diferido en UserDropdownMenu.tsx.
    const dropdown = read('components/UserDropdownMenu.tsx');
    assert.ok(dropdown.includes('<IntentLink href="/settings"'));
    assert.ok(dropdown.includes('<IntentLink href="/settings/ia"'));
    assert.match(dropdown, /t\('shell.user.aiModel'\)/);
    assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/shell.json', 'utf8')).user.aiModel, 'Modelo de IA');
    assert.equal(legacyRedirect('/research/settings'), '/settings');
    // Enlaces antiguos /settings#<sección> redirigen a su página real.
    const redirect = read('components/settings/SettingsLegacyHashRedirect.tsx');
    assert.match(redirect, /llm: '\/settings\/ia'/);
    assert.match(redirect, /dca: '\/settings\/dca-alertas'/);
    assert.match(redirect, /fiscal: '\/settings\/fiscalidad'/);
  });
});
