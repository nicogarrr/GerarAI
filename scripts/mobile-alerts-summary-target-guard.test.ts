import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

// Convención táctil de los <summary> interactivos (WCAG 2.5.5): piso de
// 44px reales en móvil (min-h-11 o más). Receta canónica: min-h-11 py-2 y
// vuelta a 40px en escritorio (sm:min-h-10), SIN display:flex/inline-flex
// (eso elimina el marcador nativo de despliegue del <summary>).
// Variantes vigentes, una por fichero y documentada abajo en VARIANTS:
// ExternalNewsHeadline (flex min-h-12 py-2: el texto de acción es la
// affordance) y MoatPanel (inline-flex min-h-11: desplegables con estilo
// de enlace teal).
//
// El guard selecciona TODOS los <summary> elegibles de cada fichero — con o
// sin className — y excluye explícitamente los que no entran. Seleccionar
// solo los que ya llevan min-h-1x dejaría pasar una regresión: un summary
// revertido deja de coincidir con el filtro y desaparece de la muestra
// (bug de cobertura detectado en la auditoría de #5641).
const FILES = [
  'components/alerts/TriggeredAlertEvidence.tsx', // el <details> del historial vive aqui desde la extraccion
  'components/PersonalizedOverview.tsx',
  'components/portfolio/PortfolioDataNotice.tsx',
  'app/(root)/search/page.tsx',
  'components/ErrorBoundary.tsx',
  'components/brain/BrainGuideAnswer.tsx',
  'components/paper-trading/PositionsTable.tsx',
  'components/portfolio/ImportImageButton.tsx',
  'components/portfolio/PortfolioDividends.tsx',
  'components/proPicks/PaperTradingView.tsx',
  'components/research/ExternalNewsHeadline.tsx',
  'components/research/MoatPanel.tsx',
  'components/research/ScenarioAssumptions.tsx',
  'components/research/sections/ManagementAlignmentSection.tsx',
  'components/research/SotpBreakdownSection.tsx',
  'components/research/ThesisHumanInputForm.tsx',
  'components/research/ThesisInvalidationRulesForm.tsx',
  'components/research/ThesisArgumentChecks.tsx',
];

// <summary> excluidos de la convención, fichero + marca textual del propio tag:
//   - search: el toggle de filtros avanzados lleva list-none + icono propio;
//     su flex es intencional (no es un details de texto).
const EXCLUDED = [
  { file: 'app/(root)/search/page.tsx', marker: 'list-none' },
];

// Variantes aprobadas de la convención, con motivo (ver cabecera). Cada
// entrada exige su patrón exacto; un summary nuevo sin receta canónica ni
// variante documentada aquí sigue fallando.
const VARIANTS = [
  { file: 'components/research/ExternalNewsHeadline.tsx', pattern: /flex min-h-12 cursor-pointer items-center py-2/, reason: 'el texto de acción («Ver original») es la affordance; 48px táctiles' },
  { file: 'components/research/MoatPanel.tsx', pattern: /inline-flex min-h-11 cursor-pointer/, reason: 'desplegables con estilo de enlace (teal), 44px táctiles' },
];

const SUMMARY_TAG = /<summary\b[^>]*>/g;

for (const file of FILES) {
  test(`guard móvil: summary táctil 44px con marcador nativo (${file})`, () => {
    const source = readFileSync(file, 'utf8');
    const tags = [...source.matchAll(SUMMARY_TAG)].map((m) => m[0]);
    const eligible = tags.filter((tag) => !EXCLUDED.some((x) => x.file === file && tag.includes(x.marker)));
    assert.ok(eligible.length > 0, `no se encontraron <summary> elegibles en ${file}`);
    for (const tag of eligible) {
      const classes = /className="([^"]*)"/.exec(tag)?.[1] ?? '';
      const variant = VARIANTS.find((v) => v.file === file && v.pattern.test(classes));
      const canonical = /\bmin-h-11\b/.test(classes) && /\bpy-2\b/.test(classes) && /\bsm:min-h-10\b/.test(classes)
        && !/(^|\s)(inline-)?flex(\s|$)/.test(classes);
      assert.ok(
        /\bmin-h-1[12]\b/.test(classes),
        `<summary> sin el piso táctil de 44px en ${file}: ${tag.slice(0, 120)}`,
      );
      assert.ok(
        canonical || variant,
        `<summary> sin la convención táctil (min-h-11 py-2 sm:min-h-10) ni variante documentada en ${file}: ${tag.slice(0, 120)}`,
      );
    }
  });
}
