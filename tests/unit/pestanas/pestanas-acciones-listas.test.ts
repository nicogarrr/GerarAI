import { describe, expect, it } from "vitest";

import {
    MAX_PESTANAS,
    anadirTicker,
    crearPestana,
    deserializarPestanas,
    eliminarPestana,
    moverPestana,
    normalizarTicker,
    pestanasEnabled,
    quitarTicker,
    renombrarPestana,
    serializarPestanas,
    type Pestana,
} from "@/lib/pestanas-acciones-listas";

const base: Pestana[] = [
    { id: "1", tipo: "accion", titulo: "Inditex", tickers: ["ITX.MC"] },
    { id: "2", tipo: "lista", titulo: "Dividendos", tickers: ["IBE.MC", "REP.MC"] },
];

describe("pestañas de acciones y listas", () => {
    it("encendidas por defecto; se apagan con 0/false/off", () => {
        expect(pestanasEnabled({})).toBe(true);
        expect(pestanasEnabled({ NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS: "1" })).toBe(true);
        expect(pestanasEnabled({ NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS: "true" })).toBe(true);
        expect(pestanasEnabled({ NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS: "0" })).toBe(false);
        expect(pestanasEnabled({ NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS: "false" })).toBe(false);
        expect(pestanasEnabled({ NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS: "off" })).toBe(false);
    });

    it("normaliza tickers y rechaza los imposibles", () => {
        expect(normalizarTicker(" itx.mc ")).toBe("ITX.MC");
        expect(normalizarTicker("")).toBeNull();
        expect(normalizarTicker("con espacios")).toBeNull();
        expect(normalizarTicker("DEMASIADOLARGOPARAELREGEX")).toBeNull();
    });

    it("crear exige título único, id nuevo y tickers según tipo", () => {
        expect(crearPestana(base, { id: "3", tipo: "lista", titulo: "dividendos", tickers: ["SAN.MC"] })).toBe(base);
        expect(crearPestana(base, { id: "1", tipo: "lista", titulo: "Otra", tickers: ["SAN.MC"] })).toBe(base);
        expect(crearPestana(base, { id: "3", tipo: "accion", titulo: "Dos", tickers: ["A", "B"] })).toBe(base);
        expect(crearPestana(base, { id: "3", tipo: "lista", titulo: "Vacía", tickers: [] })).toBe(base);
        const creadas = crearPestana(base, {
            id: "3", tipo: "lista", titulo: "Crecimiento", tickers: ["nvda", "NVDA", "msft"],
        });
        expect(creadas).toHaveLength(3);
        expect(creadas[2].tickers).toEqual(["NVDA", "MSFT"]);
        expect(base).toHaveLength(2);
    });

    it("respeta el límite de pestañas", () => {
        let pestanas: Pestana[] = [];
        for (let i = 0; i < MAX_PESTANAS + 3; i += 1) {
            pestanas = crearPestana(pestanas, {
                id: String(i), tipo: "lista", titulo: `Lista ${i}`, tickers: ["AAA"],
            });
        }
        expect(pestanas).toHaveLength(MAX_PESTANAS);
    });

    it("renombrar, eliminar y mover acotan en la frontera", () => {
        expect(renombrarPestana(base, "1", "Dividendos")).toBe(base);
        expect(renombrarPestana(base, "1", "  ITX  ")[0].titulo).toBe("ITX");
        expect(eliminarPestana(base, "1")).toHaveLength(1);
        expect(moverPestana(base, "2", -10).map((p) => p.id)).toEqual(["2", "1"]);
        expect(moverPestana(base, "1", 99).map((p) => p.id)).toEqual(["2", "1"]);
        expect(moverPestana(base, "no-existe", 0)).toBe(base);
    });

    it("añadir ticker solo a listas y sin duplicar", () => {
        expect(anadirTicker(base, "1", "SAN.MC")[0].tickers).toEqual(["ITX.MC"]);
        expect(anadirTicker(base, "2", "ibe.mc")[1].tickers).toEqual(["IBE.MC", "REP.MC"]);
        expect(anadirTicker(base, "2", "san.mc")[1].tickers).toEqual(["IBE.MC", "REP.MC", "SAN.MC"]);
    });

    it("serializar y recuperar; lo corrupto vuelve vacío", () => {
        expect(deserializarPestanas(serializarPestanas(base))).toEqual(base);
        expect(deserializarPestanas(null)).toEqual([]);
        expect(deserializarPestanas("{roto")).toEqual([]);
        expect(deserializarPestanas('{"a":1}')).toEqual([]);
        expect(deserializarPestanas('[{"id":1},null,{"id":"9","tipo":"lista","titulo":"Ok","tickers":["AAA"]}]'))
            .toEqual([{ id: "9", tipo: "lista", titulo: "Ok", tickers: ["AAA"] }]);
    });
    it("quita un símbolo de una lista sin tocar las pestañas de acción", () => {
        const resultado = quitarTicker(base, "2", " ibe.mc ");
        expect(resultado[1].tickers).toEqual(["REP.MC"]);
        expect(quitarTicker(base, "1", "ITX.MC")).toEqual(base);
        expect(quitarTicker(base, "2", "no válido!")).toEqual(base);
    });

    it("conserva una lista que se vació, permite rellenarla y respeta su eliminación explícita", () => {
        const sinSimbolos = quitarTicker(quitarTicker(base, "2", "IBE.MC"), "2", "REP.MC");
        expect(sinSimbolos[1]).toEqual({ ...base[1], tickers: [] });
        const recargadas = deserializarPestanas(serializarPestanas(sinSimbolos));
        expect(recargadas).toEqual(sinSimbolos);
        const conOtraAccion = anadirTicker(recargadas, "2", " san.mc ");
        expect(conOtraAccion[1]).toEqual({ ...base[1], tickers: ["SAN.MC"] });
        expect(deserializarPestanas(serializarPestanas(eliminarPestana(recargadas, "2")))).toEqual([base[0]]);
    });

    it("solo recupera listas explícitamente vacías: una acción sin símbolo o datos inválidos no valen", () => {
        const vacia = { ...base[1], tickers: [] };
        expect(crearPestana([], vacia)).toEqual([]);
        const datos = [
            { ...base[0], tickers: [] },
            { ...vacia, tickers: ["", "no válido"] },
            { ...vacia, tickers: null },
            { ...vacia, tickers: [null] },
            { ...vacia, titulo: "  " },
            { ...vacia, id: "" },
        ];
        expect(deserializarPestanas(JSON.stringify(datos))).toEqual([]);
    });

    it("respeta ids, nombres, orden y límite también al restaurar listas vacías", () => {
        const listas = Array.from({ length: MAX_PESTANAS + 1 }, (_, i) => ({
            ...base[1], id: String(i), titulo: "Lista " + i, tickers: [],
        }));
        const entradas = [
            listas[0],
            { ...listas[0], titulo: "Otro título" },
            { ...listas[0], id: "duplicado", titulo: " lista 0 " },
            ...listas.slice(1),
        ];
        expect(deserializarPestanas(serializarPestanas(entradas))).toEqual(listas.slice(0, MAX_PESTANAS));
    });
});
