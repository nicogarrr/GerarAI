import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const chart = readFileSync('components/research/CompanyTechnicalChart.tsx', 'utf8');
describe('gráfico ficha: encaje y lectura', () => {
  it('cabecera con precio, variación del rango y leyenda de líneas', () => {
    assert.match(chart, /rangeChange/);
    assert.match(chart, /priceLines\.map/);
    assert.match(chart, /data-testid="chart-readout"/);
    assert.match(chart, /subscribeCrosshairMove/);
  });
  it('eje compacto, autoescala capada y zoom preservado', () => {
    assert.match(chart, /axisTick/);
    assert.match(chart, /span \* 0\.25/);
    assert.match(chart, /fitKey\.current === nextFitKey/);
  });
  it('Simple sin pivotes/volumen/marcadores y aside solo 2xl', () => {
    assert.match(chart, /const chartLevels = !isSimple && readingCurrency === visibleCurrency && \['1D', '5D', '1M', '6M'\]\.includes\(range\) \? levels : \[\]/);
    assert.match(chart, /markers=\{showMarkers && !isSimple \? markers : \[\]\}/);
    assert.match(chart, /<MobileCollapse inset title=\{t\('research\.chart\.reading'\)\}><aside/);
    assert.match(chart, /simple \? \[\] : bars\.flatMap/);
    assert.match(chart, /2xl:grid-cols-\[minmax\(0,1fr\)_320px\]/);
    assert.match(chart, /h-\[340px\][^"]*sm:h-\[440px\] xl:h-\[520px\]/);
  });
});
