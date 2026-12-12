# Tesis verificada con Lean 4

Sello «aritmética y lógica verificadas, supuestos a la vista» para una
versión de tesis publicada. Lean prueba la coherencia interna
(probabilidades suman 100 %, valor esperado cuadra, invalidación se
deriva de las reglas medibles); **no** prueba que los supuestos sean
verdaderos. Nunca se presenta como «tesis verdadera».

## Fases (todas tras flag apagado)

1. **Sello** (`THESIS_LEAN_SEAL_ENABLED`): al publicar, job que genera el
   `.lean` desde la estructura persistida y lo compila; sello en ficha y
   PDF solo si compila, con hash y fecha. Si no compila, sin sello y
   motivo interno; la publicación sigue.
2. **Puerta** (`THESIS_LEAN_GATE_ENABLED`): una versión que no compila no
   se publica. La identidad de evidencia (hash de escenarios, esperado y
   reglas) hace que un aviso cerrado no reaparezca con la misma evidencia.
3. **Supuestos rivales**: cada experto formaliza su conjunto alternativo
   compilado aparte; el disenso se muestra, nunca se mezcla en silencio.

## Toolchain reproducible

Lean 4.36 sin Mathlib (la aritmética de la tesis es entera: céntimos y
por mil; el núcleo basta).

```bash
curl https://elan.lean-lang.org -sSf | sh -s -- -y --default-toolchain leanprover/lean4:v4.36.0
export PATH="$HOME/.elan/bin:$PATH"
lean --version
```

Coste medido 2026-12-12 en la máquina de desarrollo bajo carga:
primera instalación 11,5 min y ~2,7 GB en `~/.elan`; compilar una tesis
~0,7 s de CPU (pared mayor con la máquina saturada; timeout del job
120 s). En producción solo se activa si la VM lo aguanta sin degradar
readiness; sin binario `lean`, la verificación devuelve no compilado
con motivo y no hay sello (fail-closed). `THESIS_LEAN_BIN` permite
apuntar a un binario concreto.

## Código

- Generador y verificación: `data-engine/app/services/thesis_lean.py`
- Tests (tesis dorada Inditex, supuesto roto, rival): `data-engine/tests/test_thesis_lean.py`
