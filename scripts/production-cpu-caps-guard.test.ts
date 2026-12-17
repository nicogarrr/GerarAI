import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = readFileSync('docker-compose.prod.yml', 'utf8');

function serviceBlock(compose: string, service: string): string {
    const start = compose.indexOf(`\n  ${service}:\n`);
    assert.ok(start >= 0, `production service ${service} must exist`);
    const rest = compose.slice(start + 1);
    const nextBlock = /\n(?:  [a-z][\w-]*:|[a-z][\w-]*:)/.exec(rest);
    return nextBlock ? rest.slice(0, nextBlock.index) : rest;
}

function limits(service: string, compose = source): string {
    const block = serviceBlock(compose, service);
    const deploy = block.indexOf('    deploy:');
    assert.ok(deploy >= 0, 'deploy resource limits must exist');
    return block.slice(deploy).split('\n').filter((line) => !line.trimStart().startsWith('#')).join('\n');
}

function assertKnowledgeBudget(compose: string): void {
    const block = serviceBlock(compose, 'worker-knowledge');
    const deploy = limits('worker-knowledge', compose);
    const replicas = /^      replicas: (\d+)$/m.exec(deploy);
    const cpu = /^        limits:\s*\n          cpus: "(\d+\.\d+)"$/m.exec(deploy);
    assert.ok(replicas && cpu, 'knowledge replica count and CPU cap must be explicit');
    assert.ok(Number(replicas[1]) * Number(cpu[1]) <= 2, 'knowledge must not exceed 2 aggregate CPU');
    assert.equal(Number(replicas[1]), 2, 'knowledge must declare two replicas');
    assert.equal(Number(cpu[1]), 1, 'knowledge must cap each replica at one CPU');
    assert.match(deploy, /^          memory: 4G$/m);
    const environment = /^    environment:\s*\n((?:      [^\n]*\n)*)/m.exec(block)?.[1] ?? '';
    assert.match(environment, /^      FASTEMBED_DENSE_THREADS: "1"$/m, 'knowledge must use one dense ONNX thread');
}

test('production backend and default worker preserve measured CPU caps and memory', () => {
    assert.match(limits('backend'), /limits:\s*\n\s*cpus: "2\.00"\s*\n\s*memory: 5376M/);
    // Worker default: 1G desde 12-dic-2026 (optimizacion VM medida: pico
    // cgroup 316 MiB y uso 274 MiB con 4 hilos I/O-bound; los 4G de
    // 2026-10-31 ya no se justifican y financian postgres/alerts).
    assert.match(limits('worker'), /limits:\s*\n\s*cpus: "0\.75"\s*\n\s*memory: 1G/);
    // Carril dedicado de prices (frescura intradia 15 min sin el backlog de default).
    assert.match(limits('worker-prices'), /limits:\s*\n\s*cpus: "0\.75"\s*\n\s*memory: 640M/);
    // A24-6 (2026-12-12, deploy 267d3090, 23 min tras arranque): throttling
    // cgroup medido alerts 107 s (cap 0.75), prices 84 s y yahoo 41 s (cap
    // 0.50) con load host 1,1/4 OCPU: el techo, no el host, frena. Caps CPU
    // son techos, no reservas; memoria intacta (suma guard sin cambio).
    assert.match(limits('worker-alerts'), /limits:\s*\n\s*cpus: "1\.00"\s*\n\s*memory: 768M/);
    assert.match(limits('worker-yahoo'), /limits:\s*\n\s*cpus: "0\.75"\s*\n\s*memory: 384M/);
    // 17-dic: dos réplicas con cuota de 1,00 y un hilo ONNX cada una;
    // volver a 2,50 por réplica deja 5 CPU de techo para un host de 4.
    assertKnowledgeBudget(source);
    const knowledge = serviceBlock(source, 'worker-knowledge');
    const mutate = (before: string, after: string) => {
        const changed = knowledge.replace(before, after);
        assert.notEqual(changed, knowledge, 'negative control must change the knowledge block');
        return source.replace(knowledge, changed);
    };
    assert.throws(() => assertKnowledgeBudget(mutate('cpus: "1.00"', 'cpus: "2.50"')), /2 aggregate CPU/);
    assert.throws(() => assertKnowledgeBudget(mutate('replicas: 2', 'replicas: 3')), /2 aggregate CPU/);
    assert.throws(() => assertKnowledgeBudget(mutate('FASTEMBED_DENSE_THREADS: "1"', 'FASTEMBED_DENSE_THREADS: "2"')), /one dense ONNX thread/);
    assert.throws(() => assertKnowledgeBudget(mutate('memory: 4G', 'memory: 8G')), /memory: 4G/);
    // The setting appearing in another service should not satisfy this guard.
    const misplaced = mutate('      FASTEMBED_DENSE_THREADS: "1"\n', '');
    const worker = serviceBlock(misplaced, 'worker');
    const workerWithSetting = worker.replace('    environment:\n', '    environment:\n      FASTEMBED_DENSE_THREADS: "1"\n');
    assert.notEqual(workerWithSetting, worker);
    assert.throws(() => assertKnowledgeBudget(misplaced.replace(worker, workerWithSetting)), /one dense ONNX thread/);
});

test('default worker does not overlap evidence scans', () => {
    // El solape de escaneos pesados lo impide la coalescencia de encolado
    // (#3677: una copia en vuelo por job); los hilos extra (defecto 4,
    // medido I/O-bound: CPU 0,17 % con 8.709 pendientes) solo paralelizan
    // esperas HTTP. prices va en su propio carril (worker-prices).
    assert.ok(source.includes('"--threads", "${WORKER_THREADS:-4}", "-Q", "default"'));
    assert.ok(!source.includes('"-Q", "default", "prices"'), 'prices fuera del carril default');
});

function assertGlobalMemoryBudget(compose: string): void {
    const memory = [...compose.matchAll(/^          memory: ([0-9]+)([MG])$/gm)];
    assert.ok(memory.length >= 20, 'all production service limits must be counted');
    // A22: en la misma VM viven tambien el frontend (mem_limit en
    // docker-compose.frontend.yml) y worker-ibkr-sync
    // (docker-compose.ibkr-sync.yml, activo en prod pese al "opt-in" de su
    // cabecera). El guard anterior solo sumaba docker-compose.prod.yml
    // (23232 MiB) y la suma real era 25664 MiB > host de 23972 MiB sin que
    // ningun guard lo viera. Tras el rebalanceo medido de A22 (alerts y
    // scheduler por encima de su uso vivo; qdrant/externa/documents/kpis y
    // frontend recortados a su uso) la suma de los tres compose era
    // 24576 MiB; con Caddy 64M->256M (fluidez, #8243: TLS+zstd de todo el
    // trafico con 0,10 CPU se encolaba) era 28864 MiB. El rebalanceo
    // medido de la VM (#8347, aplicado en vivo y verificado readiness
    // 7/7 oom=0) la deja en 23232 MiB, ya bajo el host de 23972 MiB sin
    // overcommit; el techo del guard se conserva en 28864 MiB como
    // trinquete y cualquier aumento sigue exigiendo compensar. Antes el
    // overcommit era de 796 MiB (3,3 %) sobre el host, cubierto por
    // la swap de 4 GiB y por que los limites son techos, no reservas (uso
    // simultaneo medido ~6 GiB). El techo es esa suma exacta: cualquier
    // aumento exige compensar o subirlo con medida.
    // Este guard evita crecimiento no presupuestado; no sustituye medir
    // el consumo simultaneo ni garantiza capacidad operativa. Tampoco ve
    // los limites VIVOS divergentes del compose (docker update / clones de
    // deploy): eso se audita contra la VM, no en este test.
    const frontend = readFileSync('docker-compose.frontend.yml', 'utf8');
    const ibkr = readFileSync('docker-compose.ibkr-sync.yml', 'utf8');
    const frontendMatch = /mem_limit: ([0-9]+)([mg])/.exec(frontend);
    assert.ok(frontendMatch, 'frontend mem_limit must exist and be counted');
    const ibkrMemory = [...ibkr.matchAll(/^          memory: ([0-9]+)([MG])$/gm)];
    assert.ok(ibkrMemory.length >= 1, 'ibkr-sync limit must be counted');
    // Las replicas multiplican el limite de su servicio: la suma por
    // servicio no veia la segunda replica de worker-knowledge.
    const replicaExtra = [...compose.matchAll(/replicas: (\d+)[\s\S]*?memory: ([0-9]+)([MG])/g)]
        .reduce((sum, match) => sum + (Number(match[1]) - 1) * Number(match[2]) * (match[3] === 'G' ? 1024 : 1), 0);
    const total = memory.reduce((sum, match) => sum + Number(match[1]) * (match[2] === 'G' ? 1024 : 1), 0)
        + replicaExtra
        + Number(frontendMatch[1]) * (frontendMatch[2] === 'g' ? 1024 : 1)
        + ibkrMemory.reduce((sum, match) => sum + Number(match[1]) * (match[2] === 'G' ? 1024 : 1), 0);
    assert.ok(total <= 28864, `stack memory ${total} MiB exceeds 28864 MiB`);
}

test('global memory budget holds and rejects unbudgeted growth', () => {
    assertGlobalMemoryBudget(source);
    const mutant = source.replace('memory: 5376M', 'memory: 8G');
    assert.notEqual(mutant, source, 'negative control must mutate backend limit');
    assert.throws(() => assertGlobalMemoryBudget(mutant), /stack memory 31552 MiB exceeds 28864 MiB/);
    const knowledge = serviceBlock(source, 'worker-knowledge');
    const thirdReplica = knowledge.replace('replicas: 2', 'replicas: 3');
    assert.notEqual(thirdReplica, knowledge);
    assert.throws(() => assertGlobalMemoryBudget(source.replace(knowledge, thirdReplica)), /stack memory \d+ MiB exceeds 28864 MiB/);
});
