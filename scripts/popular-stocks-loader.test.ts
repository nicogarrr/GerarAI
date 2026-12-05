/** Cache compartida del buscador: una rafaga, reintento tras fallo/cierre. */
import assert from "node:assert/strict";
import test from "node:test";

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
const { _resetPopularStocksForTests, loadPopularStocks, warmPopularStocks } = await import("../lib/popular-stocks-loader.ts");

test("aperturas concurrentes comparten UNA llamada al fetcher", async () => {
    _resetPopularStocksForTests();
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        await new Promise((resolve) => setTimeout(resolve, 20));
        return { status: "ok" as const, stocks: [{ symbol: "AAPL" } as never] };
    };
    const [a, b, c] = await Promise.all([
        loadPopularStocks(fetcher),
        loadPopularStocks(fetcher),
        loadPopularStocks(fetcher),
    ]);
    assert.equal(calls, 1);
    assert.equal(a.length, 1);
    assert.equal(b, a); // misma referencia cacheada
    assert.equal(c, a);
});

test("exito cacheado: las aperturas siguientes no refetchean", async () => {
    _resetPopularStocksForTests();
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        return { status: "ok" as const, stocks: [] };
    };
    await loadPopularStocks(fetcher);
    await loadPopularStocks(fetcher); // reabrir: cache, sin fetch
    await loadPopularStocks(fetcher);
    assert.equal(calls, 1);
});

test("abrir-cerrar-reabrir tras FALLO reintenta (no queda muerto)", async () => {
    _resetPopularStocksForTests();
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        if (calls === 1) throw new Error("red caida");
        return { status: "ok" as const, stocks: [] };
    };
    await assert.rejects(loadPopularStocks(fetcher), /red caida/);
    // Reabrir: la promesa fallida se descarto -> reintento real.
    const results = await loadPopularStocks(fetcher);
    assert.equal(calls, 2);
    assert.deepEqual(results, []);
});

test("un fallo no envenena a los listeners concurrentes mas alla del rechazo", async () => {
    _resetPopularStocksForTests();
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        throw new Error("boom");
    };
    await assert.rejects(loadPopularStocks(fetcher));
    await assert.rejects(loadPopularStocks(fetcher));
    assert.equal(calls, 2); // cada apertura reintenta; nada cacheado
});

test("warm: la apertura posterior comparte la rafaga y NO refetchea", async () => {
    _resetPopularStocksForTests();
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        await new Promise((resolve) => setTimeout(resolve, 20));
        return { status: "ok" as const, stocks: [{ symbol: "AAPL" } as never] };
    };
    warmPopularStocks(fetcher); // calentado en idle / intencion
    const results = await loadPopularStocks(fetcher); // abrir: misma promesa en vuelo
    assert.equal(calls, 1);
    assert.equal(results[0].symbol, "AAPL");
    await loadPopularStocks(fetcher); // reabrir: cache
    assert.equal(calls, 1);
});

test("warm: el fallo se traga y la apertura reintenta (nunca queda cacheado)", async () => {
    _resetPopularStocksForTests();
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        if (calls === 1) throw new Error("red caida");
        return { status: "ok" as const, stocks: [] };
    };
    warmPopularStocks(fetcher); // si el fallo no se tragara, el proceso caeria por rechazo sin manejar
    await new Promise((resolve) => setTimeout(resolve, 10));
    const results = await loadPopularStocks(fetcher);
    assert.equal(calls, 2); // reintento real: el fallo no se cacheo
    assert.deepEqual(results, []);
});

test("warm: tras fallo, enfriamiento de 60 s para el calentado; la apertura NO se enfria", async () => {
    _resetPopularStocksForTests();
    let nowMs = 1_000_000;
    const now = () => nowMs;
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        if (calls <= 2) throw new Error("red caida");
        return { status: "ok" as const, stocks: [] };
    };
    warmPopularStocks(fetcher, now); // llamada 1: falla y enfria
    await new Promise((resolve) => setTimeout(resolve, 10));
    nowMs += 5_000;
    warmPopularStocks(fetcher, now); // en enfriamiento: NO llama
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(calls, 1);
    // Abrir no esta enfriado: reintenta de verdad (llamada 2, falla).
    await assert.rejects(loadPopularStocks(fetcher));
    assert.equal(calls, 2);
    nowMs += 60_001;
    warmPopularStocks(fetcher, now); // enfriamiento cumplido: llamada 3, exito
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(calls, 3);
    assert.deepEqual(await loadPopularStocks(fetcher), []); // ya en cache
    assert.equal(calls, 3);
});

test("fallo de proveedor (status error) NO se cachea y reintenta", async () => {
    _resetPopularStocksForTests();
    let calls = 0;
    const fetcher = async () => {
        calls += 1;
        // Proveedor caido con clave configurada: la action devuelve error.
        if (calls === 1) return { status: "error" as const };
        return { status: "ok" as const, stocks: [{ symbol: "MSFT" } as never] };
    };
    await assert.rejects(loadPopularStocks(fetcher), /popular_stocks_fetch_failed/);
    const results = await loadPopularStocks(fetcher);
    assert.equal(calls, 2);
    assert.equal(results[0].symbol, "MSFT");
});
