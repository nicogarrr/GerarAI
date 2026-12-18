import { describe, expect, it } from 'vitest';
import { normalizeUsername, validateUsername, validateUsernameForClaim, USERNAME_MAX, USERNAME_MIN } from '@/lib/auth/username-policy';

describe('política de nombre de usuario', () => {
  it('acepta letras minúsculas, números y guion bajo, y normaliza', () => {
    expect(validateUsername('inversor_2026')).toEqual({ ok: true, username: 'inversor_2026' });
    expect(validateUsername('  Pepe_Largo ')).toEqual({ ok: true, username: 'pepe_largo' });
    expect(normalizeUsername('ABC')).toBe('abc');
  });

  it('longitud fuera de rango', () => {
    expect(validateUsername('ab')).toMatchObject({ ok: false, reason: 'length' });
    expect(validateUsername('a'.repeat(USERNAME_MAX + 1))).toMatchObject({ ok: false, reason: 'length' });
    expect(validateUsername('a'.repeat(USERNAME_MIN))).toMatchObject({ ok: true });
    expect(validateUsername('a'.repeat(USERNAME_MAX))).toMatchObject({ ok: true });
    expect(validateUsername('   ')).toMatchObject({ ok: false, reason: 'length' });
  });

  it('caracteres no permitidos', () => {
    for (const bad of ['con espacios', 'con-guion', 'punto.com', 'acentúación', 'emoji😀']) {
      expect(validateUsername(bad)).toMatchObject({ ok: false, reason: 'chars' });
    }
  });

  it('sin parecerse a un email', () => {
    expect(validateUsername('pepe@correo.com')).toMatchObject({ ok: false, reason: 'email' });
  });

  it('reservados y ofensivos, exactos y sin distinguir mayúsculas', () => {
    expect(validateUsername('Admin')).toMatchObject({ ok: false, reason: 'reserved' });
    expect(validateUsername('soporte')).toMatchObject({ ok: false, reason: 'reserved' });
    // Colisiona con la ruta de seguidos del perfil inversor.
    expect(validateUsername('following')).toMatchObject({ ok: false, reason: 'reserved' });
    expect(validateUsername('MIERDA')).toMatchObject({ ok: false, reason: 'offensive' });
    // Sin falso positivo por subcadena: el filtro es de palabra exacta.
    expect(validateUsername('supporteam')).toMatchObject({ ok: true });
    expect(validateUsername('moderador2')).toMatchObject({ ok: true });
  });

  it('demo_* es del seed de Comunidad: no se reclama, pero se puede buscar', () => {
    // Reclamarlo marcaría a una cuenta real como Demo y la excluiría de
    // los conteos públicos; ver el perfil demo existente sigue valiendo.
    expect(validateUsernameForClaim('demo_lucia')).toMatchObject({ ok: false, reason: 'reserved' });
    expect(validateUsernameForClaim('Demo_Nuevo')).toMatchObject({ ok: false, reason: 'reserved' });
    expect(validateUsername('demo_lucia')).toMatchObject({ ok: true });
    expect(validateUsernameForClaim('democracia')).toMatchObject({ ok: true });
    // e2e_* es de las cuentas de prueba: su contenido se oculta de
    // Comunidad, así que tampoco se reclama como nombre real.
    expect(validateUsernameForClaim('e2e_lista')).toMatchObject({ ok: false, reason: 'reserved' });
    // Ni los exactos: «e2e»/«demo» saldrían ocultos como prueba.
    expect(validateUsernameForClaim('e2e')).toMatchObject({ ok: false, reason: 'reserved' });
    expect(validateUsernameForClaim('demo')).toMatchObject({ ok: false, reason: 'reserved' });
    expect(validateUsernameForClaim('inversor_2026')).toMatchObject({ ok: true });
  });
});
