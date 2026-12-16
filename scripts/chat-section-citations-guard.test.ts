import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// El cuerpo de una sección del Cerebro cita en línea ([news_event:id],
// [document_chunk:id]); la misma cita debe estar en citations[] o la
// síntesis la rechaza como ajena a la sección y degrada la respuesta.
test('facts declara las citas de noticias que lleva en el cuerpo', () => {
  const src = readFileSync('data-engine/app/services/chat_service.py', 'utf8');
  assert.ok(src.includes('*(f"news_event:{event.id}" for event in news[:3])'));
});

test('inferences declara las citas document_chunk que lleva en el cuerpo', () => {
  const src = readFileSync('data-engine/app/services/chat_service.py', 'utf8');
  assert.ok(
    src.includes(
      '*[f"document_chunk:{chunk.id}" for chunk, _document, _passage in db_chunks[:3]]',
    ),
  );
});
