import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/research.json';
import es from '@/lib/i18n/messages/es/research.json';

const page = readFileSync(join(process.cwd(), 'app/(root)/research/[ticker]/page.tsx'), 'utf8');
const shareCapital = readFileSync(join(process.cwd(), 'components/research/sections/ShareCapitalSection.tsx'), 'utf8');
const terminal = readFileSync(join(process.cwd(), 'components/research/sections/FinancialTerminalSection.tsx'), 'utf8');
const brainAsk = readFileSync(join(process.cwd(), 'components/research/BrainAskForm.tsx'), 'utf8');
const driverSection = readFileSync(join(process.cwd(), 'components/research/sections/DriverAssumptionsSection.tsx'), 'utf8');
const journalPanel = readFileSync(join(process.cwd(), 'components/research/FundamentalModelPanels.tsx'), 'utf8');
const eventsPanel = readFileSync(join(process.cwd(), 'components/research/CompanyEventsPanel.tsx'), 'utf8');
const sotpSection = readFileSync(join(process.cwd(), 'components/research/SotpBreakdownSection.tsx'), 'utf8');
const lessonsSection = readFileSync(join(process.cwd(), 'components/research/sections/DecisionLessonsSection.tsx'), 'utf8');

// Convivencia medida (3-dic-2026): las secciones de cada vista se montan
// TODAS a la vez (nav de anclas); las vistas son excluyentes.
// financials: hasta 5 forms (FMP + ESEF|SEC + recalc + terminal + dilucion)
// valuation: 2 (generar modelo + reevaluar foso)  documents: 3 (upload + URL + cerebro)
const pins = [
  // Los refrescos FMP/ESEF/SEC y «recalcular» salieron de la ficha (ruido);
  // sus pins se sustituyen por formularios actuales que no tenían pin.
  { label: 'pegar fuente', src: () => page, needle: "<MutationForm aria-label={t('research.sourcesPage.pasteFormAria')} action={importResearchSource}", es: 'Importar fuente pegando texto', en: 'Import source by pasting text', key: 'pasteFormAria', group: 'sourcesPage' },
  { label: 'buscar splits', src: () => eventsPanel, needle: "<MutationForm aria-label={t('research.companyEvents.splitsRefreshFormAria')} action={refreshSplitsAction}", es: 'Buscar splits de la empresa', en: "Look up the company's splits", key: 'splitsRefreshFormAria', group: 'companyEvents' },
  { label: 'guardar SOTP', src: () => sotpSection, needle: "<MutationForm aria-label={t('research.sotp.saveFormAria')} action={saveSotpResult.bind(null, ticker, counts)}", es: 'Guardar el desglose por partes', en: 'Save the sum-of-the-parts breakdown', key: 'saveFormAria', group: 'sotp' },
  { label: 'proponer lecciones', src: () => lessonsSection, needle: "<MutationForm aria-label={t('research.lessonsSection.proposeFromDeviations')} action={proposeDecisionLessons.bind(null, ticker)}", es: 'Proponer desde desvíos', en: 'Propose from deviations', key: 'proposeFromDeviations', group: 'lessonsSection' },
  { label: 'generar modelo', src: () => page, needle: "<MutationForm aria-label={t('research.fichaGenerateModelFormAria')} action={refreshCompanyResearchModel.bind(null, ticker)} successMessage={t('research.fichaModelGenerated')}", es: 'Generar modelo a largo plazo', en: 'Generate long-term model', key: 'fichaGenerateModelFormAria' },
  { label: 'reevaluar foso', src: () => page, needle: "<MutationForm aria-label={t('research.fichaMoatFormAria')} action={refreshCompanyResearchModel.bind(null, ticker)} successMessage={t('research.fichaMoatRefreshed')}", es: 'Reevaluar la evidencia del foso', en: 'Reevaluate moat evidence', key: 'fichaMoatFormAria' },
  { label: 'subir fuente', src: () => page, needle: "<MutationForm aria-label={t('research.fichaUploadFormAria')} action={importResearchDocumentFile}", es: 'Subir una fuente primaria', en: 'Upload a primary source', key: 'fichaUploadFormAria' },
  { label: 'importar URL', src: () => page, needle: "<MutationForm aria-label={t('research.fichaImportUrlFormAria')} action={importResearchDocumentUrl}", es: 'Importar documento desde una URL', en: 'Import document from a URL', key: 'fichaImportUrlFormAria' },
  { label: 'capital social SEC', src: () => shareCapital, needle: "<MutationForm aria-label={t('research.shareCapital.refreshSecFormAria')} action={refreshCompanyFinancialsSEC.bind(null, ticker)}", es: 'Actualizar el capital social desde la SEC', en: 'Refresh share capital from the SEC', key: 'refreshSecFormAria', group: 'shareCapital' },
  { label: 'terminal financiero', src: () => terminal, needle: "<form aria-label={t('research.terminalSection.formAria')} className", es: 'Configurar el terminal financiero', en: 'Configure the financial terminal', key: 'formAria', group: 'terminalSection' },
];

describe('accesibilidad: nombres accesibles en los formularios de /research/[ticker]', () => {
  it.each(pins)('$label: aria-label del form en la misma linea que su accion', ({ src, needle }) => {
    const lines = src().split('\n').filter(l => l.includes(needle));
    expect(lines).toHaveLength(1);
    expect(lines[0]).toContain('aria-label');
  });

  it('BrainAskForm: el aria-label va en el FORM (no en el Input)', () => {
    const lines = brainAsk.split('\n');
    const formIdx = lines.findIndex(l => l.trim() === '<form');
    expect(formIdx).toBeGreaterThan(-1);
    expect(lines[formIdx + 1]).toContain("aria-label={t('research.brainAskForm.formAria', { ticker })}");
    expect((es as any).brainAskForm.formAria).toBe('Preguntar al Cerebro sobre {ticker}');
    expect((en as any).brainAskForm.formAria).toBe('Ask Brain about {ticker}');
  });

  it('los nombres visibles para lector de pantalla son los esperados (es y en)', () => {
    for (const p of pins) {
      const group = p.group ?? '';
      const esVal = group ? (es as any)[group][p.key] : (es as any)[p.key];
      const enVal = group ? (en as any)[group][p.key] : (en as any)[p.key];
      expect(esVal).toBe(p.es);
      expect(enVal).toBe(p.en);
    }
  });
});

// Deuda detectada por el auditor 2 en #6644: DriverAssumptionsSection (vista
// valuation, coexiste con modelo/foso) y DecisionAndRealityPanel (vista
// changes: el principal y el de revision siempre coexisten; por entrada del
// diario, :512 XOR (:518 + :549 condicional) — la exclusion es POR ENTRADA y
// varias entradas montan su form a la vez, por eso interpolan lo que la fila
// muestra: la etiqueta de decision y la fecha).
const debtPins = [
  { label: 'nueva version de supuestos', src: () => driverSection, needle: "<MutationForm aria-label={t('research.driverSection.formAria')} action={createDriverAssumptionResult.bind(null, ticker)}", es: 'Crear nueva versión de supuestos', en: 'Create new assumption version', key: 'formAria', group: 'driverSection' },
  { label: 'desvincular operacion', src: () => journalPanel, needle: "aria-label={ti('research.journal.unlinkFormAria', { date: entry.decision_date, decision: (DECISION_LABELS[entry.decision] ? ti(DECISION_LABELS[entry.decision]) : entry.decision) })}", es: 'Desvincular la operación de la decisión {decision} del {date}', en: 'Unlink the trade from the {decision} decision of {date}', key: 'unlinkFormAria', group: 'journal' },
  { label: 'vincular operacion', src: () => journalPanel, needle: "aria-label={ti('research.journal.linkFormAria', { date: entry.decision_date, decision: (DECISION_LABELS[entry.decision] ? ti(DECISION_LABELS[entry.decision]) : entry.decision) })}", es: 'Vincular una operación a la decisión {decision} del {date}', en: 'Link a trade to the {decision} decision of {date}', key: 'linkFormAria', group: 'journal' },
  { label: 'marcar sin operacion', src: () => journalPanel, needle: "aria-label={ti('research.journal.noTradeFormAria', { date: entry.decision_date, decision: (DECISION_LABELS[entry.decision] ? ti(DECISION_LABELS[entry.decision]) : entry.decision) })}", es: 'Marcar la decisión {decision} del {date} como sin operación', en: 'Mark the {decision} decision of {date} as no trade', key: 'noTradeFormAria', group: 'journal' },
  { label: 'comparar expectativas', src: () => journalPanel, needle: "<MutationForm aria-label={ti('research.expect.formAria')} action={reviewResearchExpectations.bind(null, ticker)}", es: 'Comparar expectativas con la realidad', en: 'Compare expectations with reality', key: 'formAria', group: 'expect' },
];

describe('accesibilidad: forms restantes de /research/[ticker] (deuda #6644)', () => {
  it.each(debtPins)('$label: aria-label del form en la misma linea que su accion', ({ src, needle }) => {
    const lines = src().split('\n').filter(l => l.includes(needle));
    expect(lines).toHaveLength(1);
  });

  it('diario principal: aria-label en la linea del <MutationForm y action en la siguiente', () => {
    const lines = journalPanel.split('\n');
    const idx = lines.findIndex(l => l.includes("aria-label={ti('research.journal.formAria')}"));
    expect(idx).toBeGreaterThan(-1);
    expect(lines[idx - 1]).toContain('<MutationForm');
    expect(lines[idx + 1]).toContain('action={createResearchDecision.bind(null, ticker)}');
  });

  it('los nombres visibles para lector de pantalla son los esperados (es y en)', () => {
    for (const p of debtPins) {
      expect((es as any)[p.group!][p.key]).toBe(p.es);
      expect((en as any)[p.group!][p.key]).toBe(p.en);
    }
  });
});
