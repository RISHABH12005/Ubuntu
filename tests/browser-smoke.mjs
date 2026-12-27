import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';

const browser = await chromium.launch({headless: true});
const context = await browser.newContext({
  viewport: {width: 1440, height: 960},
  httpCredentials: {username: 'test', password: 'smoke-test-only'},
});
const page = await context.newPage();
const errors = [];
const failures = [];
const timings = [];
page.on('pageerror', error => errors.push(error.message));
page.on('dialog', dialog => dialog.accept());
await mkdir('desktop-screenshots', {recursive: true});

try {
  await page.goto('http://127.0.0.1:6080/');
  await page.getByRole('heading', {name: 'Choose your desktop.'}).waitFor();
  await page.locator('.desktop-logo svg').first().waitFor();
  assert.equal(await page.locator('.desktop-logo svg').count(), 3);
  await page.screenshot({path:'desktop-screenshots/portal.png'});
  const mobile=await context.newPage();
  await mobile.setViewportSize({width:390,height:844});
  await mobile.goto('http://127.0.0.1:6080/');
  await mobile.locator('.card').last().waitFor();
  assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await mobile.screenshot({path:'desktop-screenshots/portal-mobile.png',fullPage:true});
  await mobile.close();
  await page.goto('http://127.0.0.1:6080/?desktop=unknown');
  await page.getByRole('heading', {name: 'Choose your desktop.'}).waitFor();
  assert.equal(await page.locator('#viewer').isVisible(), false);
  for (const desktop of ['xfce', 'kde', 'gnome']) {
    try {
    // Verify the authenticated direct launch URL, not just the selector button.
    const started=Date.now();
    await page.goto(`http://127.0.0.1:6080/?desktop=${desktop}`);
    await page.locator('#view-status').filter({hasText:/^Connected$/}).waitFor({timeout: 120000});
    const canvas = page.locator('#screen canvas').first();
    await canvas.waitFor({state:'visible', timeout: 30000});
    // Wait for actual decoded framebuffer pixels, not just the RFB handshake.
    await page.waitForFunction(() => {
      const canvas = document.querySelector('#screen canvas');
      if (!canvas || canvas.width < 640 || canvas.height < 480) return false;
      const ctx = canvas.getContext('2d');
      const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      const colors = new Set();
      for (let i = 0; i < pixels.length; i += 4 * 211) {
        colors.add((pixels[i] << 16) | (pixels[i+1] << 8) | pixels[i+2]);
        if (colors.size > 32) return true;
      }
      return false;
    }, null, {timeout: 30000});
    const renderMs=Date.now()-started;
    await page.waitForTimeout(6000);
    assert.equal(await page.locator('#view-status').textContent(), 'Connected');
    assert.equal(await page.evaluate(async () => (await (await fetch('/api/status')).json()).desktop), desktop);
    await page.screenshot({path:`desktop-screenshots/${desktop}.png`});
    await canvas.click({position:{x: 150, y: 150}});
    await page.keyboard.press('Escape');
    await page.locator('#back').click();
    const reconnectStart=Date.now();
    await page.locator(`[data-desktop="${desktop}"]`).click();
    await page.locator('#view-status').filter({hasText:/^Connected$/}).waitFor({timeout:30000});
    timings.push({desktop,renderMs,reconnectMs:Date.now()-reconnectStart});
    await page.locator('#back').click();
    console.log(`${desktop}: browser rendered real pixels, input sent, reconnect successful`);
    } catch (error) {
      failures.push(`${desktop}: ${error.message}`);
      await page.screenshot({path:`desktop-screenshots/${desktop}-failure.png`});
      await page.reload();
    }
  }
  await writeFile('desktop-screenshots/timings.json',JSON.stringify(timings,null,2));
  console.log('CI browser startup/reconnect timing (ms):',JSON.stringify(timings));
  assert.deepEqual([...failures, ...errors], []);
} finally {
  await browser.close();
}
