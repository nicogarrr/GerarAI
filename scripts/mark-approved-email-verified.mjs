/**
 * Marca emailVerified=true en las cuentas ya aprobadas (o anteriores a la
 * aprobación, sin accountStatus) para que puedan vincular Google/Apple/
 * GitHub con el mismo email sin duplicarse.
 *
 * Por qué: la vinculación implícita de better-auth exige email verificado
 * en el proveedor Y en la cuenta local (anti pre-registro: nadie captura la
 * identidad OAuth de otra persona registrando antes su email). Las cuentas
 * creadas por email nunca verificaron el buzón porque GerarAI no envía
 * correo de verificación; las aprobadas ya pasaron la revisión manual.
 *
 * Solo toca approved/sin-status con emailVerified != true. Las cuentas
 * pending/rejected NO se tocan: un email pre-registrado y aún sin aprobar
 * sigue sin poder capturar la identidad OAuth de su dueño.
 *
 * Idempotente. Uso:
 *   MONGODB_URI=... node scripts/mark-approved-email-verified.mjs --dry-run
 *   MONGODB_URI=... node scripts/mark-approved-email-verified.mjs
 */
import mongoose from 'mongoose';

const uri = process.env.MONGODB_URI;
if (!uri) {
    console.error('Falta MONGODB_URI en el entorno.');
    process.exit(1);
}
const dryRun = process.argv.includes('--dry-run');

await mongoose.connect(uri);
try {
    const users = mongoose.connection.db.collection('user');
    const filter = {
        $and: [
            { $or: [{ accountStatus: 'approved' }, { accountStatus: { $exists: false } }] },
            { emailVerified: { $ne: true } },
        ],
    };
    const candidates = await users.countDocuments(filter);
    if (dryRun) {
        console.log(`[dry-run] cuentas aprobadas que quedarían con emailVerified=true: ${candidates}`);
    } else {
        const result = await users.updateMany(filter, { $set: { emailVerified: true } });
        console.log(`cuentas aprobadas marcadas emailVerified: ${result.modifiedCount} (coincidían ${result.matchedCount})`);
    }
    const pending = await users.countDocuments({
        accountStatus: { $in: ['pending', 'rejected'] },
        emailVerified: { $ne: true },
    });
    console.log(`cuentas pending/rejected sin tocar: ${pending}`);
} finally {
    await mongoose.disconnect();
}
