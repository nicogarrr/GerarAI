/**
 * D2c: ningun 'use client' sin motivo.
 *
 * Por que un guard y no una nota en el README: cada 'use client' es un modulo
 * de JS que el navegador descarga, parsea y ejecuta para pintar algo que el
 * servidor ya sabe pintar. Cuando la directiva no esta justificada, ese JS es
 * gasto invisible, y a los tres meses ya nadie recuerda por que estaba. Un
 * guard lo convierte en un fallo de CI en vez de en una opinion.
 *
 * Que mira: un fichero de `components/` o `app/` con la directiva en el
 * prologo tiene que emitir AL MENOS una senal de cliente:
 *   - un hook de cliente (useState/useEffect/useReducer/useRef/useContext/
 *     useTransition/..., los de `next/navigation` y los de `react-dom`);
 *   - un event handler JSX (onClick, onChange, onSubmit, ...);
 *   - acceso a window/document/localStorage/navigator/...;
 *   - `dynamic(..., { ssr: false })`, `lazy` o `createContext`;
 *   - un paquete que solo funciona en cliente (@radix-ui/*, recharts, cmdk,
 *     sonner, react-hook-form, ...);
 *   - o importar un modulo que ya es cliente (sin la directiva, el import
 *     revienta).
 *
 * Lo que NO cuenta como motivo, y por eso hay una lista de excepciones: que
 * el fichero lo importe un Client Component. En ese caso sigue siendo cliente
 * por herencia, asi que quitar la directiva no ahorra un solo byte y solo
 * anade ruido al diff. Esa es la UNICA categoria con excepciones, y cada
 * entrada lleva escrito por que sigue asi.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/no-useless-use-client.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { tmpdir } from 'node:os';
import { analyzeSource, auditRepo, auditUseClient } from './use-client-audit.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');

/**
 * Excepciones de `components/`.
 *
 * Unico motivo admitido: el fichero lo importa un Client Component, asi que
 * ya es cliente por herencia y la directiva es redundante pero inocua. No se
 * tocan porque convertirlos no ahorra bytes: son hoja del subarbol cliente de
 * PortfolioTabs / ProPicksTabs / TaxesView.
 */
const COMPONENTS_EXCEPTIONS: Record<string, string> = {
  'components/liquid-glass/controls/Icon.tsx':
    'Copia verbatim del registro Liquid Glass (MIT): solo la importan Checkbox/RangeSlider/Switch, que ya son cliente, asi que la directiva es redundante por herencia y quitarla romperia la regla de no editar el kit.',
};

/**
 * Excepciones de `app/`.
 *
 * Vacia a proposito: los ficheros de `app/` con la directiva
 * (error, global-error, ownership/SyncButton) la necesitan de
 * verdad (useState/useEffect/useTransition + handlers de submit), asi que el
 * mismo guard pasa sin excepciones. Se deja la lista declarada para que anadir
 * una excepcion aqui sea un acto explicito y no un descuido.
 */
const APP_EXCEPTIONS: Record<string, string> = {};

/**
 * Allowlist por ruta de las directivas 'use client' justificadas.
 *
 * Antes habia un contador total: dos PRs paralelas que anadiesen un fichero
 * cliente chocaban siempre en el numero, y el que mergeaba segundo dejaba
 * main en rojo. La lista por ruta mantiene el mismo rigor (un fichero
 * cliente nuevo NO listado falla; una entrada obsoleta falla) y las PRs
 * paralelas solo anaden lineas distintas.
 *
 * Alta de un fichero cliente nuevo: anade su ruta ordenada alfabeticamente
 * con el motivo (la senal de cliente que lo exige). El motivo se lee en la
 * revision; el guard exige que el fichero exista, siga teniendo la
 * directiva y el detector la siga justificando.
 */
const JUSTIFIED_USE_CLIENT: Record<string, string> = {
  'app/(auth)/error.tsx': 'importa cliente: components/errors/RouteErrorView.tsx.',
  'app/(public)/error.tsx': 'importa cliente: components/errors/RouteErrorView.tsx.',
  'app/(root)/error.tsx': 'importa cliente: components/errors/RouteErrorView.tsx.',
  'app/(root)/inversores/_components/IngestLettersButton.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/inversores/_components/InvestorSelector.tsx': 'useRouter · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/inversores/_components/InvestorViewSelector.tsx': 'useRouter · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/inversores/_components/LibraryChat.tsx': 'useRef · useEffect · jsx-onClick.',
  'app/(root)/inversores/_components/PaginationNav.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'app/(root)/inversores/_components/SyncPortfoliosButton.tsx': 'useState · browser:window · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/inversores/conceptos/OptionsLab.tsx': 'useState · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/knowledge-graph/error.tsx': 'importa cliente: components/errors/RouteErrorView.tsx.',
  'app/(root)/ownership/SyncButton.tsx': 'useTransition · useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/temas/_components/MarketThemesRefreshing.tsx': 'useRouter · useEffect · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/temas/_components/ThemeBrainButton.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/temas/_components/ThemeOrderToggle.tsx': 'useRouter · useTransition · useState · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'app/(root)/track-record/TrackRecordMain.tsx': 'browser:HTMLElement · browser:window · useRef · useEffect · browser:document · jsx-onClickCapture.',
  'app/global-error.tsx': 'browser:document · useEffect · jsx-onClick.',
  'components/alerts/AlertAnalysisDialogContent.tsx': 'importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertCreateDialogContent.tsx': 'jsx-onClick · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertEditDialogContent.tsx': 'jsx-onClick · jsx-onChange · importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertFormFields.tsx': 'useState · useEffect · useRef · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertSnoozeDialogContent.tsx': 'jsx-onClick · jsx-onChange · importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/auth/AuthLegalNav.tsx': 'usePathname marca la ruta activa y el layout de autenticación es servidor.',
  'components/errors/NotFoundMarker.tsx': 'useEffect · importa cliente: lib/ui/not-found-signal.ts.',
  'components/ai/AiAvailabilityNotice.tsx': 'useState · useRef · useEffect · useSyncExternalStore · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertBacklogPanel.tsx': 'useState · useEffect · jsx-onClick · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertChannelSummary.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertsList.tsx': 'useState · useRef · useEffect · browser:document · jsx-onClick · jsx-onKeyDown · jsx-onChange · jsx-onToggle · jsx-onSelect · jsx-onPageChange · importa cliente: components/ui/pagination.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/AlertsManager.tsx': 'useState · useEffect · jsx-onValueChange · jsx-onSelect · jsx-onChange · jsx-onClick · useSearchParams · useRef · browser:window · jsx-onOpenChange · jsx-onEscapeKeyDown · jsx-onGoToChannels · jsx-onRetryChannels · jsx-onRetry · jsx-onChanged · jsx-onConfirm · importa cliente: components/PrivateViewCacheScope.tsx · importa cliente: components/alerts/AlertBacklogPanel.tsx · importa cliente: components/alerts/AlertChannelSummary.tsx · importa cliente: components/ui/stale-data-banner.tsx · importa cliente: components/ui/info-tip.tsx · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: components/ui/dialog.tsx · importa cliente: components/ui/select.tsx · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: components/ui/label.tsx · importa cliente: components/system/SectionLoadError.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/alerts/AlertsList.tsx.',
  'components/alerts/CombinedAlertPanel.tsx': 'jsx-onValueChange · jsx-onChange · useRouter · useState · browser:document · jsx-onSelect · jsx-onClick · importa cliente: components/ui/label.tsx · importa cliente: components/ui/info-tip.tsx · importa cliente: components/ui/select.tsx · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/DeliveryChannelsPanel.tsx': 'useState · useEffect · jsx-onClick · jsx-onChange · importa cliente: components/alerts/EmailNotifications.tsx · importa cliente: components/alerts/PushNotifications.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/EmailNotifications.tsx': 'useState · useEffect · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/PushNotifications.tsx': 'browser:localStorage · browser:window · browser:navigator · useState · useRef · useEffect · jsx-onClick · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/alerts/SessionBriefingsToggle.tsx': 'useState · useEffect · jsx-onClick · jsx-onChange · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/analytics/AnalyticsBeacon.tsx': 'usePathname · useEffect · browser:window · browser:navigator.',
  'components/analytics/AnalyticsOptOut.tsx': 'useState · useEffect · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/auth/AccountStatusNotice.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/auth/AuthNavigationLocale.tsx': 'useContext · importa cliente: lib/i18n/client.tsx.',
  'components/auth/ForgotPasswordForm.tsx': 'useState · useEffect · browser:document · jsx-onSubmit · jsx-onChange · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/auth/ResetPasswordForm.tsx': 'useRouter · useState · useEffect · useRef · jsx-onSubmit · jsx-onChange · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/auth/SocialSignInButtons.tsx': 'useState · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/brain/BrainAnswerMarkdown.tsx': 'createContext · useContext · useEffect · next-dynamic · jsx-spread · jsx-onClick · libreria cliente: react-markdown · importa cliente: lib/i18n/client.tsx.',
  'components/brain/BrainExpertTeam.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/brain/BrainGuideAnswer.tsx': 'jsx-onClick · useState · browser:document · jsx-onReturn · importa cliente: lib/i18n/client.tsx · importa cliente: components/brain/BrainAnswerMarkdown.tsx.',
  'components/brain/BrainLibraryAnswer.tsx': 'jsx-onClick · libreria cliente: react-markdown · importa cliente: lib/i18n/client.tsx.',
  'components/brain/BrainSources.tsx': 'jsx-spread · importa cliente: lib/i18n/client.tsx.',
  'components/brain/GlobalBrain.tsx': 'browser:window · jsx-onClick · next-dynamic · usePathname · useState · useEffect · browser:document · useRef · browser:HTMLElement · jsx-onClose · jsx-onClearKnowledge · importa cliente: lib/i18n/client.tsx · importa cliente: components/brain/GlobalBrainPanel.tsx · importa cliente: components/ai/AiAvailabilityNotice.tsx.',
  'components/brain/GlobalBrainPanel.tsx': 'next-dynamic · usePathname · useSearchParams · useEffect · useState · useRef · browser:window · useLayoutEffect · browser:navigator · browser:document · jsx-onClick · jsx-onValueChange · jsx-onSelect · jsx-onBlur · jsx-onBack · jsx-onChange · jsx-onCopy · jsx-onPanelAction · jsx-onNavigate · jsx-onSubmit · jsx-onKeyDown · libreria cliente: react-markdown · importa cliente: components/ai/AiAvailabilityNotice.tsx · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/brain/BrainGuideAnswer.tsx · importa cliente: components/brain/BrainAnswerMarkdown.tsx · importa cliente: components/brain/BrainExpertTeam.tsx · importa cliente: components/brain/BrainSources.tsx · importa cliente: components/brain/BrainLibraryAnswer.tsx.',
  'components/brain/HeaderBrainButton.tsx': 'jsx-onPointerDown · jsx-onFocus · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/brain/GlobalBrainPanel.tsx.',
  'components/cache/LastGoodScreen.tsx': 'browser:HTMLElement · usePathname · useRouter · useSearchParams · useState · browser:window · useRef · browser:document · useEffect · jsx-onRetry · importa cliente: components/PrivateViewCacheScope.tsx · importa cliente: components/ui/degraded-state.tsx · importa cliente: components/ui/stale-data-banner.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/calendar/CalendarTabs.tsx': 'usePathname · useRef · browser:HTMLElement · useState · useEffect · browser:new ResizeObserver · browser:ResizeObserver · jsx-onScroll · jsx-onFocus · importa cliente: components/layout/LinkPendingIndicator.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/calendar/CompanyLogo.tsx': 'useState · useRef · browser:document · useEffect · jsx-onLoad · jsx-onError · importa cliente: components/ui/name-avatar.tsx.',
  'components/calendar/SubscriptionManager.tsx': 'useState · useRef · useEffect · browser:navigator · jsx-onClick · jsx-onFocus · useTransition · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/common/AnalystTargetLine.tsx': 'jsx-spread · useState · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/common/ExtendedHoursLine.tsx': 'useState · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/common/HistoryBackLink.tsx': 'useEffect · browser:window · useSyncExternalStore · jsx-spread · jsx-onClick.',
  'components/common/PriceProvenanceLine.tsx': 'importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/corporate-actions/CorporateActionsView.tsx': 'useState · jsx-onChange · jsx-onClick · importa cliente: components/data/RecordViews.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/data/RecordViews.tsx': 'useState · jsx-onPage · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/Pager.tsx · importa cliente: components/ui/viewport-dedup.tsx.',
  'components/deals/DealsList.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/discover/DiscoverBlockBoundary.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/discover/MoverName.tsx': 'importa cliente: components/ui/experience-mode.tsx.',
  'components/ErrorBoundary.tsx': 'jsx-onReset · jsx-onClick · browser:window · jsx-spread · importa cliente: lib/i18n/client.tsx.',
  'components/errors/ClientErrorListeners.tsx': 'useEffect · browser:window.',
  'components/errors/RouteErrorView.tsx': 'useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/export/ExportView.tsx': 'useSyncExternalStore · useState · useRef · useEffect · jsx-onValueChange · jsx-onClick · importa cliente: components/ui/label.tsx · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/export/MonthlyReportCard.tsx': 'useState · browser:document · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/export/ObsidianVaultCard.tsx': 'useState · browser:document · jsx-onClick · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/forms/AccessRequestForm.tsx': 'useState · useRef · useEffect · browser:document · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/forms/CountrySelectCommand.tsx': 'jsx-onSelect · importa cliente: components/ui/command.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/forms/CountrySelectField.tsx': 'next-dynamic · useState · jsx-onOpenChange · jsx-onPointerDown · jsx-onFocus · jsx-onSelect · jsx-onChange · libreria cliente: react-hook-form · libreria cliente: react-select-country-list · importa cliente: components/ui/popover.tsx · importa cliente: components/ui/label.tsx · importa cliente: components/forms/CountrySelectCommand.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/forms/FileUploadInput.tsx': 'useRef · useState · useEffect · jsx-spread · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/forms/FileUploadInputLazy.tsx': 'next-dynamic · importa cliente: lib/i18n/client.tsx · importa cliente: components/forms/FileUploadInput.tsx.',
  'components/forms/FooterLink.tsx': 'importa cliente: components/auth/AuthNavigationLocale.tsx.',
  'components/forms/InputField.tsx': 'useState · jsx-spread · jsx-onClick · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/forms/MutationForm.tsx': 'useRef · useState · jsx-spread · importa cliente: lib/i18n/client.tsx.',
  'components/forms/SelectField.tsx': 'jsx-onValueChange · libreria cliente: react-hook-form · importa cliente: components/ui/label.tsx · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/forms/SignInForm.tsx': 'useRouter · useState · browser:document · jsx-onBack · jsx-onSubmit · jsx-onClick · libreria cliente: react-hook-form · importa cliente: components/forms/InputField.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/auth/AccountStatusNotice.tsx · importa cliente: components/auth/SocialSignInButtons.tsx.',
  'components/forms/SignUpForm.tsx': 'useRouter · browser:document · browser:HTMLElement · browser:window · jsx-onSubmit · jsx-spread · libreria cliente: react-hook-form · importa cliente: components/forms/InputField.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/forms/CountrySelectField.tsx · importa cliente: components/forms/AccessRequestForm.tsx · importa cliente: components/auth/AccountStatusNotice.tsx · importa cliente: components/auth/SocialSignInButtons.tsx.',
  'components/GlossaryTerm.tsx': 'importa cliente: components/ui/tooltip.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/GuidedTour.tsx': 'browser:window · useRouter · usePathname · useSearchParams · useState · useRef · useEffect · browser:document · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/GuidedTourGate.tsx': 'dynamic-ssr-false · usePathname · useState · useEffect · browser:window · importa cliente: components/GuidedTour.tsx.',
  'components/help/HelpTabs.tsx': 'useState · useRef · useEffect · browser:window · browser:requestAnimationFrame · browser:document · browser:cancelAnimationFrame · jsx-onClick · jsx-onChange · jsx-onValueChange · importa cliente: components/ui/tabs.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/support/FeedbackForm.tsx.',
  'components/historical-stress/HistoricalStressView.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/home/HomeThesisWatch.tsx': 'useEffect consulta la cronología con cancelación al desmontar y useState refleja su alcance.',
  'components/home/home-section-states.tsx': 'jsx-onClick · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/home/HomeOpportunitiesSection.tsx': 'useState · jsx-onRetry · jsx-onClick · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/home/home-section-states.tsx.',
  'components/HomeAttention.tsx': 'useState · useEffect · jsx-onClick · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/insider/InsiderFeed.tsx': 'useRouter · useState · jsx-onClick · jsx-onPage · importa cliente: components/research/Pager.tsx · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/insider/InsiderOperationsView.tsx': 'useRouter · jsx-onClick · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/insider/PagedInsiderCompanies.tsx.',
  'components/insider/InsiderSignalsView.tsx': 'useRouter · useState · jsx-onSubmit · jsx-onValueChange · jsx-onSelect · jsx-onPageChange · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/sections/ResearchRetryButton.tsx · importa cliente: components/ui/pagination.tsx · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: components/data/RecordViews.tsx.',
  'components/insider/PagedInsiderCompanies.tsx': 'useState · jsx-onPage · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/Pager.tsx · importa cliente: components/insider/InsiderOperationsView.tsx.',
  'components/knowledge-graph/KnowledgeGraphCanvas.tsx': 'useRouter · usePathname · useSearchParams · useState · useRef · browser:window · browser:navigator · useEffect · browser:ResizeObserver · browser:new ResizeObserver · jsx-onClick · jsx-onKeyDown · jsx-onPointerCancel · jsx-onPointerDown · jsx-onPointerLeave · jsx-onPointerMove · jsx-onPointerUp · jsx-onPointerEnter · jsx-onChange · importa cliente: components/ui/overflow-scroll-region.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/knowledge/DeleteCollectionButton.tsx': 'jsx-onDelete · importa cliente: lib/i18n/client.tsx · importa cliente: components/knowledge/DeleteKnowledgeButton.tsx.',
  'components/knowledge/DeleteDocumentButton.tsx': 'jsx-onDelete · importa cliente: lib/i18n/client.tsx · importa cliente: components/knowledge/DeleteKnowledgeButton.tsx.',
  'components/knowledge/DeleteKnowledgeButton.tsx': 'useState · jsx-onClick · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/knowledge/ExtractionRefresh.tsx': 'useRouter · useEffect · browser:window · browser:document.',
  'components/knowledge/KnowledgeCachedView.tsx': 'useState · useEffect · importa cliente: components/PrivateViewCacheScope.tsx · importa cliente: components/ui/stale-data-banner.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/knowledge/KnowledgeCacheWriter.tsx': 'useEffect · importa cliente: components/PrivateViewCacheScope.tsx.',
  'components/knowledge/KnowledgeHubTabs.tsx': 'usePathname · importa cliente: lib/i18n/client.tsx.',
  'components/knowledge/KnowledgeTabLink.tsx': 'onKeyDown activa el enlace con Espacio sin perder URL ni semántica del enlace.',
  'components/knowledge/LibraryIndexBackfillButton.tsx': 'useRouter · useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/knowledge/ShareThesisForm.tsx': 'useState · jsx-onChange · importa cliente: components/forms/MutationForm.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/landing/LandingGlass.tsx': 'useState · useEffect · browser:navigator · browser:window · jsx-spread · importa cliente: components/liquid-glass/glass-button.tsx · importa cliente: components/liquid-glass/glass-card.tsx · importa cliente: components/liquid-glass/glass-badge.tsx.',
  'components/landing/PublicReadingPrefs.tsx': 'useState, preferencia de lectura en contexto y actualización explícita de cookie y atributo del documento.',
  'components/layout/PublicLanguageSwitcher.tsx': 'usePathname · useRouter · browser:document · jsx-onClick.',
  'components/landing/LandingMockup.tsx': 'useState · useEffect · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/landing/MetodologiaToc.tsx': 'useState · useRef · jsx-onKeyDown · jsx-onClick.',
  'components/layout/BottomNav.tsx': 'usePathname · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/layout/Breadcrumbs.tsx': 'usePathname · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/layout/HeaderAlertsLink.tsx': 'usePathname · useState · useRef · browser:window · useEffect · browser:document · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/layout/LocaleBoundaryLink.tsx': 'usePathname · importa cliente: lib/i18n/client.tsx.',
  'components/layout/HubChildren.tsx': 'importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/layout/IntentLink.tsx': 'useState · jsx-spread · jsx-onPointerEnter · jsx-onFocus.',
  'components/layout/LinkPendingIndicator.tsx': 'useLinkStatus · importa cliente: lib/i18n/client.tsx.',
  'components/layout/PublicShell.tsx': 'usePathname · importa cliente: components/layout/BottomNav.tsx.',
  'components/layout/ScrollPreserver.tsx': 'browser:window · browser:document · usePathname · useSearchParams · useRef · useEffect · browser:requestAnimationFrame · browser:cancelAnimationFrame · browser:HTMLElement.',
  'components/layout/Sidebar.tsx': 'browser:window · usePathname · useSearchParams · useState · useSyncExternalStore · browser:document · useEffect · browser:HTMLElement · jsx-onClick · jsx-onToggle · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/liquid-glass/controls/Checkbox.tsx': 'useRef · jsx-onCheckedChange · jsx-onPointerDown · jsx-onPointerUp · jsx-onPointerLeave · jsx-onPointerCancel · importa cliente: components/liquid-glass/controls/glass/useGlassCanvas.ts · importa cliente: components/liquid-glass/controls/shared.ts.',
  'components/liquid-glass/controls/glass/useGlassCanvas.ts': 'useRef · useLayoutEffect · useEffect.',
  'components/liquid-glass/controls/RangeSlider.tsx': 'useRef · jsx-onValueChange · jsx-onPointerDown · jsx-onPointerMove · jsx-onPointerUp · jsx-onPointerCancel · importa cliente: components/liquid-glass/controls/glass/useGlassCanvas.ts · importa cliente: components/liquid-glass/controls/Icon.tsx · importa cliente: components/liquid-glass/controls/shared.ts.',
  'components/liquid-glass/controls/shared.ts': 'useState · useEffect · browser:HTMLElement · useRef · browser:new ResizeObserver · browser:ResizeObserver.',
  'components/liquid-glass/controls/Switch.tsx': 'useRef · jsx-onCheckedChange · jsx-onPointerDown · jsx-onPointerMove · jsx-onPointerUp · jsx-onPointerCancel · importa cliente: components/liquid-glass/controls/glass/useGlassCanvas.ts · importa cliente: components/liquid-glass/controls/shared.ts.',
  'components/liquid-glass/glass-accordion.tsx': 'createContext · browser:requestAnimationFrame · browser:cancelAnimationFrame · browser:HTMLElement · browser:window · browser:document · useRef · useLayoutEffect · useState · useEffect · jsx-onKeyDown · jsx-spread · useContext · jsx-onClick · importa cliente: components/liquid-glass/glass-button.tsx · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-action-button.tsx': 'jsx-spread · useState · useRef · useEffect · browser:new ResizeObserver · browser:ResizeObserver · jsx-onClick · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-badge.tsx': 'useRef · useEffect · browser:document · browser:getComputedStyle · browser:new IntersectionObserver · browser:IntersectionObserver · browser:new ResizeObserver · browser:ResizeObserver · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-button-group.tsx': 'createContext · useContext · jsx-spread · useState · useRef · useEffect · browser:window · importa cliente: components/liquid-glass/glass-layer.tsx · importa cliente: components/liquid-glass/glass-popup.tsx.',
  'components/liquid-glass/glass-button.tsx': 'jsx-spread · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-card.tsx': 'jsx-spread · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-date-reel.tsx': 'browser:document · browser:HTMLElement · browser:window · browser:requestAnimationFrame · browser:cancelAnimationFrame · useSyncExternalStore · browser:navigator · useState · useRef · useLayoutEffect · useEffect · browser:new IntersectionObserver · browser:IntersectionObserver · jsx-spread · jsx-onPointerDown · jsx-onPointerMove · jsx-onPointerUp · jsx-onPointerCancel · jsx-onKeyDownCapture · jsx-onBlur.',
  'components/liquid-glass/glass-dialog.tsx': 'createContext · jsx-spread · useContext · jsx-onKeyDown · importa cliente: components/liquid-glass/glass-button.tsx · importa cliente: components/liquid-glass/glass-card.tsx · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-dropdown-menu.tsx': 'createContext · jsx-spread · useContext · importa cliente: components/liquid-glass/glass-popup.tsx.',
  'components/liquid-glass/glass-input.tsx': 'browser:matchMedia · browser:document · useState · useRef · useEffect · browser:HTMLElement · jsx-onValueChange · jsx-spread · jsx-onClick · useLayoutEffect · jsx-onGone · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-layer.tsx': 'browser:window · useSyncExternalStore · useState · useRef · useLayoutEffect · browser:getComputedStyle · browser:new ResizeObserver · browser:ResizeObserver · useEffect · browser:document · browser:HTMLElement · browser:new IntersectionObserver · browser:IntersectionObserver.',
  'components/liquid-glass/glass-lens.tsx': 'browser:getComputedStyle · browser:HTMLElement · browser:document · useRef · useEffect · browser:window · browser:new IntersectionObserver · browser:IntersectionObserver · browser:new ResizeObserver · browser:ResizeObserver · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-menu.tsx': 'jsx-spread · useContext · importa cliente: components/liquid-glass/glass-card.tsx · importa cliente: components/liquid-glass/glass-popup.tsx.',
  'components/liquid-glass/glass-popover.tsx': 'jsx-spread · useContext · importa cliente: components/liquid-glass/glass-popup.tsx.',
  'components/liquid-glass/glass-popup.tsx': 'browser:window · browser:document · browser:HTMLElement · browser:getComputedStyle · browser:new IntersectionObserver · browser:IntersectionObserver · browser:new ResizeObserver · browser:ResizeObserver · createContext · useRef · useEffect · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-search.tsx': 'jsx-spread · useState · useRef · useLayoutEffect · useEffect · browser:HTMLElement · browser:new ResizeObserver · browser:ResizeObserver · browser:matchMedia · browser:requestAnimationFrame · browser:cancelAnimationFrame · jsx-onQueryChange · jsx-onAction · jsx-onFocus · jsx-onBlur · jsx-onPointerEnter · jsx-onPointerLeave · jsx-onPointerDown · jsx-onClick · jsx-onKeyDown · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-select.tsx': 'jsx-spread · jsx-onValueChange · importa cliente: components/liquid-glass/glass-popup.tsx.',
  'components/liquid-glass/glass-slide-to-confirm.tsx': 'jsx-spread · useState · useRef · useLayoutEffect · useEffect · browser:HTMLElement · browser:window · browser:document · browser:getComputedStyle · browser:requestAnimationFrame · browser:new IntersectionObserver · browser:IntersectionObserver · browser:new ResizeObserver · browser:ResizeObserver · browser:cancelAnimationFrame · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/liquid-glass/glass-tabs.tsx': 'jsx-onValueChange · importa cliente: components/liquid-glass/glass-lens.tsx.',
  'components/liquid-glass/glass-toast.tsx': 'browser:HTMLElement · createContext · useRef · useEffect · useState · browser:window · jsx-onPointerDown · jsx-onClick · jsx-onFocus · jsx-spread · jsx-onLess · jsx-onClear · useContext · useLayoutEffect · browser:document · jsx-onPointerEnter · jsx-onPointerLeave · jsx-onBlur · browser:requestAnimationFrame · browser:cancelAnimationFrame · importa cliente: components/liquid-glass/glass-button.tsx · importa cliente: components/liquid-glass/glass-layer.tsx.',
  'components/LoadingState.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/markets/LiveMarketsPanel.tsx': 'useState · useRef · useEffect · browser:window · browser:document · jsx-onClick · jsx-onChange · jsx-onValueChange · importa cliente: components/ui/info-tip.tsx · importa cliente: components/ui/experience-mode.tsx · importa cliente: components/ui/tabs.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/markets/ResumenIA.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/MobileNav.tsx': 'next-dynamic · useState · useRef · usePathname · useEffect · jsx-onClick · jsx-onPointerDown · jsx-onFocus · jsx-onClose · importa cliente: lib/i18n/client.tsx · importa cliente: components/MobileNavDrawer.tsx.',
  'components/MobileNavDrawer.tsx': 'useRef · useState · jsx-onClick · browser:HTMLElement · browser:document · importa cliente: components/NavItems.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/NavItems.tsx': 'usePathname · useSearchParams · useState · jsx-onToggle · jsx-onClick · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/onboarding/FirstRunGuide.tsx': 'importa cliente: components/settings/ExperienceModeForm.tsx · importa cliente: components/settings/UsernameForm.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/OnlineBanner.tsx': 'jsx-spread · importa cliente: hooks/useOnlineStatus.ts · importa cliente: lib/i18n/client.tsx.',
  'components/paper-trading/AccountSummary.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/paper-trading/EquityCurveCard.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/paper-trading/FxTicket.tsx': 'useRouter · useRef · useState · browser:document · jsx-onSubmit · jsx-onClick · jsx-spread · jsx-onChange · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/paper-trading/LedgerTable.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/paper-trading/ManualDemoPanel.tsx': 'next-dynamic · jsx-onClick · useRouter · useSearchParams · useState · browser:window · useTransition · useRef · useEffect · browser:document · jsx-onValueChange · jsx-onPointerEnter · jsx-onFocus · jsx-onConfirmation · jsx-onRefresh · jsx-onPageChange · importa cliente: components/ui/pagination.tsx · importa cliente: components/ui/panel.tsx · importa cliente: components/ui/tabs.tsx · importa cliente: components/paper-trading/AccountSummary.tsx · importa cliente: components/paper-trading/OrderTicket.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/paper-trading/FxTicket.tsx · importa cliente: components/paper-trading/SplitTicket.tsx · importa cliente: components/paper-trading/PositionsTable.tsx · importa cliente: components/paper-trading/LedgerTable.tsx.',
  'components/paper-trading/OrderTicket.tsx': 'useRouter · useRef · useState · browser:document · jsx-onSubmit · jsx-onClick · jsx-onValueChange · jsx-onSelect · jsx-spread · jsx-onChange · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/paper-trading/PositionsTable.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/paper-trading/SplitTicket.tsx': 'useRouter · useRef · useState · browser:document · jsx-onSubmit · jsx-spread · jsx-onChange · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/PersonalizedOverview.tsx': 'dynamic-ssr-false · useState · browser:window · jsx-onClick · useEffect · jsx-onChange · jsx-spread · useRef · jsx-onRetry · jsx-onRetryFailedReads · jsx-onApply · importa cliente: components/layout/IntentLink.tsx · importa cliente: components/portfolio/HoldingSignals.tsx · importa cliente: components/portfolio/PortfolioBeginnerRamp.tsx · importa cliente: components/ui/experience-mode.tsx · importa cliente: components/research/ExternalNewsHeadline.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/settings/ExperienceModeForm.tsx · importa cliente: lib/home/use-home-sections.ts · importa cliente: components/ui/info-tip.tsx · importa cliente: components/common/PriceProvenanceLine.tsx · importa cliente: components/home/home-section-states.tsx · importa cliente: components/HomeAttention.tsx · importa cliente: components/home/HomeOpportunitiesSection.tsx.',
  'components/plan/ContributionSplitCard.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/plan/DeleteContributionButton.tsx': 'useRouter · useState · jsx-onClick · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/plan/ObjetivosFireCard.tsx': 'jsx-onChange · useState · importa cliente: lib/i18n/client.tsx.',
  'components/plan/PersonalFinanceView.tsx': 'useState y useTransition controlan el periodo y las mutaciones de gastos desde una página servidor.',
  'components/plan/PlanCachedView.tsx': 'useState · useEffect · importa cliente: components/PrivateViewCacheScope.tsx · importa cliente: components/plan/PlanView.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/plan/PlanContributionButton.tsx': 'createContext · useContext · next-dynamic · useState · jsx-onPointerEnter · jsx-onFocus · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/plan/PlanContributionDialog.tsx.',
  'components/plan/PlanContributionDialog.tsx': 'useRouter · useState · browser:document · jsx-onOpenChange · jsx-onSubmit · jsx-onChange · jsx-onClick · importa cliente: components/ui/dialog.tsx · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/plan/PlanPortfolioCrossLinks.tsx': 'useT lee el locale cliente; Plan monta el enlace a Cartera desde una página servidor.',
  'components/plan/PlanSetupButton.tsx': 'createContext · useContext · next-dynamic · useState · jsx-onSaved · jsx-onPointerEnter · jsx-onFocus · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/plan/PlanSetupDialog.tsx.',
  'components/plan/PlanSetupDialog.tsx': 'useRouter · useState · browser:document · jsx-onOpenChange · jsx-onSubmit · jsx-spread · jsx-onChange · jsx-onValueChange · jsx-onSelect · jsx-onClick · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: components/ui/dialog.tsx · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/plan/PlanView.tsx': 'useEffect · importa cliente: components/PrivateViewCacheScope.tsx · importa cliente: components/data/RecordViews.tsx · importa cliente: components/plan/PlanSetupButton.tsx · importa cliente: components/plan/ContributionSplitCard.tsx · importa cliente: components/plan/PlanContributionButton.tsx · importa cliente: components/plan/DeleteContributionButton.tsx · importa cliente: components/ui/stale-data-banner.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/AddTransactionButton.tsx': 'next-dynamic · useState · jsx-onOpenChange · jsx-onPointerDown · jsx-onFocus · jsx-onClose · importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/portfolio/AddTransactionDialog.tsx.',
  'components/portfolio/AddTransactionDialog.tsx': 'useEffect · useRouter · useState · useRef · browser:HTMLElement · jsx-onSubmit · jsx-onValueChange · jsx-onSelect · jsx-onClick · jsx-onPatch · jsx-onCurrencyChange · jsx-onCancel · importa cliente: components/ui/dialog.tsx · importa cliente: components/ui/label.tsx · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: components/portfolio/TransactionFormFields.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/AutoSyncDividends.tsx': 'useRouter · useState · useEffect · browser:sessionStorage · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/CashBalanceDialog.tsx': 'useRouter · useState · useRef · useEffect · jsx-onOpenChange · jsx-onSubmit · jsx-onChange · jsx-onClick · importa cliente: components/ui/dialog.tsx · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/CashBalanceDialogContent.tsx': 'useState · useEffect · useRef · useRouter · jsx-onSubmit · jsx-onChange · jsx-onClick.',
  'components/portfolio/EditTransactionButton.tsx': 'next-dynamic · jsx-onOpenChange · jsx-onPointerDown · jsx-onFocus · importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/portfolio/EditTransactionDialog.tsx.',
  'components/portfolio/EditTransactionDialog.tsx': 'useRouter · useState · useRef · useEffect · browser:HTMLElement · jsx-onOpenAutoFocus · jsx-onSubmit · jsx-onValueChange · jsx-onSelect · jsx-onPatch · jsx-onCancel · importa cliente: components/ui/label.tsx · importa cliente: components/ui/dialog.tsx · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: components/portfolio/TransactionFormFields.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/ExportActivitiesButton.tsx': 'useState · jsx-onClick · libreria cliente: sonner · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/HoldingSignals.tsx': 'useState · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/ImportBrokerButton.tsx': 'useRouter · useState · useRef · jsx-onOpenChange · jsx-onChange · jsx-onClick · importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/ImportBrokerDialogContent.tsx': 'useState · useRef · useRouter · jsx-onClick · jsx-onChange.',
  'components/portfolio/ImportCapturePanel.tsx': 'useRouter · useState · useRef · useEffect · browser:requestAnimationFrame · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/ImportIBKRButton.tsx': 'useState · useRef · useRouter · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/ImportImageButton.tsx': 'useState · useRef · useRouter · browser:new FileReader · browser:FileReader · jsx-onOpenChange · jsx-onClick · jsx-onImported · jsx-onChange · importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/portfolio/ImportCapturePanel.tsx.',
  'components/portfolio/ImportImageDialogContent.tsx': 'useState · useRef · useRouter · jsx-onClick · jsx-onChange.',
  'components/portfolio/LaboratorioP13.tsx': 'useState · jsx-onBlur · jsx-onChange · jsx-onClick · jsx-onSubmit · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/ManualNetWorthPanel.tsx': 'useState · useEffect · jsx-onClick · jsx-onClose · jsx-onSaved · jsx-onOpenChange · jsx-onSubmit · jsx-onChange · importa cliente: components/ui/dialog.tsx · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioAllocation.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioAtAGlance.tsx': 'importa cliente: lib/i18n/client.tsx · importa cliente: components/portfolio/PortfolioDataNotice.tsx · importa cliente: components/portfolio/PortfolioBeginnerRamp.tsx.',
  'components/portfolio/PortfolioBeginnerRamp.tsx': 'importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/portfolio/PortfolioDailyDecision.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioDataNotice.tsx': 'importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/info-tip.tsx.',
  'components/portfolio/PortfolioHoldings.tsx': 'jsx-onClick · useRouter · useState · jsx-onChange · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/calendar/CompanyLogo.tsx · importa cliente: components/GlossaryTerm.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/info-tip.tsx · importa cliente: components/common/ExtendedHoursLine.tsx · importa cliente: components/common/PriceProvenanceLine.tsx · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: components/common/AnalystTargetLine.tsx · importa cliente: components/portfolio/HoldingSignals.tsx · importa cliente: components/portfolio/ImportIBKRButton.tsx · importa cliente: components/portfolio/ImportImageButton.tsx · importa cliente: components/portfolio/ImportBrokerButton.tsx · importa cliente: components/portfolio/ExportActivitiesButton.tsx · importa cliente: components/ui/ExportCsvButton.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/portfolio/PortfolioMoves.tsx': 'importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioNavChart.tsx': 'useState · jsx-onClick · browser:ResizeObserver · libreria cliente: recharts · importa cliente: lib/i18n/client.tsx · importa cliente: hooks/useReducedMotion.ts.',
  'components/portfolio/PortfolioReportButton.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioScores.tsx': 'importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioSummary.tsx': 'importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioTabs.tsx': 'dynamic-ssr-false · next-dynamic · jsx-onClick · useSearchParams · usePathname · useState · browser:window · jsx-onValueChange · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/tabs.tsx · importa cliente: components/portfolio/PortfolioDataNotice.tsx · importa cliente: components/portfolio/PortfolioSummary.tsx · importa cliente: components/portfolio/PortfolioAtAGlance.tsx · importa cliente: components/portfolio/PortfolioDailyDecision.tsx · importa cliente: components/ui/info-tip.tsx · importa cliente: components/portfolio/AddTransactionButton.tsx · importa cliente: components/portfolio/CashBalanceDialog.tsx · importa cliente: components/ui/lazy-mount.tsx · importa cliente: components/ui/degraded-state.tsx · importa cliente: components/portfolio/PortfolioAllocation.tsx · importa cliente: components/ui/experience-mode.tsx · importa cliente: components/portfolio/PortfolioNavChart.tsx · importa cliente: components/portfolio/PortfolioTearsheet.tsx · importa cliente: components/portfolio/RefreshPortfolioButton.tsx · importa cliente: components/portfolio/PortfolioReportButton.tsx · importa cliente: components/portfolio/PortfolioHoldings.tsx · importa cliente: components/portfolio/PortfolioHistory.tsx · importa cliente: components/portfolio/PortfolioScores.tsx · importa cliente: components/portfolio/SavingsProjection.tsx · importa cliente: components/portfolio/PortfolioMoves.tsx · importa cliente: components/portfolio/PortfolioWealth.tsx · importa cliente: components/portfolio/ManualNetWorthPanel.tsx.',
  'components/portfolio/PortfolioValuationSummaryGrid.tsx': 'dynamic-ssr-false · next-dynamic · importa cliente: components/ui/lazy-mount.tsx · importa cliente: components/research/ValuationSummaryGrid.tsx.',
  'components/portfolio/PortfolioTearsheet.tsx': 'importa cliente: lib/i18n/client.tsx · importa cliente: components/portfolio/TwrRebuildSection.tsx · importa cliente: components/ui/info-tip.tsx.',
  'components/portfolio/PortfolioHistory.tsx': 'jsx-onClick · useRouter · useState · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/calendar/CompanyLogo.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: components/ui/info-tip.tsx · importa cliente: components/portfolio/ImportIBKRButton.tsx · importa cliente: components/portfolio/AddTransactionButton.tsx.',
  'components/portfolio/PortfolioValueBreakdown.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/PortfolioWealth.tsx': 'useState · useTransition · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/RefreshPortfolioButton.tsx': 'useState · useRouter · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/SavingsProjection.tsx': 'useState · useRef · useEffect · browser:document · jsx-onSubmit · jsx-spread · jsx-onChange · jsx-onClick · jsx-onToggle · jsx-onSaved · importa cliente: components/plan/PlanSetupButton.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/SyncDividendsButton.tsx': 'useState · useRouter · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/TransactionFormFields.tsx': 'useEffect · browser:document · jsx-onValueChange · jsx-spread · jsx-onChange · jsx-onClick · importa cliente: components/ui/label.tsx · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/portfolio/TwrRebuildSection.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/info-tip.tsx.',
  'components/portfolio/WhatIfScenarioPanel.tsx': 'useState · jsx-onChange · jsx-spread · jsx-onClick · importa cliente: components/ui/panel.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/portfolio/WhatIfSimulator.tsx.',
  'components/portfolio/WhatIfSimulator.tsx': 'useState · jsx-onChange · jsx-spread · jsx-onClick · importa cliente: components/ui/panel.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/PrivateViewCacheScope.tsx': 'createContext · useContext · useState · useRef · useEffect · browser:window.',
  'components/proPicks/DcaBacktestPanel.tsx': 'useState · useRef · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/info-tip.tsx.',
  'components/proPicks/DeepValueView.tsx': 'useState · useRef · useEffect · jsx-onClick · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/EnhancedProPicksContent.tsx': 'useState · useRef · jsx-onFiltersChange · jsx-onApply · jsx-onClick · libreria cliente: sonner · importa cliente: components/ui/info-tip.tsx · importa cliente: components/proPicks/EnhancedProPicksFilters.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/EnhancedProPicksFilters.tsx': 'useState · jsx-onClick · jsx-onValueChange · importa cliente: components/ui/label.tsx · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/GemsView.tsx': 'useState · useRef · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/MonthlyRebalanceView.tsx': 'useState · useRef · browser:document · jsx-onChange · jsx-onClick · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/ProPicksTabs.tsx': 'next-dynamic · browser:document · useState · useRef · browser:window · useEffect · jsx-onValueChange · jsx-onClick · jsx-onRunUpdated · jsx-onStrategyChange · jsx-onRequestState · importa cliente: components/ui/info-tip.tsx · importa cliente: components/ui/tabs.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/proPicks/EnhancedProPicksContent.tsx · importa cliente: components/proPicks/DcaBacktestPanel.tsx · importa cliente: components/proPicks/RadarGlobalView.tsx · importa cliente: components/proPicks/RadarDcaView.tsx · importa cliente: components/proPicks/GemsView.tsx · importa cliente: components/proPicks/DeepValueView.tsx · importa cliente: components/proPicks/MonthlyRebalanceView.tsx · importa cliente: components/proPicks/StrategyFactsheet.tsx · importa cliente: components/proPicks/TrackRecordView.tsx · importa cliente: components/proPicks/TrackRecordNotice.tsx · importa cliente: components/proPicks/StrategySelector.tsx · importa cliente: components/proPicks/WalkForwardResults.tsx.',
  'components/proPicks/RadarDcaView.tsx': 'jsx-onClick · browser:window · useSearchParams · useState · useRef · browser:HTMLElement · useEffect · browser:document · jsx-onChange · importa cliente: components/ui/info-tip.tsx · importa cliente: components/ui/experience-mode.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/RadarGlobalView.tsx': 'useState · useRef · jsx-onClick · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/StrategyFactsheet.tsx': 'importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/StrategySelector.tsx': 'useRouter · jsx-onValueChange · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/TrackRecordNotice.tsx': 'useState · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/TrackRecordView.tsx': 'useState · useRef · useEffect · jsx-onClick · jsx-onChange · importa cliente: components/ui/info-tip.tsx · importa cliente: components/ui/overflow-scroll-region.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/proPicks/WalkForwardResults.tsx': 'importa cliente: components/ui/methodology-disclosure.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/ExportCsvButton.tsx.',
  'components/PublicMobileNav.tsx': 'useState · usePathname · useEffect · useRef · jsx-onClick · browser:HTMLElement · browser:document · importa cliente: lib/i18n/client.tsx.',
  'components/pwa/InstallApp.tsx': 'useState · useRef · useEffect · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/pwa/InstallPromptBanner.tsx': 'browser:window · usePathname · useState · useRef · browser:HTMLElement · useEffect · browser:ResizeObserver · useLayoutEffect · browser:document · browser:cancelAnimationFrame · browser:requestAnimationFrame · browser:new ResizeObserver · jsx-onFocus · jsx-onBlur · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/pwa/ServiceWorkerRegister.tsx': 'useEffect · browser:navigator · browser:document · importa cliente: lib/i18n/client.tsx.',
  'components/research/AnalystHistoryView.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/AnalystTargetsView.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/AssistantRedirect.tsx': 'useRouter · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/research/BlockDataActions.tsx': 'useState · useRef · useEffect · browser:navigator · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/BrainAskForm.tsx': 'useState · jsx-onSubmit · jsx-onChange.',
  'components/research/ChangesFeed.tsx': 'useState · jsx-onClick · jsx-onToggle · useRef · useEffect · browser:window · jsx-onPage · importa cliente: components/ui/panel.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/Pager.tsx.',
  'components/research/ChangesSinceVisit.tsx': 'useState · useEffect · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ChartLoadRecovery.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ChatIntentLinks.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/CommunityCommentReport.tsx': 'useState · useEffect · useRef · jsx-onClick · jsx-onChange · jsx-onSubmit · importa cliente: lib/i18n/client.tsx.',
  'components/research/CommunityCommentReview.tsx': 'useState · useEffect · useRef · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/CommunityHubJump.tsx': 'useRouter · useRef · useState · jsx-onSubmit · jsx-onEnterWithoutResults · jsx-onSelect · jsx-onValueChange · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/CommunityThesisCorrectionsForm.tsx': 'useState · importa cliente: lib/i18n/client.tsx.',
  'components/research/CommunityThesisVisibilityFields.tsx': 'useState · useEffect · useRef · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/research/CompanyActionsMenu.tsx': 'useState · jsx-onOpenChange · jsx-onClick · importa cliente: components/research/GuideBrainButton.tsx · importa cliente: components/research/DecisionJournalEntryLink.tsx · importa cliente: components/ui/popover.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/CompanyForum.tsx': 'useState · useRef · useEffect · jsx-onClick · jsx-onSaved · jsx-onSubmit · jsx-onChange · browser:document · importa cliente: lib/i18n/client.tsx · importa cliente: components/settings/UsernameForm.tsx · importa cliente: components/research/InvestorProfilePanel.tsx.',
  'components/research/CompanyHeaderQuote.tsx': 'useRef · useState · useEffect · browser:document · browser:window · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/CompanyTechnicalWorkspace.tsx · importa cliente: components/common/PriceProvenanceLine.tsx.',
  'components/research/CompanyNavigationScroll.tsx': 'useRef · useEffect · browser:HTMLElement.',
  'components/research/CompanyNavigationTabs.tsx': 'useRef · useState · useEffect · browser:IntersectionObserver · browser:new IntersectionObserver · browser:window · jsx-onNavigate · importa cliente: components/layout/LinkPendingIndicator.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/CompanyNovelties.tsx': 'useState · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/research/CompanyTechnicalChart.tsx': 'useState · useEffect · jsx-onClick · jsx-onSelectDay · jsx-onToggleKind · jsx-onToggleMarkers · jsx-onFocus · useRef · browser:new ResizeObserver · browser:ResizeObserver · browser:window · jsx-onKeyDown · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/mobile-collapse.tsx · importa cliente: components/ui/experience-mode.tsx · importa cliente: components/research/TechnicalSignalsCard.tsx · importa cliente: components/research/ChartLoadRecovery.tsx.',
  'components/research/CompanyTechnicalWorkspace.tsx': 'useState · useEffect · jsx-spread · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/ChartLoadRecovery.tsx.',
  'components/research/DcaPreparingRefresh.tsx': 'useRouter · useEffect.',
  'components/research/DecisionJournalEntryLink.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/DeferredAnalystPanels.tsx': 'useState · useEffect · importa cliente: components/research/AnalystTargetsView.tsx · importa cliente: components/research/AnalystHistoryView.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/DeleteSotpResultButton.tsx': 'useState · jsx-onClick · jsx-onOpenChange · jsx-onConfirm · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/DocumentsList.tsx': 'useState · jsx-onChange · jsx-onPage · jsx-onClick · importa cliente: components/research/Pager.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/ExpectationsList.tsx': 'useState · jsx-onPage · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/Pager.tsx.',
  'components/research/ExpertTeamRunButton.tsx': 'useRouter · useState · useTransition · useRef · useEffect · jsx-onClick · importa cliente: components/ai/AiAvailabilityNotice.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/ExternalNewsHeadline.tsx': 'useState · useRef · useEffect · browser:new IntersectionObserver · browser:IntersectionObserver · importa cliente: lib/i18n/client.tsx.',
  'components/research/FichaNewsShowMore.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/FichaViewLazy.tsx': 'next-dynamic · importa cliente: components/research/ThesisAudioPlayer.tsx · importa cliente: components/research/ThesisExportMenu.tsx · importa cliente: components/research/TranscriptPdfButton.tsx · importa cliente: components/research/BrainAskForm.tsx · importa cliente: components/research/ChangesFeed.tsx · importa cliente: components/research/ThesisWatchPanel.tsx · importa cliente: components/research/ThesisApproveButton.tsx · importa cliente: components/research/ThesisCommunityCard.tsx · importa cliente: components/research/ThesisSocialPanel.tsx · importa cliente: components/research/ThesisShareButton.tsx.',
  'components/research/FinancialGoalsPanel.tsx': 'useState · useEffect · jsx-onChange · jsx-onClick · jsx-onSubmit · importa cliente: lib/i18n/client.tsx.',
  'components/research/FollowButtonSlot.tsx': 'useState · jsx-onClick · jsx-spread · importa cliente: components/screener/FollowButton.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/FundamentalOverlayChart.tsx': 'useState · useRef · useEffect · browser:document · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/GuideBrainButton.tsx': 'jsx-onClick.',
  'components/research/GuideContextPanel.tsx': 'jsx-onClick · importa cliente: components/ui/panel.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/InferInputsButton.tsx': 'useRouter · useTransition · useState · useRef · useEffect · jsx-onClick · importa cliente: components/ai/AiAvailabilityNotice.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/InvestorProfilePanel.tsx': 'useState · useEffect · jsx-onSubmit · jsx-onChange · jsx-onClick · jsx-onToggle · importa cliente: lib/i18n/client.tsx.',
  'components/research/JournalFilingSelect.tsx': 'useState · useEffect · useRef · jsx-onChange.',
  'components/research/LazyMemoControls.tsx': 'next-dynamic · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/ThesisHumanInputForm.tsx · importa cliente: components/research/ThesisInvalidationRulesForm.tsx · importa cliente: components/research/ThesisArgumentChecks.tsx · importa cliente: components/research/ThesisDebatePanel.tsx.',
  'components/research/LazyValuationSummaryGrid.tsx': 'next-dynamic con ssr:false · importa cliente: components/ui/lazy-mount.tsx.',
  'components/research/LegacyChatRedirect.tsx': 'useRouter · usePathname · useEffect.',
  'components/research/LiveCanonicalPer.tsx': 'useEffect y useState actualizan el PER con cotización y cancelan el reintento al desmontar.',
  'components/research/MarkdownTableRegion.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/research/MoatRankingColumns.tsx': 'browser:window · useSyncExternalStore · useState · jsx-onChange · jsx-onClick.',
  'components/research/NewsHeadline.tsx': 'useState · useRef · useEffect · browser:new IntersectionObserver · browser:IntersectionObserver · importa cliente: lib/i18n/client.tsx.',
  'components/research/NewsSecondOrder.tsx': 'useState · jsx-onClick · jsx-onToggle · importa cliente: components/layout/IntentLink.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/NewsSummary.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/NextStepLink.tsx': 'jsx-onClick · browser:window.',
  'components/research/Pager.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/PublicShareRetry.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/PrintButton.tsx': 'jsx-onClick · browser:window · importa cliente: lib/i18n/client.tsx.',
  'components/research/QuickAlertButton.tsx': 'next-dynamic · useState · useEffect · jsx-onOpenChange · jsx-onPointerDown · jsx-onFocus · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/popover.tsx · importa cliente: components/research/QuickAlertPopoverBody.tsx.',
  'components/research/QuickAlertPopoverBody.tsx': 'useSyncExternalStore · useState · useRef · useEffect · browser:document · jsx-onValueChange · jsx-onChange · jsx-onClick · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/RecommendationsCachedView.tsx': 'useState · useEffect · importa cliente: components/PrivateViewCacheScope.tsx · importa cliente: components/research/RecommendationsRanking.tsx · importa cliente: components/system/BackendOfflineAutoRetry.tsx · importa cliente: components/ui/stale-data-banner.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/RecommendationsCacheWriter.tsx': 'useEffect · importa cliente: components/PrivateViewCacheScope.tsx.',
  'components/research/RecommendationsPendingRetry.tsx': 'useRouter · useState · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/research/RecommendationsRanking.tsx': 'useSearchParams · useRef · useEffect · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ResearchHashScroll.tsx': 'browser:window · usePathname · useSearchParams · useEffect · browser:document · browser:HTMLElement.',
  'components/research/ResearchRateLimited.tsx': 'useRouter · useState · useEffect · jsx-onClick · browser:window · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisNarrativePager.tsx': 'useState y onChange/onClick cambian capítulo y useRef devuelve el scroll al inicio del capítulo cuando queda fuera de vista.',
  'components/research/sections/ResearchRetryButton.tsx': 'useRouter · useTransition · jsx-onClick.',
  'components/research/useThesisMutation.ts': 'useState · useEffect · useRef · importa cliente: lib/i18n/client.tsx.',
  'components/research/ShareCapitalChart.tsx': 'libreria cliente: recharts · importa cliente: lib/i18n/client.tsx.',
  'components/research/ShareCapitalPanel.tsx': 'next-dynamic · jsx-onClick · useState · jsx-onChange · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/panel.tsx · importa cliente: components/research/ShareCapitalChart.tsx.',
  'components/research/SharedListCopyButton.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/SharedListsPanel.tsx': 'jsx-onClick · useState · useEffect · browser:window · jsx-onSubmit · jsx-onChange · browser:navigator · jsx-onRevoke · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/InvestorProfilePanel.tsx.',
  'components/research/SotpAgentsButton.tsx': 'useRouter · useState · useTransition · useRef · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/SotpNoticesAccordion.tsx': 'useState · jsx-onClick.',
  'components/research/TechnicalSignalsCard.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisApproveButton.tsx': 'useRouter · useState · useRef · useLayoutEffect · jsx-onClick · importa cliente: lib/utils/scroll-anchor.ts · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisArgumentChecks.tsx': 'useState · useEffect · jsx-onChange · jsx-onClick · jsx-onSubmit · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisAudioPlayer.tsx': 'jsx-spread · useState · useEffect · jsx-onError · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisCommunityCard.tsx': 'useState · jsx-onClick · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisDebatePanel.tsx': 'jsx-spread · useState · useRef · useLayoutEffect · jsx-onClick · browser:window · importa cliente: components/ai/AiAvailabilityNotice.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisExportMenu.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/dropdown-menu.tsx.',
  'components/research/ThesisGenerateButton.tsx': 'useRouter · useSearchParams · useState · useRef · useEffect · browser:document · browser:window · jsx-onClick · importa cliente: components/ai/AiAvailabilityNotice.tsx · importa cliente: lib/utils/scroll-anchor.ts · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisHumanInputForm.tsx': 'useState · useRef · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisInvalidationRulesForm.tsx': 'useState · useRef · jsx-onClick · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisMarkdownPager.tsx': 'next-dynamic · useState · useRef · jsx-onClick · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisModerationQueue.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisShareButton.tsx': 'useState · useRef · useLayoutEffect · browser:window · browser:navigator · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisSocialInbox.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisSocialPanel.tsx': 'useState · jsx-onClick · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisTrackRecordCard.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/research/ThesisWatchPanel.tsx': 'useState · useEffect · jsx-onClick · importa cliente: components/ui/panel.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/research/TrackRecordCompanyList.tsx': 'useState · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/research/TranscriptPdfButton.tsx': 'useState · browser:document · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/ValuationSummaryGrid.tsx': 'useState · useEffect · jsx-onClick · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/research/BlockDataActions.tsx.',
  'components/research/VersionEvidenceJump.tsx': 'jsx-onClick · browser:document · browser:window.',
  'components/research/WaccRefreshButton.tsx': 'useRouter · useTransition · useState · useRef · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/research/WhatToBelieveView.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/risk/RiskDashboardView.tsx': 'useState · useRef · useLayoutEffect · useEffect · browser:window · browser:document · importa cliente: components/data/RecordViews.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/screener/FollowButton.tsx': 'useState · useRef · useLayoutEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/screener/ScreenerBacktestPanel.tsx': 'useRef · useState · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/screener/ScreenerPricesPending.tsx': 'useState · useEffect · browser:window.',
  'components/screener/ScreenerTabs.tsx': 'usePathname · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/screener/SectorSelect.tsx': 'useRouter · useTransition · jsx-onChange · browser:window · importa cliente: lib/i18n/client.tsx.',
  'components/screeners/FilterFields.tsx': 'useEffect · useState · useRef · jsx-onChange · jsx-onClick · jsx-onInvalid · browser:document · jsx-onOpenChange · jsx-onSelect · libreria cliente: cmdk · importa cliente: components/ui/command.tsx · importa cliente: components/ui/popover.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/screeners/SaveFilterForm.tsx': 'useState · jsx-onClick · importa cliente: components/forms/MutationForm.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/screeners/SubmitButton.tsx': 'useFormStatus · importa cliente: lib/i18n/client.tsx.',
  'components/search/CompareTray.tsx': 'usePathname · useState · useRef · useLayoutEffect · browser:document · browser:ResizeObserver · browser:new ResizeObserver · browser:window · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/search/CompareView.tsx': 'useState · useEffect · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/share/SavedViewsBar.tsx.',
  'components/search/TickerSearchInput.tsx': 'next-dynamic · useState · useRef · browser:window · useEffect · useImperativeHandle · jsx-onBlur · jsx-onFocus · jsx-onChange · jsx-onKeyDown · browser:document · jsx-onOpenChange · jsx-onChoose · importa cliente: components/search/TickerSearchResultsPopover.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/search/TickerSearchResultsPopover.tsx': 'jsx-onOpenChange · jsx-onOpenAutoFocus · jsx-onCloseAutoFocus · jsx-onInteractOutside · jsx-onPointerDown · jsx-onClick · importa cliente: components/ui/popover.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/SearchCommand.tsx': 'next-dynamic · useSyncExternalStore · useRef · browser:HTMLElement · useEffect · browser:document · browser:window · jsx-spread · jsx-onPointerDown · jsx-onFocus · jsx-onNavigate · importa cliente: lib/i18n/client.tsx · importa cliente: components/SearchCommandDialog.tsx.',
  'components/SearchCommandDialog.tsx': 'useRouter · useState · useRef · useEffect · browser:window · jsx-onMouseDown · jsx-onClick · jsx-onSelect · jsx-onMouseEnter · jsx-onOpenChange · jsx-onCloseAutoFocus · jsx-onValueChange · jsx-onKeyDown · importa cliente: components/ui/command.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/security/ChangePassword.tsx': 'useRouter · useState · useEffect · jsx-onSubmit · jsx-onChange · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/security/PrivacySettings.tsx': 'useRouter · useState · useEffect · useRef · jsx-onClick · jsx-onSubmit · jsx-onChange · importa cliente: components/ui/label.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/security/SessionsSettings.tsx': 'useState · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/security/TwoFactorSettings.tsx': 'next-dynamic · useState · useEffect · browser:navigator · jsx-onSubmit · jsx-onClick · libreria cliente: react-hook-form · importa cliente: components/forms/InputField.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/settings/AccessibilityForm.tsx': 'useState · useEffect · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/settings/ApiKeysForm.tsx': 'useState · useEffect · jsx-onClick · browser:navigator · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/settings/AppearancePreview.tsx': 'useId · useState · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/settings/BaseCurrencyForm.tsx': 'useState · useRef · useEffect · jsx-onValueChange · jsx-onClick · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/settings/BrainChatModelForm.tsx': 'useState · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/settings/ConnectionShortcuts.tsx': 'browser:window · useSyncExternalStore · useEffect · browser:document · importa cliente: lib/i18n/client.tsx.',
  'components/settings/DataProvidersForm.tsx': 'useState y useRef conservan borradores, pegado y revisión antes de guardar claves.',
  'components/settings/DcaAlertsForm.tsx': 'useState · useRef · useEffect · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/settings/ExperienceModeForm.tsx': 'browser:document · useRouter · useState · useTransition · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/settings/HomeCustomizeForm.tsx': 'useRef · useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/HorizonForm.tsx': 'useState · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/HubRetry.tsx': 'useRouter · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/IBKRConnectionForm.tsx': 'useState · useEffect · useRef · jsx-onSubmit · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/LanguageForm.tsx': 'useRouter · useTransition · useState · browser:document · jsx-onValueChange · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/settings/LlmSettingsForm.tsx': 'useState · useEffect · jsx-onSubmit · jsx-onValueChange · jsx-onChange · jsx-spread · jsx-onClick · browser:window · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/settings/LlmUsagePanel.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/settings/PrivacyModeForm.tsx': 'useEffect · useState · useSyncExternalStore · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/SectionRetry.tsx': 'useRouter · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/SettingsLegacyHashRedirect.tsx': 'useRouter · useEffect · browser:window.',
  'components/settings/SettingsNav.tsx': 'usePathname · useRef · useState · jsx-onKeyDown · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/SettingsSection.tsx': 'useRef · useEffect · browser:window · browser:document.',
  'components/settings/TaxDeclarantForm.tsx': 'useState · useRef · useEffect · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/settings/TelegramLinkPanel.tsx': 'useState · useRef · browser:HTMLElement · useEffect · browser:navigator · browser:document · jsx-spread · jsx-onClick · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/settings/TextSizeForm.tsx': 'browser:document · useRouter · useState · useTransition · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/settings/UsernameForm.tsx': 'useRouter · useState · useEffect · jsx-onChange · jsx-onKeyDown · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/share/SavedViewsBar.tsx': 'useState · useEffect · browser:window · browser:navigator · browser:document · jsx-onClick · jsx-onChange · jsx-onKeyDown · importa cliente: lib/i18n/client.tsx.',
  'components/strategyLab/StrategyAuditRunButton.tsx': 'useState · browser:window · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/support/FeedbackForm.tsx': 'usePathname · useState · jsx-onSubmit · jsx-onChange · importa cliente: lib/i18n/client.tsx.',
  'components/support/ServiceStatus.tsx': 'useState · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/system/BackendOfflineAutoRetry.tsx': 'createContext · useState · useContext · useEffect · useRouter · importa cliente: lib/i18n/client.tsx.',
  'components/system/SectionLoadError.tsx': 'jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/system/ServiceStatusBanner.tsx': 'jsx-spread · useState · useRef · browser:navigator · browser:document · browser:window · useEffect · jsx-onClick · importa cliente: hooks/useOnlineStatus.ts · importa cliente: lib/i18n/client.tsx.',
  'components/tables/ColumnToggle.tsx': 'browser:window · useState · useEffect · jsx-onChange · jsx-onClick.',
  'components/taxes/FilingSections.tsx': 'useState · useRef · useEffect · browser:navigator · jsx-onClick · jsx-onPreview · jsx-onReset · importa cliente: components/data/RecordViews.tsx · importa cliente: components/taxes/TmePreviewForm.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/info-tip.tsx.',
  'components/taxes/TaxesView.tsx': 'useRouter · useState · browser:window · useSyncExternalStore · jsx-onChange · jsx-onClick · jsx-onValueChange · jsx-onPreview · jsx-onReset · importa cliente: components/ui/tabs.tsx · importa cliente: components/data/RecordViews.tsx · importa cliente: components/taxes/FilingSections.tsx · importa cliente: components/ui/info-tip.tsx · importa cliente: components/ui/experience-mode.tsx · importa cliente: components/portfolio/ImportIBKRButton.tsx · importa cliente: components/taxes/TaxHarvestTab.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/taxes/TaxHarvestTab.tsx': 'useState · useEffect · jsx-onClick · jsx-onForce · importa cliente: components/taxes/TaxHarvestView.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/taxes/TaxHarvestView.tsx': 'jsx-onClick · importa cliente: components/ui/info-tip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/taxes/TmePreviewForm.tsx': 'useState · jsx-onSubmit · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/ui/avatar.tsx': 'jsx-spread · libreria cliente: @radix-ui/react-avatar.',
  'components/ui/command.tsx': 'jsx-spread · jsx-onCloseAutoFocus · libreria cliente: cmdk · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/dialog.tsx.',
  'components/ui/confirm-dialog.tsx': 'jsx-onOpenChange · jsx-onClick · importa cliente: components/ui/dialog.tsx.',
  'components/ui/degraded-state.tsx': 'useRouter · jsx-onClick · useState · useEffect · importa cliente: lib/i18n/client.tsx.',
  'components/ui/dialog.tsx': 'jsx-spread · libreria cliente: @radix-ui/react-dialog · importa cliente: lib/i18n/client.tsx.',
  'components/ui/dropdown-menu.tsx': 'jsx-spread · libreria cliente: @radix-ui/react-dropdown-menu.',
  'components/ui/experience-mode.tsx': 'createContext · useState · useContext · importa cliente: lib/i18n/client.tsx.',
  'components/ui/explained.tsx': 'useState · jsx-onClick.',
  'components/ui/ExportCsvButton.tsx': 'jsx-onClick.',
  'components/ui/info-tip.tsx': 'useState · useRef · jsx-onOpenChange · jsx-onMouseEnter · jsx-onMouseLeave · jsx-onKeyDown · jsx-onClick · jsx-onOpenAutoFocus · jsx-onCloseAutoFocus · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/popover.tsx.',
  'components/ui/inherit-reading-prefs.tsx': 'useEffect y useRef transfieren una vez las preferencias tras registrar la sesión desde el layout servidor.',
  'components/ui/label.tsx': 'jsx-spread · libreria cliente: @radix-ui/react-label.',
  'components/ui/lazy-mount.tsx': 'useRef · useState · useEffect · browser:IntersectionObserver · browser:requestAnimationFrame · browser:cancelAnimationFrame · browser:new IntersectionObserver.',
  'components/ui/lazy-toaster.tsx': 'dynamic-ssr-false · importa cliente: components/ui/sonner.tsx.',
  'components/ui/methodology-disclosure.tsx': 'importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/experience-mode.tsx.',
  'components/ui/mobile-collapse.tsx': 'browser:window · jsx-onClick.',
  'components/ui/name-avatar.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/ui/overflow-scroll-region.tsx': 'useRef · useState · useEffect · browser:new ResizeObserver · browser:ResizeObserver · importa cliente: lib/i18n/client.tsx.',
  'components/ui/pagination.tsx': 'jsx-onClick · jsx-onPageChange · importa cliente: lib/i18n/client.tsx.',
  'components/ui/panel.tsx': 'browser:HTMLElement · browser:window · jsx-spread · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/info-tip.tsx.',
  'components/ui/popover.tsx': 'jsx-spread · libreria cliente: @radix-ui/react-popover.',
  'components/ui/privacy-mode-sync.tsx': 'useEffect.',
  'components/ui/select.tsx': 'jsx-spread · libreria cliente: @radix-ui/react-select.',
  'components/ui/sonner.tsx': 'jsx-spread · libreria cliente: sonner.',
  'components/ui/stale-data-banner.tsx': 'useRouter · jsx-onClick.',
  'components/ui/tabs.tsx': 'jsx-spread · browser:HTMLElement · browser:new ResizeObserver · browser:ResizeObserver · libreria cliente: @radix-ui/react-tabs.',
  'components/ui/text-size-sync.tsx': 'useEffect · browser:document.',
  'components/ui/tooltip.tsx': 'jsx-spread · libreria cliente: @radix-ui/react-tooltip.',
  'components/ui/viewport-dedup.tsx': 'useState · useEffect · browser:window.',
  'components/UserDropdown.tsx': 'next-dynamic · useState · jsx-onPointerEnter · jsx-onFocus · jsx-onClick · jsx-onKeyDown · importa cliente: components/ui/avatar.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/UserDropdownMenu.tsx.',
  'components/UserDropdownMenu.tsx': 'useRouter · useState · useEffect · jsx-onOpenChange · jsx-onClick · jsx-onSelect · importa cliente: components/ui/dropdown-menu.tsx · importa cliente: components/ui/avatar.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/DcaAlertSettingsList.tsx': 'useState · jsx-onClick · importa cliente: components/watchlist/LazyDcaControls.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/DcaEvaluateButton.tsx': 'useRouter · useState · useRef · useEffect · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/DcaHitRatesPopover.tsx': 'useState · useTransition · jsx-onOpenChange · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/popover.tsx.',
  'components/watchlist/DcaLevelBadge.tsx': 'useState · useRef · jsx-onOpenChange · jsx-onPointerDown · jsx-onClick · jsx-onPointerDownOutside · importa cliente: components/ui/tooltip.tsx · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/DcaWatchCardToggle.tsx': 'useState · useTransition · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/LazyDcaControls.tsx': 'next-dynamic · importa cliente: lib/i18n/client.tsx · importa cliente: components/watchlist/DcaEvaluateButton.tsx · importa cliente: components/watchlist/DcaHitRatesPopover.tsx · importa cliente: components/watchlist/DcaWatchCardToggle.tsx · importa cliente: components/watchlist/DcaAlertSettingsList.tsx.',
  'components/watchlist/New13fSummary.tsx': 'importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/WatchlistAddButton.tsx': 'next-dynamic · jsx-onOpenChange · jsx-onPointerDown · jsx-onFocus · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/dialog.tsx · importa cliente: components/watchlist/WatchlistAddDialog.tsx.',
  'components/watchlist/WatchlistAddDialog.tsx': 'useRouter · useState · jsx-onValueChange · jsx-onSelect · jsx-onEnterWithoutResults · jsx-onClick · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/dialog.tsx · importa cliente: components/search/TickerSearchInput.tsx.',
  'components/watchlist/WatchlistBuyAction.tsx': 'next-dynamic · jsx-onOpenChange · jsx-onPointerDown · jsx-onFocus · jsx-onClose · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/dialog.tsx · importa cliente: components/portfolio/AddTransactionDialog.tsx.',
  'components/watchlist/WatchlistColumnsPicker.tsx': 'useState · useEffect · browser:window · jsx-onChange · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/WatchlistMembership.tsx': 'createContext · useState · useContext · browser:HTMLElement · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/WatchlistRefreshButton.tsx': 'useRouter · useTransition · useRef · useState · useEffect · browser:window · browser:document · jsx-onClick · importa cliente: lib/i18n/client.tsx.',
  'components/watchlist/WatchlistRemoveButton.tsx': 'useRouter · useState · jsx-onClick · jsx-onOpenChange · jsx-onConfirm · importa cliente: lib/i18n/client.tsx · importa cliente: components/ui/confirm-dialog.tsx · importa cliente: components/watchlist/WatchlistMembership.tsx.',
  'components/work-products/WorkProductButton.tsx': 'next-dynamic · jsx-onOpenChange · jsx-onPointerDown · jsx-onFocus · importa cliente: components/ui/dialog.tsx · importa cliente: lib/i18n/client.tsx · importa cliente: components/work-products/WorkProductDialog.tsx.',
  'components/work-products/WorkProductDialog.tsx': 'next-dynamic · useState · useRef · useEffect · jsx-onValueChange · jsx-onSelect · jsx-onChange · jsx-onClick · importa cliente: components/search/TickerSearchInput.tsx · importa cliente: components/ui/label.tsx · importa cliente: components/ui/dialog.tsx · importa cliente: components/ui/select.tsx · importa cliente: lib/i18n/client.tsx.',
  'hooks/useOnlineStatus.ts': 'useSyncExternalStore · browser:window · browser:navigator.',
  'hooks/useReducedMotion.ts': 'useSyncExternalStore · browser:window.',
  'lib/charts/chart-colors.ts': 'useState · useEffect · browser:document · browser:MutationObserver · browser:matchMedia.',
  'lib/home/use-home-sections.ts': 'useState · useRef · useEffect · browser:window.',
  'lib/ui/not-found-signal.ts': 'useSyncExternalStore (señal reactiva 404 compartida con el banner PWA).',
  'lib/i18n/client.tsx': 'createContext · useEffect · browser:window · useContext · useSyncExternalStore.',
  'lib/utils/scroll-anchor.ts': 'browser:window · browser:cancelAnimationFrame · browser:requestAnimationFrame · browser:document.',
};

const audit = auditRepo(root, ['components', 'app', 'hooks', 'lib']);
const byRel = new Map(audit.map((r) => [r.rel, r]));

function unjustified(subdir: string, exceptions: Record<string, string>): string[] {
  return audit
    .filter((r) => r.hasUseClient && r.rel.startsWith(`${subdir}/`) && !r.justified)
    .map((r) => r.rel)
    .filter((rel) => !(rel in exceptions))
    .sort();
}

describe("'use client' justificado o inexistente", () => {
  it('ningún fichero de components/ lo usa sin motivo', () => {
    assert.deepEqual(unjustified('components', COMPONENTS_EXCEPTIONS), []);
  });

  it('ningún fichero de app/ lo usa sin motivo', () => {
    assert.deepEqual(unjustified('app', APP_EXCEPTIONS), []);
  });

  it('ningún fichero de hooks/ o lib/ lo usa sin motivo', () => {
    const offenders = audit
      .filter((r) => r.hasUseClient && (r.rel.startsWith('hooks/') || r.rel.startsWith('lib/')) && !r.justified)
      .map((r) => r.rel)
      .sort();
    assert.deepEqual(offenders, []);
  });
});

describe('el guard muerde de verdad (casos negativos)', () => {
  // Un guard que no puede fallar no es un guard. Se escriben ficheros REALES
  // en un temporal y se les pasa el MISMO codigo que recorre el repo, para
  // que lo que se demuestra es el caminho de ejecucion del guard, no una
  // funcion auxiliar del test.

  function auditTemp(files: Record<string, string>) {
    const dir = mkdtempSync(join(tmpdir(), 'd2c-use-client-'));
    try {
      for (const [rel, body] of Object.entries(files)) {
        const full = join(dir, rel);
        mkdirSync(dirname(full), { recursive: true });
        writeFileSync(full, body, 'utf8');
      }
      return auditRepo(dir, ['.']);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  }

  it('detecta un componente estatico con la directiva puesta', () => {
    // El caso real de D2c: HTML puro, ni un hook, ni un handler, y aun asi
    // el navegador recibe un modulo de JS para pintarlo.
    const rows = auditTemp({
      'components/Thing.tsx': `'use client';

export function Thing({ label }: { label: string }) {
  return <div className="p-2">{label}</div>;
}
`,
    });
    const row = rows.find((r) => r.rel === 'components/Thing.tsx');
    assert.ok(row, 'el auditor no encontro el temporal');
    assert.equal(row.hasUseClient, true);
    assert.equal(row.justified, false, 'una directiva muerta debe marcarse como injustificada');
  });

  it('detecta la directiva muerta aunque el fichero use useMemo y useCallback', () => {
    // useMemo/useCallback se ejecutan en el render del servidor: no obligan a
    // la directiva. Sirven de caso negativo contra el atajo de "usa un hook,
    // luego es cliente".
    const rows = auditTemp({
      'components/MemoThing.tsx': `'use client';

import { useCallback, useMemo } from 'react';

const list = [1, 2, 3];

export function MemoThing() {
  const total = useMemo(() => list.reduce((a, b) => a + b, 0), []);
  const label = useCallback(() => String(total), [total]);
  return <p>{label()}</p>;
}
`,
    });
    const row = rows.find((r) => r.rel === 'components/MemoThing.tsx');
    assert.equal(row?.justified, false, 'useMemo/useCallback no justifican la directiva');
  });

  it('detecta la directiva muerta en un archivo de app/ con la misma regla', () => {
    const rows = auditTemp({
      'app/(root)/algo/page.tsx': `'use client';

export default function Page() {
  return <main className="p-4">hola</main>;
}
`,
    });
    const row = rows.find((r) => r.rel === 'app/(root)/algo/page.tsx');
    assert.equal(row?.hasUseClient, true);
    assert.equal(row?.justified, false);
  });

  it('no se deja fooled por la palabra onClick en un string de copy', () => {
    // Un grep por "onClick" habria dado este fichero por bueno.
    const rows = auditTemp({
      'components/Copy.tsx': `'use client';

export function Copy() {
  return <p>Pulsa onClick para continuar</p>;
}
`,
    });
    assert.equal(rows.find((r) => r.rel === 'components/Copy.tsx')?.justified, false);
  });

  it('no se deja fooled por un useState declarado en el propio fichero', () => {
    // El detector mira el AST: un `function useState()` local no es el hook.
    const rows = auditTemp({
      'components/Fake.tsx': `'use client';

function useState<T>(initial: T): [T, () => void] {
  return [initial, () => {}];
}

export function Fake() {
  const [v] = useState('hola');
  return <span>{v}</span>;
}
`,
    });
    assert.equal(rows.find((r) => r.rel === 'components/Fake.tsx')?.justified, false);
  });
});

describe('el guard no muerde de mas (controles positivos)', () => {
  const CONTROL = `'use client';

%BODY%
`;

  /** Analiza un unico fichero con el MISMO camino que el guard del repo. */
  const justify = (body: string, rel = 'components/C.tsx') => {
    const rows = auditUseClient([analyzeSource(rel, CONTROL.replace('%BODY%', body))]);
    return rows[0];
  };

  const cases: Array<[string, string]> = [
    ['hook de estado', `import { useState } from 'react';\nexport function C() { const [a] = useState(1); return <p>{a}</p>; }`],
    ['efecto', `import { useEffect } from 'react';\nexport function C() { useEffect(() => {}, []); return <p />; }`],
    ['ref', `import { useRef } from 'react';\nexport function C() { const r = useRef(null); return <p />; }`],
    ['handler JSX', `export function C() { return <button onClick={() => {}}>x</button>; }`],
    ['usePathname', `import { usePathname } from 'next/navigation';\nexport function C() { return <p>{usePathname()}</p>; }`],
    ['useFormStatus', `import { useFormStatus } from 'react-dom';\nexport function C() { return <p>{useFormStatus().pending}</p>; }`],
    ['global de navegador', `export function C() { return <p>{typeof window}</p>; }`],
    ['dynamic ssr:false', `import dynamic from 'next/dynamic';\nconst D = dynamic(() => import('./D'), { ssr: false });\nexport function C() { return <D />; }`],
    ['libreria cliente', `import * as Tooltip from '@radix-ui/react-tooltip';\nexport function C() { return <div />; }`],
    ['spread de props', `export function C(p: object) { return <div {...p} />; }`],
  ];

  for (const [name, body] of cases) {
    it(`da por buena una directiva con ${name}`, () => {
      const row = justify(body);
      assert.equal(row.hasUseClient, true);
      assert.equal(row.justified, true, `una directiva con ${name} debe justificarse; reasons: ${row.reasons.join(', ')}`);
    });
  }

  it('da por buena una directiva que importa otro modulo cliente', () => {
    // Sin la directiva, este import seria un modulo de servidor importando
    // uno de cliente a traves de un tercero: Next lo resuelve, pero la
    // intencion del autor es clara y la directiva es lo que evita el error
    // de boundary en el ancestro comun.
    const analyzed = [
      analyzeSource('components/Leaf.tsx', `'use client';\nimport * as T from '@radix-ui/react-tooltip';\nexport function Leaf() { return <div />; }`),
      analyzeSource('components/Mid.tsx', `'use client';\nimport { Leaf } from './Leaf';\nexport function Mid() { return <Leaf />; }`),
    ];
    const rows = auditUseClient(analyzed);
    const mid = rows.find((r) => r.rel === 'components/Mid.tsx');
    assert.equal(mid?.justified, true, 'importar un modulo cliente justifica la directiva');
  });
});

describe('la lista de excepciones no crece sin motivo', () => {
  const MIN_REASON_LENGTH = 80;

  for (const [label, exceptions, subdir] of [
    ['components/', COMPONENTS_EXCEPTIONS, 'components'],
    ['app/', APP_EXCEPTIONS, 'app'],
  ] as Array<[string, Record<string, string>, string]>) {
    it(`cada excepcion de ${label} tiene un motivo escrito de verdad`, () => {
      for (const [rel, reason] of Object.entries(exceptions)) {
        assert.ok(rel.startsWith(`${subdir}`), `la excepcion ${rel} no pertenece a ${subdir}`);
        assert.equal(typeof reason, 'string', `${rel}: el motivo debe ser un string`);
        assert.ok(
          reason.trim().length >= MIN_REASON_LENGTH,
          `${rel}: motivo demasiado corto (${reason.trim().length} < ${MIN_REASON_LENGTH} caracteres). Una excepcion sin explicar es una barrera silenciosa.`,
        );
        assert.doesNotMatch(
          reason.trim(),
          /^(todo|tbd|porque si|fixme|pendiente|revisar|\?+)$/i,
          `${rel}: motivo de relleno, no vale.`,
        );
      }
    });

    it(`cada excepcion de ${label} sigue siendo necesaria`, () => {
      // Una excepcion que ya no aplica (el fichero quito la directiva, o
      //yncio un hook de verdad) es basura que hay que borrar, no deuda que
      // se arrastra: es la via por la que estas listas crecen solas.
      for (const [rel] of Object.entries(exceptions)) {
        assert.ok(existsSync(join(root, rel)), `${rel}: la excepcion apunta a un fichero que no existe. Bórrala.`);
        const row = byRel.get(rel);
        assert.ok(row, `${rel}: la excepcion apunta a un fichero que el auditor no encuentra. Bórrala.`);
        assert.equal(row.hasUseClient, true, `${rel}: ya no tiene 'use client', la excepcion es obsoleta. Bórrala.`);
        assert.equal(
          row.justified,
          false,
          `${rel}: ya tiene una señal de cliente que justifica la directiva. Bórrala de las excepciones.`,
        );
      }
    });
  }
});

describe('el escaner y el guard cuentan lo mismo', () => {
  it('LibraryChat justifica su directiva por el botón que abre el Cerebro', () => {
    const row = byRel.get('app/(root)/inversores/_components/LibraryChat.tsx');
    assert.ok(row);
    assert.equal(row.hasUseClient, true, 'el botón abre el Cerebro; solo GlobalBrain mantiene estado de conversacion');
    assert.equal(row.justified, true);
  });

  it('scan-use-client.mjs no reporta ninguna clase (B)', () => {
    // El escaner es la herramienta de lectura humana y el guard el que
    // bloquea. Si se desincronizasen, el guard pasaria en verde mientras el
    // inventario que se lee en la revision-prompts dice otra cosa.
    const rows = auditRepo(root, ['components', 'app', 'hooks', 'lib']);
    const dead = rows.filter((r) => r.hasUseClient && !r.justified && !(r.rel in COMPONENTS_EXCEPTIONS) && !(r.rel in APP_EXCEPTIONS));
    assert.deepEqual(
      dead.map((r) => r.rel).sort(),
      [],
      'el detector compartido encuentra directivas muertas que las excepciones no cubren',
    );
  });

  it('cada directiva client del repo esta en la allowlist, ni una mas ni una menos', () => {
    const actual = audit
      .filter((r) => r.hasUseClient && r.justified)
      .map((r) => r.rel)
      .sort();
    const faltan = actual.filter((rel) => !(rel in JUSTIFIED_USE_CLIENT));
    const sobran = Object.keys(JUSTIFIED_USE_CLIENT).filter((rel) => !actual.includes(rel));
    assert.deepEqual(
      faltan,
      [],
      "directivas 'use client' nuevas sin listar: anade cada ruta a JUSTIFIED_USE_CLIENT con su motivo",
    );
    assert.deepEqual(
      sobran,
      [],
      'entradas obsoletas en JUSTIFIED_USE_CLIENT (la directiva ya no existe o ya no se justifica): borralas',
    );
  });

  it('cada entrada de la allowlist existe, conserva la directiva y el detector la sigue justificando', () => {
    for (const [rel, reason] of Object.entries(JUSTIFIED_USE_CLIENT)) {
      assert.ok(typeof reason === 'string' && reason.trim().length > 0, `${rel}: motivo vacio`);
      assert.ok(existsSync(join(root, rel)), `${rel}: la entrada apunta a un fichero que no existe. Borrala.`);
      const row = byRel.get(rel);
      assert.ok(row, `${rel}: el auditor no encuentra el fichero. Borra la entrada.`);
      assert.equal(row.hasUseClient, true, `${rel}: ya no tiene 'use client'. Borra la entrada.`);
      assert.equal(
        row.justified,
        true,
        `${rel}: el detector ya no justifica la directiva: quita la directiva o borra la entrada.`,
      );
    }
  });

  it('las unicas directivas sin justificar son las excepciones listadas, ni una mas', () => {
    // Sin numero total: el conjunto de directivas muertas tiene que ser
    // exactamente el de las excepciones declaradas, ruta a ruta.
    const dead = audit
      .filter((r) => r.hasUseClient && !r.justified)
      .map((r) => r.rel)
      .sort();
    const exceptions = [...Object.keys(COMPONENTS_EXCEPTIONS), ...Object.keys(APP_EXCEPTIONS)].sort();
    assert.deepEqual(
      dead,
      exceptions,
      'una directiva muerta nueva necesita su excepcion con motivo (o quitar la directiva); una excepcion obsoleta se borra',
    );
  });
});
