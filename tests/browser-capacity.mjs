import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { freemem, totalmem } from 'node:os';
const exec=promisify(execFile);
const base='http://127.0.0.1:6080';
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const maxViewers=Number(process.env.MAX_VIEWERS||8);
const soakSeconds=Number(process.env.SOAK_SECONDS||120);
assert.ok([8,12,16].includes(maxViewers),'Invalid bounded viewer tier');
assert.ok([120,300].includes(soakSeconds),'Invalid bounded soak');
const result={test:'Shared desktop; separate browser contexts, no independent user isolation',limits:{desktopCpu:3,desktopMemoryGiB:8,maxViewers,soakSeconds},desktops:[],switching:[]};
await mkdir('capacity-results',{recursive:true});
const browser=await chromium.launch({headless:true});
const xbase=['exec','-u','vscode','-e','DISPLAY=:1','-e','XAUTHORITY=/home/vscode/.local/state/ubuntu-desktop/Xauthority','ubuntu-capacity'];
const xdo=async(...args)=>(await exec('docker',[...xbase,'xdotool',...args],{timeout:10000})).stdout.trim();
const percentile=(a,p)=>a.slice().sort((x,y)=>x-y)[Math.min(a.length-1,Math.ceil(a.length*p)-1)];
async function resources(){
  const {stdout}=await exec('docker',['stats','--no-stream','--format','{{json .}}','ubuntu-capacity'],{timeout:10000});
  const metrics=JSON.parse(stdout.trim());
  const cpu=parseFloat(metrics.CPUPerc), memory=parseFloat(metrics.MemPerc);
  assert.ok(Number.isFinite(cpu)&&Number.isFinite(memory),'Missing resource readings');
  return {cpuPercent:cpu,memoryPercent:memory,memory:metrics.MemUsage,pids:metrics.PIDs,network:metrics.NetIO,runnerFreeMiB:Math.round(freemem()/1048576),runnerTotalMiB:Math.round(totalmem()/1048576)};
}
async function live(page){
  await page.locator('#view-status').filter({hasText:/^Connected$/}).waitFor({state:'attached',timeout:120000});
  await page.waitForFunction(()=>{
    const c=document.querySelector('#screen canvas');
    if(!c||c.width<640||c.height<480)return false;
    const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data,s=new Set();
    for(let i=0;i<d.length;i+=4*211){s.add((d[i]<<16)|(d[i+1]<<8)|d[i+2]);if(s.size>32)return true;}
    return false;
  },null,{timeout:30000});
}
async function fingerprint(page){
  return page.evaluate(()=>{
    const c=document.querySelector('#screen canvas');
    if(!c)return null;
    const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
    let h=2166136261;
    for(let i=0;i<d.length;i+=4*31){h=Math.imul(h^d[i],16777619);h=Math.imul(h^d[i+1],16777619);h=Math.imul(h^d[i+2],16777619);}
    return h>>>0;
  });
}
async function newViewer(desktop){
  const ctx=await browser.newContext({viewport:{width:1024,height:768},httpCredentials:{username:'test',password:'capacity-fixture-only'}});
  const page=await ctx.newPage(), errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  try{
    const start=Date.now();
    await page.goto(base+'/?desktop='+desktop);
    await live(page);
    await page.locator('#display-mode').selectOption('fit');
    return {ctx,page,errors,startMs:Date.now()-start};
  }catch(e){
    const status=await page.locator('#view-status').textContent({timeout:1500}).catch(()=>null);
    const note=await page.locator('#viewer-note').textContent({timeout:1500}).catch(()=>null);
    await ctx.close();
    throw new Error(String(e.message)+'; viewer status='+JSON.stringify(status)+'; note='+JSON.stringify(note));
  }
}
async function pulse(viewers){
  const before=await Promise.all(viewers.map(v=>fingerprint(v.page)));
  const started=Date.now();
  const title='Capacity fixture '+started;
  // Track and await the fixture process instead of leaving detached exec children.
  const fixture=exec('docker',[...xbase,'xmessage','-timeout','4','-geometry','550x250+100+100','-title',title,'-buttons','OK:0','Disposable graphical capacity fixture'],{timeout:9000}).then(()=>null,e=>String(e.message));
  let window;
  const deadline=Date.now()+6000;
  try{
    while(!window&&Date.now()<deadline){
      try{window=(await xdo('search','--onlyvisible','--name',title)).split('\n').at(-1);}catch{}
      if(!window)await delay(100);
    }
    assert.ok(window,'Fixture window did not open');
    await xdo('windowactivate','--sync',window);
    return await Promise.all(viewers.map(async(v,i)=>{
      const end=started+3000;
      while(Date.now()<end){
        if(await fingerprint(v.page)!==before[i])return Date.now()-started;
        await delay(100);
      }
      throw new Error('Framebuffer did not change within 3 seconds');
    }));
  }finally{
    if(window)await xdo('windowclose',window).catch(()=>{});
    const fixtureError=await fixture;
    if(fixtureError&&fixtureError.includes('timed out'))throw new Error('Fixture process did not exit');
    await delay(300);
  }
}
async function verify(viewers,desktop){
  for(const v of viewers){
    assert.equal(await v.page.locator('#view-status').textContent(),'Connected');
    assert.equal(await v.page.evaluate(async()=> (await(await fetch('/api/status')).json()).desktop),desktop);
    assert.deepEqual(v.errors,[]);
  }
  const stats=await resources();
  if(stats.memoryPercent>=80)throw new Error('Stopped at 80% container memory ceiling');
  if(stats.runnerFreeMiB<512)throw new Error('Stopped below 512 MiB runner free memory');
  return stats;
}
async function diagnostics(label){
  const args=['exec','-u','vscode','ubuntu-capacity','sh','-c','for f in portal.log vnc.log session.log; do echo "=== $f ==="; tail -n 80 "$HOME/.local/state/ubuntu-desktop/$f" 2>/dev/null || true; done; ps -eo pid,ppid,stat,comm'];
  const captured=await exec('docker',args,{timeout:12000}).then(r=>r.stdout,e=>String(e.message));
  await writeFile('capacity-results/'+label+'.txt',captured.replace(/(password|token|authorization|cookie)(\s*[:=]\s*)[^\s]+/gi,'$1$2[redacted]'));
}
async function freshContainer(){
  // This runner owns only its disposable named test container.
  await exec('docker',['rm','-f','ubuntu-capacity'],{timeout:20000});
  await exec('docker',['run','-d','--name','ubuntu-capacity','--init','--shm-size=1g','--cpus=3','--memory=8g','--network','host','--user','vscode','-e','NOVNC_USERNAME=test','-e','NOVNC_PASSWORD=capacity-fixture-only','ubuntu-capacity','bash','-ec','/usr/local/bin/start-desktop; exec sleep infinity'],{timeout:30000});
  const deadline=Date.now()+60000;
  while(Date.now()<deadline){
    try { if((await fetch(base+'/healthz',{signal:AbortSignal.timeout(3000)})).ok)return; }catch{}
    await delay(1000);
  }
  throw new Error('Fresh container health check timed out');
}
async function switchCheck(from,to){
  const row={from,to,cancelPassed:false,passed:false};result.switching.push(row);
  const ctx=await browser.newContext({viewport:{width:1024,height:768},httpCredentials:{username:'test',password:'capacity-fixture-only'}});
  const page=await ctx.newPage(),errors=[],launches=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(r.method()==='POST'&&r.url()===base+'/api/launch/'+to)launches.push(r.url());});
  const current=async()=>page.evaluate(async()=> (await(await fetch('/api/status')).json()).desktop);
  const card=page.locator(`[data-desktop="${to}"]`);
  async function confirmSwitch(accept){
    const dialogPromise=page.waitForEvent('dialog',{timeout:10000});
    const clicked=card.click({timeout:10000});
    const dialog=await dialogPromise;
    const expected=dialog.type()==='confirm'&&dialog.message().startsWith('Switch desktop?')&&dialog.message().includes('Save your work first.');
    if(accept&&expected){await dialog.accept();}else{await dialog.dismiss();}
    await clicked;
    assert.ok(expected,'Missing expected switch confirmation');
  }
  try{
    await page.goto(base+'/');
    await page.locator(`[data-desktop="${from}"][data-running="true"]`).waitFor({timeout:15000});
    assert.equal(await current(),from);
    await confirmSwitch(false);
    assert.equal(await current(),from,'Cancel must keep original desktop');
    assert.equal(launches.length,0,'Cancel must not POST launch');
    assert.equal(await page.locator('#viewer').isVisible(),false);
    row.cancelPassed=true;
    const start=Date.now();
    const reply=page.waitForResponse(r=>r.url()===base+'/api/launch/'+to&&r.request().method()==='POST',{timeout:110000});
    const [response]=await Promise.all([reply,confirmSwitch(true)]);
    row.launchStatus=response.status();
    assert.equal(response.status(),200);
    assert.equal((await response.json()).desktop,to);
    assert.equal(launches.length,1);
    await live(page);
    await page.locator('#display-mode').selectOption('fit');
    row.elapsedMs=Date.now()-start;
    await verify([{page,errors}],to);row.passed=true;
  }catch(e){
    row.error=String(e.message);
    row.viewerStatus=await page.locator('#view-status').textContent({timeout:1500}).catch(()=>null);
    row.chooserStatus=await page.locator('#status').textContent({timeout:1500}).catch(()=>null);
    await diagnostics('switch-'+from+'-to-'+to);
  }finally{await ctx.close();await save();}
}
async function save(){await writeFile('capacity-results/result.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));}
try{
  const sequence=['xfce','kde','gnome'];
  for(const [index,desktop] of sequence.entries()){
    if(index>0)await freshContainer();
    const viewers=[], data={desktop,stages:[],highestPassed:0,soak:null};result.desktops.push(data);
    try{
      for(const target of [1,2,4,8,12,16].filter(t=>t<=maxViewers)){
        const stage={viewers:target,launchMs:[],frameChangeMs:[],samples:[],passed:false};
        data.stages.push(stage);
        try{
          while(viewers.length<target){
            const v=await newViewer(desktop);viewers.push(v);stage.launchMs.push(v.startMs);
          }
          for(let i=0;i<3;i++){
            stage.samples.push(await verify(viewers,desktop));
            stage.frameChangeMs.push(...await pulse(viewers));
            await delay(2000);
          }
          stage.p95FrameChangeMs=percentile(stage.frameChangeMs,.95);
          assert.ok(stage.p95FrameChangeMs<=2000,'Stopped at 2s visual response threshold');
          stage.passed=true;data.highestPassed=target;
        }catch(e){
          stage.error=String(e.message);await diagnostics(desktop+'-tier-'+target);while(viewers.length>data.highestPassed)await viewers.pop().ctx.close();
          break;
        }finally{await save();}
      }
      if(viewers.length){
        // Configured bounded soak at highest successful tier, with real framebuffer changes,
        // repeated toolbar/reconnect on primary viewer, and resource checks.
        const soak={seconds:soakSeconds,viewers:viewers.length,samples:[],frameChangeMs:[],cycles:0,passed:false};
        data.soak=soak;const start=Date.now();
        try{
          while(Date.now()-start<soakSeconds*1000){
            const primary=viewers[0].page;
            if (!(await primary.locator('#bar').isVisible())) await primary.locator('#reveal').click();
            await primary.locator('#hide-bar').click();
            await primary.locator('#reveal').click();
            await primary.locator('#back').click();
            await primary.locator(`[data-desktop="${desktop}"]`).click();
            await live(primary);
            if (!(await primary.locator('#bar').isVisible())) await primary.locator('#reveal').click();
            await primary.locator('#display-mode').selectOption('fit');
            soak.samples.push(await verify(viewers,desktop));
            soak.frameChangeMs.push(...await pulse(viewers));
            soak.cycles++;
            await delay(3000);
          }
          soak.elapsedSeconds=Math.round((Date.now()-start)/1000);
          soak.p95FrameChangeMs=percentile(soak.frameChangeMs,.95);
          assert.ok(soak.p95FrameChangeMs<=2000);
          soak.passed=true;
        }catch(e){soak.error=String(e.message);await diagnostics(desktop+'-soak');}
      }
    }finally{
      for(const viewer of viewers)await viewer.ctx.close();
      await save();
    }
    // Test transition immediately after the loaded session, without a reset.
    if(data.highestPassed>0)await switchCheck(desktop,sequence[(index+1)%sequence.length]);
  }
  assert.ok(result.switching.length===3&&result.switching.every(x=>x.passed),'Post-soak switching failed: inspect diagnostics');
  assert.ok(result.desktops.every(x=>x.highestPassed===maxViewers&&x.soak?.passed),'One or more tiers/soaks failed: inspect report');
}finally{await browser.close();await save();}
