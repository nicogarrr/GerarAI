import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

test('la ficha enlaza el original 13F solo después de validar su URL', () => {
    const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
    assert.ok(page.includes('const filingHref = safeHttpUrl(holder.filing_url)'));
    assert.ok(page.includes('href={filingHref}'));
    assert.ok(!page.includes('href={holder.filing_url}'));
});
