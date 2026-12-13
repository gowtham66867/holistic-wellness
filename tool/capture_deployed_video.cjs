const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const scenes = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = process.argv[3];
const LIVE = 'https://aayu-stripe-demo-412542191970.asia-south1.run.app/workspace/';
const LOCAL = 'http://127.0.0.1:8765/workspace/';

async function capture(browser, scene, index) {
  const context = await browser.newContext({
    viewport: { width: 1600, height: 850 },
    recordVideo: { dir: out, size: { width: 1600, height: 850 } },
  });
  if (scene.source === 'client' || scene.source === 'coach') {
    const uid = scene.source === 'client' ? 'test-client-01' : 'test-coach-priya';
    await context.addInitScript((user) => sessionStorage.setItem('hw_token', `test:${user}`), uid);
  }
  const page = await context.newPage();
  const start = Date.now();
  const wait = async (ms = 1800) => page.waitForTimeout(ms);
  const go = async (hash) => { await page.goto((scene.source === 'client' || scene.source === 'coach' ? LOCAL : LIVE) + hash); await wait(1900); };
  try {
    if (scene.id === 'arrival') {
      await go('#/signin');
      await page.locator('#googleBtn').waitFor({ state: 'visible', timeout: 12000 });
      await wait(2800);
      await page.locator('#googleBtn').hover();
      await wait(2600);
      await page.locator('a[href="#/plans"]').first().hover();
      await wait(1600);
      await page.locator('[data-preview="Food"]').click();
      await wait(3200);
      await page.locator('[data-preview="Movement"]').click();
    } else if (scene.id === 'daily') {
      await go('#/');
      await page.locator('#guestSleep').fill('7.5');
      await wait(1300);
      await page.locator('#guestMovement').fill('30');
      await wait(1300);
      await page.locator('#guestEnergy').selectOption('4');
      await wait(1200);
      await page.locator('#publicCheckin .btn-primary').click();
      await wait(3400);
      await page.locator('[data-preview="Focus"]').click();
      await wait(3100);
      await page.locator('[data-preview="Sleep"]').click();
      await wait(3100);
      await page.locator('#guestClear').click();
    } else if (scene.id === 'client') {
      await go('#/client');
      await wait(2300);
      await go('#/client/checkin');
      await wait(3600);
      await go('#/client/history');
      await wait(3300);
      await go('#/client/sharing');
      await wait(3600);
      await go('#/client/access');
    } else if (scene.id === 'coach') {
      await go('#/coach');
      await wait(3100);
      await go('#/coach/drafts');
      await wait(3700);
      await go('#/coach/report');
      await wait(3700);
      await go('#/coach');
    } else if (scene.id === 'stripe') {
      await go('#/plans');
      await page.locator('#stripeBuy').waitFor({ state: 'visible', timeout: 12000 });
      await wait(2500);
      await page.locator('#stripeBuy').hover({ force: true });
      await wait(2900);
      await page.evaluate(() => window.scrollBy({ top: 510, behavior: 'smooth' }));
      await wait(4800);
      await page.evaluate(() => window.scrollBy({ top: 590, behavior: 'smooth' }));
      await wait(3800);
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
    } else if (scene.id === 'close') {
      await go('#/');
      await wait(2700);
      await page.locator('#googleBtn').waitFor({ state: 'visible', timeout: 12000 });
      await page.locator('#googleBtn').hover();
      await wait(3000);
      await page.locator('[data-preview="Food"]').click();
      await wait(3000);
      await page.locator('[data-preview="Movement"]').click();
    }
    const remaining = Math.ceil(scene.duration * 1000 + 1300 - (Date.now() - start));
    if (remaining > 0) await wait(remaining);
  } finally {
    const video = page.video();
    await context.close();
    fs.copyFileSync(await video.path(), path.join(out, `raw-${String(index).padStart(2, '0')}.webm`));
  }
}

(async () => {
  const browser = await chromium.launch({
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
    args: ['--no-sandbox', '--disable-extensions'],
  });
  try {
    for (let i = 0; i < scenes.length; i++) {
      console.log(`Capturing ${scenes[i].id} (${i + 1}/${scenes.length})`);
      await capture(browser, scenes[i], i);
    }
  } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
