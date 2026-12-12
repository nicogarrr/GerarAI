import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
const source=readFileSync('components/brain/GlobalBrain.tsx','utf8') + '\n' + readFileSync('components/brain/GlobalBrainPanel.tsx','utf8');
test('mobile brain clears BottomNav and uses full flat icon without shell',()=>{
 // En movil el Cerebro vive en la cabecera (HeaderBrainButton) y la burbuja
 // flotante es solo de escritorio: hidden + md:flex, esquina inferior.
 assert.ok(source.includes('hidden items-center gap-2'));
 assert.ok(source.includes('md:flex'));
 assert.ok(source.includes('bottom-[calc(1rem+env(safe-area-inset-bottom))]'));
 assert.ok(readFileSync('components/layout/BottomNav.tsx','utf8').includes('HeaderBrainButton'));
 assert.ok(source.includes('shadow-none bg-transparent hover:bg-transparent'));
 assert.ok(!source.split('// Burbuja fija:')[1].split('// Panel:')[0].includes('bg-indigo-600'));
 assert.ok(source.includes('h-12 w-12 p-0'));
 assert.ok(source.includes('h-12 w-12 shrink-0 object-contain'));
 assert.ok(!source.split('// Burbuja fija:')[1].split('// Panel:')[0].includes('bg-white'));
});
test('panel header shows the flat logo with no white disk',()=>{
 assert.ok(!source.includes('rounded-full bg-white'));
 assert.ok(source.includes('<BrainGlassesIcon className="h-8 w-8 shrink-0 object-contain sm:h-9 sm:w-9" />'));
});
