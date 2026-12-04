// Emite un token de 24 h para el kill switch de autoaprobacion:
//   BETTER_AUTH_SECRET=... node scripts/mint-signup-gate-token.mjs
// Uso: curl -X POST -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
//        -d '{"mode":"pending"}' https://<app>/api/admin/signup-gate
// Mismo formato que createGateAdminToken en lib/auth/signup-gate.ts. No imprime el secreto.
import { createHmac } from 'node:crypto';

const secret = process.env.BETTER_AUTH_SECRET;
if (!secret) {
    console.error('Falta BETTER_AUTH_SECRET en el entorno.');
    process.exit(1);
}
const expires = Math.floor((Date.now() + 24 * 60 * 60 * 1000) / 1000);
const signature = createHmac('sha256', secret).update(`signup-gate-admin.${expires}`).digest('base64url');
console.log(`gate.${expires}.${signature}`);
