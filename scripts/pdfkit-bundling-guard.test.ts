import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';

const config = readFileSync(new URL('../next.config.ts', import.meta.url), 'utf8');

test('pdfkit sigue externalizado para el PDF de tesis en standalone', () => {
  assert.match(
    config,
    /serverExternalPackages:\s*\[[^\]]*['"]pdfkit['"]/,
    'pdfkit debe seguir en serverExternalPackages: bundleado no encuentra standard-fonts/Helvetica.cjs',
  );
});
