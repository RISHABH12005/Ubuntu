import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
const exec = promisify(execFile);

const browser = await chromium.launch({headless: false});
const context = await browser.newContext({
  viewport: {width: 1440, height: 960},
  httpCredentials: {username: 'test', password: 'smoke-test-only'},
});
const page = await context.newPage();
async function showDock(page) {
  if (!(await page.locator('#bar').isVisible())) await page.locator('#reveal').click();
  await page.locator('#bar').waitFor({state:'visible'});
}
const errors = [];
const failures = [];
const timings = [];
page.on('pageerror', error => errors.push(error.message));
page.on('dialog', dialog => dialog.accept());
await mkdir('desktop-screenshots', {recursive: true});
// These applications run only inside the disposable CI container.
const visualApps = {
  kde: [['files','dolphin','dolphin'],['settings','systemsettings','systemsettings|systemsettings5']],
  gnome: [['files','nautilus','nautilus|org.gnome.Nautilus'],['settings','gnome-control-center','gnome-control-center|org.gnome.Settings']],
  xfce: [['files','thunar','thunar'],['settings','xfce4-settings-manager','xfce4-settings-manager|Xfce4-settings-manager']],
};
async function captureNativeApps(desktop,page) {
  const userHome='/home/vscode';
  const desktopName={kde:'KDE',gnome:'ubuntu:GNOME',xfce:'XFCE'}[desktop];
  const base=['exec','-u','vscode','-e','DISPLAY=:1','-e','XAUTHORITY='+userHome+'/.local/state/ubuntu-desktop/Xauthority','-e','XDG_RUNTIME_DIR='+userHome+'/.local/state/ubuntu-desktop/runtime','-e','XDG_CURRENT_DESKTOP='+desktopName,'-e','XDG_SESSION_TYPE=x11','-e','XDG_CONFIG_HOME='+userHome+'/.config/ubuntu-desktop-profiles/'+desktop,'-e','XDG_CACHE_HOME='+userHome+'/.cache/ubuntu-desktop-profiles/'+desktop,'-e','XDG_DATA_DIRS=/opt/desktop/scoped-data/'+desktop+':/usr/local/share:/usr/share','-e','XDG_CONFIG_DIRS='+(desktop==='kde'?'/usr/share/kubuntu-default-settings/kf5-settings:/etc/xdg':'/etc/xdg'),'ubuntu-smoke'];
  const xdo=async(...args)=>(await exec('docker',[...base,'xdotool',...args],{timeout:10000})).stdout.trim();
  for(const [role,app,cls] of visualApps[desktop]){
    let window;
    try{
      await exec('docker',[...base.slice(0,1),'-d',...base.slice(1),'dbus-run-session','--',app],{timeout:10000});
      const deadline=Date.now()+35000;
      while(Date.now()<deadline&&!window){
        try{window=(await xdo('search','--onlyvisible','--class',cls)).split('\n').filter(Boolean).at(-1);}catch{}
        if(!window)await new Promise(resolve=>setTimeout(resolve,300));
      }
      assert.ok(window, desktop+' '+role+' did not open for visual check');
      await xdo('windowactivate','--sync',window);
      await xdo('windowsize',window,'900','650');
      await xdo('windowmove',window,'90','80');
      await page.waitForTimeout(1200);
      await page.screenshot({path:'desktop-screenshots/'+desktop+'-'+role+'.png'});
      console.log(desktop+': captured real native '+role+' screen');
    }finally{if(window){try{await xdo('windowclose',window);}catch{}}}
  }
}


try {
  await page.goto('http://127.0.0.1:6080/');
  await page.getByRole('heading', {name: 'Choose your desktop.'}).waitFor();
  await page.locator('.desktop-logo svg').first().waitFor();
  assert.equal(await page.locator('.desktop-logo svg').count(), 3);
  assert.equal(await page.locator('button.card').count(), 3);
  assert.equal(await page.evaluate(()=>getComputedStyle(document.documentElement).colorScheme),'dark');
  assert.equal(await page.locator('.card .launch button').count(), 0);
  assert.equal(await page.locator('.card-state', {hasText: 'Available'}).count(), 0);
  await page.locator('.brand-mark img').waitFor({state:'visible'});
  assert.ok(await page.locator('.brand-mark img').evaluate(img=>img.complete && img.naturalWidth>0), 'official logo image did not render');
  for (const [width,height] of [[1948,1112],[1440,960],[900,650],[390,844]]) {
    await page.setViewportSize({width,height});
    const layout=await page.evaluate(() => {
      const cards=[...document.querySelectorAll('.card')].map(b=>b.getBoundingClientRect());
      return {scroll:document.documentElement.scrollWidth,viewport:innerWidth,
        left:cards[0].left,right:innerWidth-cards.at(-1).right,
        buttons:cards.every(b=>b.width>0 && b.height>0)};
    });
    assert.ok(layout.scroll<=layout.viewport, 'chooser horizontal overflow at '+width);
    assert.ok(layout.buttons, 'chooser cards not visible at '+width);
    if(width>=1440) assert.ok(layout.left<100 && layout.right<100,'excessive chooser side space at '+width);
  }
  await page.setViewportSize({width:1440,height:960});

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
    await captureNativeApps(desktop,page);
    await canvas.click({position:{x: 150, y: 150}});
    await page.keyboard.press('Escape');
    await showDock(page);
    await page.screenshot({path:'desktop-screenshots/'+desktop+'-dock.png'});
    const dockBounds = await page.locator('#bar').boundingBox();
    const viewportBounds = await page.locator('#viewer').boundingBox();
    assert.ok(dockBounds && viewportBounds);
    assert.ok(Math.abs(dockBounds.x + dockBounds.width/2 - viewportBounds.x - viewportBounds.width/2)<2, 'dock not centered');
    assert.ok(dockBounds.width < viewportBounds.width - 12, 'dock spans entire viewer');
    const displayBefore=await page.locator('#screen').boundingBox();
    await page.mouse.move(viewportBounds.x+viewportBounds.width/2, viewportBounds.y+viewportBounds.height/2);
    await page.locator('#reveal').waitFor({state:'visible',timeout:10000});
    assert.deepEqual(await page.locator('#screen').boundingBox(),displayBefore,'auto-hide resized remote screen');
    assert.equal(await page.locator('#view-status').textContent(),'Connected');
    await page.screenshot({path:'desktop-screenshots/'+desktop+'-dock-hidden.png'});
    await showDock(page);

    // Fullscreen and toolbar states must not interrupt the remote session.
    const fullscreenStart=Date.now();
    await page.locator('#fullscreen').click();
    await page.waitForFunction(()=>document.fullscreenElement===document.querySelector('#viewer'),null,{timeout:10000});
    await page.getByRole('button',{name:'Exit fullscreen'}).waitFor();
    await page.locator('#hide-bar').click();
    await page.locator('#reveal').waitFor({state:'visible'});
    assert.equal(await page.locator('#bar').isVisible(),false);
    const revealBounds=await page.locator('#reveal').boundingBox();
    const viewerBounds=await page.locator('#viewer').boundingBox();
    assert.ok(revealBounds && viewerBounds);
    assert.ok(Math.abs(revealBounds.x+revealBounds.width/2-viewerBounds.x-viewerBounds.width/2)<2, 'reveal handle not centered');
    assert.ok(revealBounds.width<=56 && revealBounds.height<=34, 'reveal handle too large');
    assert.equal(await page.locator('#reveal').getAttribute('aria-label'),'Show toolbar');

    await page.locator('#reveal').click();
    await page.locator('#bar').waitFor({state:'visible'});
    await page.keyboard.press('Alt+Shift+H');
    await page.locator('#reveal').waitFor({state:'visible'});
    await page.keyboard.press('Alt+Shift+H');
    await page.locator('#bar').waitFor({state:'visible'});

    await page.locator('#fullscreen').click();
    await page.waitForFunction(()=>document.fullscreenElement===null,null,{timeout:10000});
    await page.locator('#view-status').filter({hasText:/^Connected$/}).waitFor({state:'attached'});
    const fullscreenMs=Date.now()-fullscreenStart;
    // Reflow at a narrower viewport, test actual-size and fit display controls.
    await page.setViewportSize({width:900,height:650});
    await showDock(page);
    await page.locator('#display-mode').selectOption('fit');
    await page.locator('#screen canvas').first().waitFor({state:'visible'});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.screenshot({path:'desktop-screenshots/'+desktop+'-compact.png'});
    await showDock(page);
    await page.locator('#display-mode').selectOption('native');
    await page.locator('#display-mode').selectOption('auto');
    await page.setViewportSize({width:1440,height:960});

    // The direct back button must safely exit fullscreen too.
    await showDock(page);
    await page.locator('#fullscreen').click();
    await page.waitForFunction(()=>document.fullscreenElement===document.querySelector('#viewer'),null,{timeout:10000});
    await page.locator('#back').click();
    await page.waitForFunction(()=>document.fullscreenElement===null && document.querySelector('#viewer').hidden,null,{timeout:10000});
    const reconnectStart=Date.now();
    await page.locator(`[data-desktop="${desktop}"]`).click();
    await page.locator('#view-status').filter({hasText:/^Connected$/}).waitFor({state:'attached',timeout:30000});
    timings.push({desktop,renderMs,fullscreenMs,reconnectMs:Date.now()-reconnectStart});
    await showDock(page);
    await page.locator('#back').click();
    console.log(`${desktop}: browser rendered real pixels, input sent, fullscreen/auto-hide/reconnect/viewport checks successful`);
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
