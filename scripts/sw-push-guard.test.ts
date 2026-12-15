import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const sw = readFileSync('public/sw.js', 'utf8');

test('service worker shows pushes and only opens internal routes', () => {
  assert.match(sw, /addEventListener\('push'/);
  assert.match(sw, /showNotification\(/);
  assert.match(sw, /startsWith\('\/'\) && !data\.url\.startsWith\('\/\/'\)/);
  assert.match(sw, /addEventListener\('notificationclick'/);
});

test('push handler never touches caches or the network', () => {
  const start = sw.indexOf("addEventListener('push'");
  const push = sw.slice(start, sw.indexOf("addEventListener('pushsubscriptionchange'"));
  assert.doesNotMatch(push, /caches\.|fetch\(/);
});

test('subscription rotation re-registers only the internal route', () => {
  assert.match(sw, /addEventListener\('pushsubscriptionchange'/);
  // Sin suscripción anterior no se da de alta ningún dispositivo.
  assert.match(sw, /if \(!oldSubscription\) return;/);
  assert.match(sw, /fetch\('\/api\/alerts\/push\/subscriptions'/);
  assert.match(sw, /remove_endpoint: oldSubscription\.endpoint/);
  const rotation = sw.slice(sw.indexOf("addEventListener('pushsubscriptionchange'"));
  assert.doesNotMatch(rotation, /fetch\('https?:/);
});
