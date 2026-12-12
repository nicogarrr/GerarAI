import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

// Capacitor preparado sin publicar (docs/APP_MOVIL.md): la config existe para
// que el día de las cuentas no se improvise, pero sin los atajos que las
// tiendas rechazan ni credenciales en el repo.
const root = process.cwd();
const config = JSON.parse(fs.readFileSync(path.join(root, 'capacitor.config.json'), 'utf8'));

describe('capacitor preparado, sin publicar', () => {
    it('appId con formato de paquete y nombre de la app', () => {
        expect(config.appId).toMatch(/^[a-z][a-z0-9]*(\.[a-z][a-z0-9]*)+$/);
        expect(config.appName).toBe('GerarAI');
    });

    it('sin server.url remoto: nada de web reempaquetada (Apple 4.2)', () => {
        expect(config.server?.url).toBeUndefined();
        expect(JSON.stringify(config)).not.toMatch(/https?:\/\//);
    });

    it('webDir existe y su shell dice la verdad: aún no publicada', () => {
        const index = path.join(root, config.webDir, 'index.html');
        expect(fs.existsSync(index)).toBe(true);
        expect(fs.readFileSync(index, 'utf8')).toContain('aún no está publicada');
    });

    it('sin credenciales ni claves de firma en la config', () => {
        expect(JSON.stringify(config)).not.toMatch(/key|secret|password|token|certificate/i);
    });
});
