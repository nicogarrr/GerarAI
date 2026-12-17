/**
 * Guard truncados Comunidad declarados: listas de perfil (8), avisos
 * (10) y Biblioteca (50) cortaban sin decir el total ni el resto.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-truncados-declarados-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('listas de perfil declaran mostrados de total', () => {
  const page = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  assert.match(page, /listItemsShown/);
  assert.match(page, /list\.items_total/);
  const actions = source('lib/actions/investor-profile.actions.ts');
  assert.match(actions, /items_total: z\.number\(\)/);
});

test('avisos enseñan el resto y declaran si hay más', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /notifications\.items\.slice\(10\)/);
  assert.match(theses, /notificationsMore/);
  assert.match(theses, /notifications\.hasMore/);
  assert.match(theses, /notificationsTruncated/);
  const service = source('data-engine/app/services/community_thesis_service.py');
  assert.match(service, /"has_more": len\(items\) > cap/);
});

test('Biblioteca declara mostradas de total y PER resuelta no cuenta', () => {
  const hub = source('app/(root)/comunidad/page.tsx');
  assert.match(hub, /communityThesesTruncated/);
  assert.match(hub, /communityThesesPage\.total/);
  const service = source('data-engine/app/services/knowledge_library_service.py');
  assert.match(service, /"total": len\(rows\)/);
  const corrections = source('data-engine/app/services/community_thesis_service.py');
  assert.match(corrections, /_resolve_stale_per_corrections/);
  assert.match(corrections, /CommunityThesisCorrection\.status == "open"/);
  for (const locale of ['es', 'en']) {
    const research = JSON.parse(readFileSync(`lib/i18n/messages/${locale}/research.json`, 'utf8'));
    assert.ok(research.investorProfile.listItemsShown);
    assert.ok(research.communityTheses.notificationsMore);
    assert.ok(research.communityTheses.notificationsTruncated);
    const knowledge = JSON.parse(readFileSync(`lib/i18n/messages/${locale}/knowledge.json`, 'utf8'));
    assert.ok(knowledge.communityThesesTruncated);
  }
});
