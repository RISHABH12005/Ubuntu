import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
const exec=promisify(execFile);
const base='http://127.0.0.1:6080';
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const result={test:'Shared desktop; separate browser contexts, no independent user isolation',limits:{desktopCpu:3,desktopMemoryGiB:8,maxViewers:8},desktops:[]};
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
  return {cpuPercent:cpu,memoryPercent:memory,memory:metrics.MemUsage,pids:metrics.PIDs,network:metrics.NetIO};
}
async function live(page){
  await page.locator('#view-status').filter({hasText:/^Connected$/}).waitFor({timeout:120000});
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
  }catch(e){await ctx.close();throw e;}
}
async function pulse(viewers){
  const before=await Promise.all(viewers.map(v=>fingerprint(v.page)));
  const title='Capacity fixture '+Date.now();
  await exec('docker',[...xbase.slice(0,1),'-d',...xbase.slice(1),'xmessage','-geometry','550x250+100+100','-title',title,'-buttons','OK:0','Disposable graphical capacity fixture'],{timeout:10000});
  let window;
  const deadline=Date.now()+6000;
  try{
    while(!window&&Date.now()<deadline){
      try{window=(await xdo('search','--onlyvisible','--name',title)).split('\n').at(-1);}catch{}
      if(!window)await delay(100);
    }
    assert.ok(window,'Fixture window did not open');
    await xdo('windowactivate','--sync',window);
    const started=Date.now();
    return await Promise.all(viewers.map(async(v,i)=>{
      const end=started+3000;
      while(Date.now()<end){
        if(await fingerprint(v.page)!==before[i])return Date.now()-started;
        await delay(100);
      }
      throw new Error('Framebuffer did not change within 3 seconds');
    }));
  }finally{if(window)await xdo('windowclose',window).catch(()=>{});await delay(300);}
}
async function verify(viewers,desktop){
  for(const v of viewers){
    assert.equal(await v.page.locator('#view-status').textContent(),'Connected');
    assert.equal(await v.page.evaluate(async()=> (await(await fetch('/api/status')).json()).desktop),desktop);
    assert.deepEqual(v.errors,[]);
  }
  const stats=await resources();
  if(stats.memoryPercent>=80)throw new Error('Stopped at 80% container memory ceiling');
  return stats;
}
async function save(){await writeFile('capacity-results/result.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));}
try{
  for(const desktop of ['xfce','kde','gnome']){
    const viewers=[], data={desktop,stages:[],highestPassed:0,soak:null};result.desktops.push(data);
    try{
      for(const target of [1,2,4,8]){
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
          stage.error=String(e.message);while(viewers.length>data.highestPassed)await viewers.pop().ctx.close();
          break;
        }finally{await save();}
      }
      if(viewers.length){
        // Fixed 120-second soak at highest successful tier, with real framebuffer changes,
        // repeated toolbar/reconnect on primary viewer, and resource checks.
        const soak={seconds:120,viewers:viewers.length,samples:[],frameChangeMs:[],cycles:0,passed:false};
        data.soak=soak;const start=Date.now();
        try{
          while(Date.now()-start<120000){
            const primary=viewers[0].page;
            await primary.locator('#hide-bar').click();
            await primary.locator('#reveal').click();
            await primary.locator('#back').click();
            await primary.locator(`[data-desktop="${desktop}"]`).click();
            await live(primary);await primary.locator('#display-mode').selectOption('fit');
            soak.samples.push(await verify(viewers,desktop));
            soak.frameChangeMs.push(...await pulse(viewers));
            soak.cycles++;
            await delay(3000);
          }
          soak.elapsedSeconds=Math.round((Date.now()-start)/1000);
          soak.p95FrameChangeMs=percentile(soak.frameChangeMs,.95);
          assert.ok(soak.p95FrameChangeMs<=2000);
          soak.passed=true;
        }catch(e){soak.error=String(e.message);}
      }
    }finally{
      for(const viewer of viewers)await viewer.ctx.close();
      await save();
    }
  }
  assert.ok(result.desktops.every(x=>x.highestPassed===8&&x.soak?.passed),'One or more tiers/soaks failed: inspect report');
}finally{await browser.close();await save();}
