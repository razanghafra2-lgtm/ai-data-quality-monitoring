// Capture screenshots of the running app.
// Usage: streamlit run app.py   (port 8501), then:  node scripts/take_screenshots.js [baseUrl]
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');

const BASE = process.argv[2] || 'http://localhost:8501';
const OUT = path.join(__dirname, '..', 'screenshots');
fs.mkdirSync(OUT, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function settle(page, extra = 1500) {
  await page.waitForLoadState('networkidle');
  for (let i = 0; i < 120; i++) {
    if ((await page.locator('[data-testid="stStatusWidget"]').count()) === 0) break;
    await sleep(500);
  }
  await sleep(extra);
}
async function shot(page, name, fullPage = true) {
  await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage });
  console.log('saved', name);
}
async function go(page, link) {
  await page.getByRole('link', { name: link, exact: true }).click();
  await settle(page);
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto(`${BASE}/?demo=customers`);
  await settle(page, 3000);
  await shot(page, '01_data_sources');
  const pages = [['Executive Dashboard', '02_executive_dashboard'], ['Data Profile', '03_data_profile'],
    ['Issues & Insights', '04_issues_insights'], ['Rules & Scoring', '05_rules_scoring'],
    ['History & Trends', '09_history_trends'], ['Methodology', '10_methodology']];
  for (const [link, name] of pages) { await go(page, link); await shot(page, name); }
  await go(page, 'Cleaning Studio');
  await page.getByRole('button', { name: 'Apply to a copy' }).click();
  await settle(page, 3000);
  await shot(page, '06_cleaning_studio');
  await go(page, 'AI Assistant');
  await page.getByText("Why is my dataset's quality score low?", { exact: true }).last().click();
  await settle(page, 2000);
  await page.getByText("Summarize the dataset's quality for management.", { exact: true }).last().click();
  await settle(page, 2000);
  await shot(page, '07_ai_assistant');
  await go(page, 'Reports');
  await shot(page, '08_reports');
  await go(page, 'Executive Dashboard');
  await page.getByText('العربية').click();
  await settle(page, 2500);
  await shot(page, '11_dashboard_arabic', false);
  // error handling: upload a disguised binary file
  await page.getByText('English').click(); await settle(page);
  await go(page, 'Data Sources');
  await page.locator('input[type="file"]').first().setInputFiles({ name: 'payload.csv', mimeType: 'text/csv',
    buffer: Buffer.from([0x4d, 0x5a, 0x00, 0x00, 0x90, 0x00, 0x03]) });
  await settle(page, 2000);
  await page.getByRole('button', { name: 'Run quality assessment' }).click();
  await settle(page, 2000);
  await shot(page, '12_upload_rejected', false);
  console.log('console errors:', errors.length ? errors.slice(0, 5) : 'none');
  await browser.close();
})();
