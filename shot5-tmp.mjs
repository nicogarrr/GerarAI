import { chromium } from 'playwright';
const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 1280, height: 1100 } });
await page.goto('http://127.0.0.1:3100/research/news', { waitUntil: 'domcontentloaded', timeout: 90000 });
const row = page.locator('tr', { hasText: 'Noticia semilla para render de grafo' }).first();
await row.waitFor({ timeout: 60000 });
await page.waitForTimeout(5000); // hidratación tras recompilación en frío
const graph = page.getByText(/Participaciones declaradas en filings 13D\/G/).first();
for (let i = 0; i < 3; i++) {
  await row.locator('summary').click();
  try { await graph.waitFor({ timeout: 20000 }); break; } catch { await row.locator('summary').click(); await page.waitForTimeout(1500); }
}
await graph.scrollIntoViewIfNeeded();
await page.mouse.wheel(0, 420);
await page.waitForTimeout(600);
await page.screenshot({ path: '/home/sandbox/work/graphviz/app3-desktop.png', fullPage: false });
console.log('DESKTOP_OK');
await browser.close();
process.exit(0);
