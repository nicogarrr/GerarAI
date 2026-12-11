// jsdom no trae tipos propios y @types/jsdom no está instalado: la
// declaración ambiental basta para que tsc resuelva el import de
// tests/unit/screeners/saved-screens-section.test.tsx (TS7016).
// Si algún día se instala @types/jsdom, este fichero sobra: borrarlo.
declare module 'jsdom';
