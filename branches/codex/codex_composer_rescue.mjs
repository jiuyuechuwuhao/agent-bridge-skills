// 用法：node codex_composer_rescue.mjs "<滞留正文里的一段特征文字>"
// 场景：桥 send 报 NO_SEND_OR_QUEUE_BUTTON / INSERT_FAILED —— 文本已进输入框但没发出（半截态）。
// 做法：只认框里确实是我这段文本才动手（防重复派单）；空闲→点发送；忙→等排队行出现后点「引导」直投；
//      结束打印投前/投后框内长度。送达与否仍以目标会话 rollout 文件里出现正文为准。
const KEY = process.argv[2];
if (!KEY) { console.log('用法：node codex_composer_rescue.mjs "<特征文字>"'); process.exit(2); }
const list = await (await fetch('http://127.0.0.1:9229/json/list')).json();
const page = list.find(t => t.type==='page' && t.url==='app://-/index.html');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
const ev = (expr) => new Promise(res => { const id = Math.floor(Math.random()*1e9); const h = e => { const m = JSON.parse(e.data); if (m.id===id){ ws.removeEventListener('message', h); res(m.result?.result?.value); } }; ws.addEventListener('message', h); ws.send(JSON.stringify({id, method:'Runtime.evaluate', params:{expression:expr, returnByValue:true}})); });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const nmOf = `const nm=b=>((b.getAttribute('aria-label')||'')+' '+(b.title||'')+' '+(b.innerText||'')).trim();`;
const box = async () => ev(`(()=>{${nmOf} const tbs=[...document.querySelectorAll('[role=textbox]')].map(e=>({e,r:e.getBoundingClientRect()})).filter(o=>o.r.width>200).sort((a,b)=>b.r.y-a.r.y); const tb=tbs[0]; if(!tb) return 'NO_INPUT'; const bs=[...document.querySelectorAll('button')].filter(b=>{const r=b.getBoundingClientRect();return r.width>0&&r.y>tb.r.y-24&&r.y<tb.r.bottom+90&&!b.disabled}); return JSON.stringify({len:(tb.e.innerText||'').length, has:(tb.e.innerText||'').includes(${JSON.stringify(KEY)}), btns:bs.map(nm).filter(Boolean)});})()`);
const before = await box();
console.log('投前:', before);
// 框里不是这段特征文字 ⇒ 什么都不动（可能是别人没发的草稿）
try { if (!(JSON.parse(before).has)) { console.log('框里不是这段文字，不动'); ws.close(); process.exit(0); } } catch (e) {}
let r = await ev(`(()=>{${nmOf} const b=[...document.querySelectorAll('button')].find(b=>nm(b)==='发送'); if(!b) return 'NO_SEND'; b.click(); return 'SEND_CLICKED';})()`);
console.log('空闲路:', r);
if (r === 'NO_SEND') {
  r = await ev(`(()=>{${nmOf} const b=[...document.querySelectorAll('button')].find(b=>/排队|queue/i.test(nm(b))); if(!b) return 'NO_QUEUE'; b.click(); return 'QUEUE_CLICKED:'+nm(b);})()`);
  console.log('忙时路·排队:', r);
  await sleep(2500);
  for (let i = 0; i < 6; i++) {
    r = await ev(`(()=>{${nmOf} const norm=s=>(s||'').replace(/\\s+/g,' ').trim(); const ms=[]; for(const b of document.querySelectorAll('button')){ if(!/引导/.test(nm(b))) continue; const row=b.closest('[class*="group"]')||b.parentElement.parentElement; if(row&&norm(row.innerText).includes(${JSON.stringify(KEY)})) ms.push(b);} if(!ms.length) return 'NO_ROW'; ms[ms.length-1].click(); return 'STEER_CLICKED';})()`);
    if (r === 'STEER_CLICKED') break;
    await sleep(1500);
  }
  console.log('忙时路·引导:', r);
}
await sleep(1500);
console.log('投后:', await box());
ws.close();
