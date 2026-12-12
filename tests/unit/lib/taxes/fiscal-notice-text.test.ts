import { describe, expect, it } from 'vitest';
import es from '@/lib/i18n/messages/es/taxes.json';
import en from '@/lib/i18n/messages/en/taxes.json';

// Avisos fiscales: nunca deben leerse como «declaración lista» ni prometer
// cobertura total. El alcance es solo lo importado en GerarAI.
describe('avisos fiscales (renta)', () => {
  it('el estado ok no promete que la declaración esté lista', () => {
    expect(es.cockpit.statusOk).toBe('Sin avisos');
    expect(en.cockpit.statusOk).toBe('No warnings');
  });

  it('el aviso delimita el alcance y la responsabilidad', () => {
    expect(es.notice.body).toContain('solo a partir de los datos importados en GerarAI');
    expect(es.notice.body).toContain('no incluyen otros brókeres');
    expect(es.notice.body).toContain('responsabilidad de declarar la totalidad de tus rentas es tuya');
    expect(es.notice.body).toContain('ni asesoramiento fiscal');
    expect(es.notice.body).not.toContain('colegiado');
    expect(en.notice.body).toContain('only from the data imported into GerarAI');
    expect(en.notice.body).toContain('not tax advice');
  });
});
