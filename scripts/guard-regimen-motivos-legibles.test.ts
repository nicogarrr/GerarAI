// Guard: la tarjeta de concentración del S&P 500 nunca pinta el `detail`
// crudo del backend (puede contener rutas /data/... o nombres de env vars);
// solo el texto mapeado para la persona usuaria.
import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const SRC = readFileSync('components/market/MarketRegime.tsx', 'utf8');

test('existe el mapeo de motivos y se usa en vez del detail crudo', () => {
  assert.match(SRC, /MOTIVO_CONCENTRACION_SIN_DATOS/);
  assert.match(SRC, /motivoConcentracionSinDatos\(top[,)]/);
});

test('el detail del backend ya no se renderiza directamente', () => {
  assert.doesNotMatch(SRC, /top\.detail \?\? top\.reason/);
  assert.doesNotMatch(SRC, /\{top\.detail\}/);
});

// Cobertura completa: cada `reason` que el backend puede emitir para la
// tarjeta de concentración (constantes REASON_* del conector del factsheet y
// literales snake_case de sp500_top_ten_concentration) tiene texto honesto en
// el mapa; sin entrada, la tarjeta caía en un «no está disponible» falso.
const CONNECTOR = readFileSync('data-engine/app/services/connectors/sp500_factsheet.py', 'utf8');
const QUANT = readFileSync('data-engine/app/services/market_regime_quant.py', 'utf8');

test('cada reason del backend de concentración tiene texto mapeado', () => {
  const copy = JSON.parse(readFileSync('lib/i18n/messages/es/movers.json', 'utf8'));
  const mapKeys = Object.keys(copy.regime.concentrationReasons);
  for (const reason of mapKeys) assert.ok(SRC.includes(`movers.regime.concentrationReasons.${reason}`), `clave no conectada: ${reason}`);
  const backendReasons = new Set([
    ...[...CONNECTOR.matchAll(/REASON_\w+ = "([a-z0-9_]+)"/g)].map((m) => m[1]),
    ...[...QUANT.matchAll(/"reason": "([a-z0-9_]+)"/g)].map((m) => m[1]),
  ]);
  assert.ok(backendReasons.size >= 7, `reasons detectados insuficientes: ${[...backendReasons].join(', ')}`);
  for (const reason of backendReasons) {
    assert.ok(mapKeys.includes(reason), `reason sin mapear: ${reason}`);
  }
});

const SNAPSHOT = readFileSync('data-engine/app/services/market_snapshot_service.py', 'utf8');

test('cada texto ES de backendText que declara el motor esta en TEXTO_REGIMEN_KEYS', () => {
  // El mapa TEXTO_REGIMEN_KEYS cruza el texto exacto del motor con la clave
  // i18n; sin la entrada, la UI en ingles muestra el castellano crudo
  // (caso «beta no computable», b0da9b5dd). Los tests i18n lo cazaban, pero
  // este guard no: capa reforzada tras la nota del auditor del 10-dic-2026.
  const copy = JSON.parse(readFileSync('lib/i18n/messages/es/movers.json', 'utf8'));
  const backendText = copy.regime.backendText;
  const engineTexts = new Set(
    [...(QUANT + SNAPSHOT).matchAll(/"(?:reason|method)":\s*"([^"]+)"/g)]
      .map((m) => m[1])
      .filter((text) => !/^[a-z0-9_]+$/.test(text)),
  );
  assert.ok(engineTexts.size >= 10, `textos detectados insuficientes: ${engineTexts.size}`);
  for (const text of engineTexts) {
    const key = Object.keys(backendText).find((k) => backendText[k] === text);
    assert.ok(key, `texto del motor sin clave en es/movers.json: ${text}`);
    assert.ok(SRC.includes(`backendText.${key}`), `clave no mapeada en TEXTO_REGIMEN_KEYS: ${key}`);
  }
  // Y al reves: ninguna clave del diccionario se queda fuera del mapa.
  for (const key of Object.keys(backendText)) {
    assert.ok(SRC.includes(`backendText.${key}`), `clave del diccionario no mapeada: ${key}`);
  }
});
