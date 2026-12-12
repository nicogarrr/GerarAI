/**
 * A17 seguridad: Permissions-Policy apaga las capacidades potentes que la
 * app no usa (pago, USB, Bluetooth, serie, HID, MIDI, captura de pantalla),
 * ademas de camara/microfono/geolocalizacion. fullscreen queda fuera a
 * proposito: los videos de YouTube incrustados lo necesitan. Si algun dia
 * una funcionalidad necesita una de estas capacidades, este guard obliga a
 * decidirlo aqui y no a descubrirlo en produccion.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const config = readFileSync('next.config.ts', 'utf8');
const policy = config.match(/key: 'Permissions-Policy',\s*value: '([^']+)'/)?.[1] ?? '';

test('Permissions-Policy existe y apaga lo que la app no usa', () => {
    assert.ok(policy, 'Permissions-Policy debe estar en next.config.ts');
    for (const feature of ['camera', 'microphone', 'geolocation', 'payment', 'usb', 'bluetooth', 'serial', 'hid', 'midi', 'display-capture']) {
        assert.ok(policy.includes(`${feature}=()`), `${feature} debe estar apagado`);
    }
    assert.ok(!policy.includes('fullscreen'), 'fullscreen no se apaga: videos incrustados');
});
