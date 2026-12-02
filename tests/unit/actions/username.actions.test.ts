import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getAuth, callAuthEndpoint, findOne, updateOne, getSession } = vi.hoisted(() => ({
  getAuth: vi.fn(),
  callAuthEndpoint: vi.fn(),
  findOne: vi.fn(),
  updateOne: vi.fn(),
  getSession: vi.fn(),
}));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth }));
vi.mock('@/lib/auth/endpoint', () => ({ callAuthEndpoint }));
vi.mock('@/database/mongoose', () => ({
  connectToDatabase: vi.fn(async () => ({
    connection: { db: { collection: () => ({ findOne, updateOne }) } },
  })),
}));
vi.mock('next/headers', () => ({
  headers: vi.fn(async () => new Headers()),
  cookies: vi.fn(async () => ({ get: () => undefined })),
}));

import { AppError } from '@/lib/types/errors';
import { USERNAME_CHANGE_COOLDOWN_MS } from '@/lib/auth/username-policy';
import { updateUsername } from '@/lib/actions/username.actions';

const DAY = 24 * 60 * 60 * 1000;

function session(user: Record<string, unknown>) {
  getSession.mockResolvedValue({ user: { id: 'u1', ...user } });
}

beforeEach(() => {
  vi.clearAllMocks();
  getAuth.mockResolvedValue({ api: { getSession } });
  session({ username: 'viejo_nombre' });
  findOne.mockResolvedValue(null);
  updateOne.mockResolvedValue({});
  callAuthEndpoint.mockResolvedValue({});
});

describe('updateUsername', () => {
  it('sin sesión no cambia nada', async () => {
    getSession.mockResolvedValue(null);
    const result = await updateUsername('nuevo_nombre');
    expect(result.ok).toBe(false);
    expect(callAuthEndpoint).not.toHaveBeenCalled();
  });

  it.each(['ab', 'con espacios', 'pepe@correo.com', 'admin'])('nombre inválido %j: rechazo sin tocar nada', async (name) => {
    const result = await updateUsername(name);
    expect(result.ok).toBe(false);
    expect(findOne).not.toHaveBeenCalled();
    expect(callAuthEndpoint).not.toHaveBeenCalled();
  });

  it('mismo nombre (ignorando mayúsculas): ok sin llamadas', async () => {
    const result = await updateUsername('VIEJO_NOMBRE');
    expect(result).toEqual({ ok: true, username: 'viejo_nombre' });
    expect(callAuthEndpoint).not.toHaveBeenCalled();
  });

  it('cambio dentro de los 30 días: rechazado con fecha', async () => {
    session({ username: 'viejo_nombre', usernameChangedAt: new Date(Date.now() - 10 * DAY) });
    const result = await updateUsername('nuevo_nombre');
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.message).toMatch(/30 días/);
    expect(callAuthEndpoint).not.toHaveBeenCalled();
  });

  it('pasados los 30 días se puede cambiar', async () => {
    session({ username: 'viejo_nombre', usernameChangedAt: new Date(Date.now() - USERNAME_CHANGE_COOLDOWN_MS - DAY) });
    expect((await updateUsername('nuevo_nombre')).ok).toBe(true);
  });

  it('nombre en uso por otra cuenta: mensaje de en uso sin llamar al endpoint', async () => {
    findOne.mockResolvedValue({ _id: 'otra' });
    const result = await updateUsername('nuevo_nombre');
    expect(result).toEqual({ ok: false, message: 'Ese nombre de usuario ya está en uso. Prueba con otro.' });
    expect(callAuthEndpoint).not.toHaveBeenCalled();
  });

  it('carrera: el endpoint rechaza (índice único) y se mapea a en uso', async () => {
    callAuthEndpoint.mockRejectedValue(new AppError('duplicate key', 'AUTH_ENDPOINT_ERROR', 500));
    const result = await updateUsername('nuevo_nombre');
    expect(result).toEqual({ ok: false, message: 'Ese nombre de usuario ya está en uso. Prueba con otro.' });
  });

  it('servicio de acceso caído: mensaje de no disponible, nunca en uso', async () => {
    callAuthEndpoint.mockRejectedValue(new AppError('caído', 'AUTH_UNAVAILABLE', 503));
    const result = await updateUsername('nuevo_nombre');
    expect(result).toEqual({ ok: false, message: 'El servicio de acceso no está disponible. Inténtalo más tarde.' });
  });

  it('cambio OK: normaliza y actualiza vía endpoint (el sello del cooldown lo escribe el hook del plugin)', async () => {
    const result = await updateUsername('  Nuevo_Nombre ');
    expect(result).toEqual({ ok: true, username: 'nuevo_nombre' });
    expect(callAuthEndpoint).toHaveBeenCalledWith('/update-user', { username: 'nuevo_nombre' });
    // Sin segunda escritura en Mongo: el hook update.before sella
    // usernameChangedAt en la misma escritura que el cambio de nombre.
    expect(updateOne).not.toHaveBeenCalled();
  });

  it('la disponibilidad excluye a la propia cuenta ($ne en findOne)', async () => {
    await updateUsername('nuevo_nombre');
    expect(findOne).toHaveBeenCalledWith(expect.objectContaining({ username: 'nuevo_nombre', _id: { $ne: 'u1' } }));
  });

  it('cooldown duro del plugin (carrera tras la precomprobación): copia de cooldown, no «en uso»', async () => {
    callAuthEndpoint.mockRejectedValue(new AppError('Solo puedes cambiar tu nombre de usuario una vez cada 30 días.', 'AUTH_ENDPOINT_USERNAME_CHANGE_COOLDOWN', 429));
    const result = await updateUsername('nuevo_nombre');
    expect(result).toEqual({ ok: false, message: 'Solo puedes cambiar tu nombre de usuario una vez cada 30 días.' });
  });

  it('cuenta antigua sin username: primer cambio sin cooldown', async () => {
    session({});
    expect((await updateUsername('primer_nombre')).ok).toBe(true);
  });
});
