#!/usr/bin/env node
import http from 'http';

/**
 * Amazon Quick（AWS Quick）自动化投递客户端 · v2 支持按对话名定向
 * 用法：
 *   node aws_quick_deliver.mjs "消息正文"                    // 投当前活跃对话
 *   node aws_quick_deliver.mjs "消息正文" --conversation "示例对话名"
 * 原理：CDP 9288 直连渲染进程。--conversation 时先核当前对话标题，
 *       不匹配则走「信息流」列表按名点击切换，再注入 textarea + 点发送。
 * 送达判据：DOM 回读命中投递文本前 40 字（点击 ok ≠ 送达）。
 * 启动前提：应用带 --remote-debugging-port=9288 启动（见 SKILL.md）。
 */
export async function deliverToAwsQuick(text, opts = {}) {
  const cdpPort = opts.cdpPort || 9288;
  const convName = opts.conversation || null;
  const res = await fetch(`http://127.0.0.1:${cdpPort}/json`);
  const pages = await res.json();
  if (!pages || !pages.length) throw new Error('No CDP pages on port ' + cdpPort + '（应用须带 --remote-debugging-port=9288 启动）');
  const page = pages.find(p => p.type === 'page') || pages[0];
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });

  let msgId = 1;
  const call = (method, params) => new Promise((resolve, reject) => {
    const id = ++msgId;
    ws.send(JSON.stringify({ id, method, params: params || {} }));
    const onMsg = (e) => {
      const d = JSON.parse(e.data);
      if (d.id === id) { ws.removeEventListener('message', onMsg); d.error ? reject(new Error(JSON.stringify(d.error))) : resolve(d.result); }
    };
    ws.addEventListener('message', onMsg);
  });
  const js = async (expr) => {
    const r = await call('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails));
    return r.result?.value;
  };
  const clickXY = async (x, y) => {
    for (const type of ['mousePressed', 'mouseReleased'])
      await call('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
  };
  const isBusyExpr = `!![...document.querySelectorAll('button')].find(b=>/停止|stop/i.test(b.getAttribute('aria-label')||b.innerText||''))`;
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));

  try {
    let targetId = null;
    // ── 定向（v3·终端侧三步）：①名称→ID（localStorage 会话索引）②ID→侧栏 history-item 点击 ③核验 ──
    if (convName) {
      // 首查：标题→ID（标题会被 Agent 改名·不稳）·查不到回退本地注册表（ID 稳定）
      const live = await js(`(()=>{try{const st=JSON.parse(localStorage.getItem('quickwork-chat-storage'))?.state||{};const chats=st.conversations||{};for(const[k,v]of Object.entries(chats)){if(v&&typeof v==='object'&&v.title===${JSON.stringify(convName)})return v.id||k;}return null;}catch(e){return 'ERR:'+e.message;}})()`);
      const fs = await import('fs');
      let convId = (live && !String(live).startsWith('ERR')) ? live : null;
      if (!convId) {
        try {
          const regPath = new URL('./conversations.json', import.meta.url).pathname;
          const reg = JSON.parse(fs.readFileSync(regPath, 'utf-8'));
          convId = (reg['线名→对话ID'] || {})[convName] || null;
        } catch (e) { convId = null; }
      }
      if (!convId || String(convId).startsWith('ERR')) return { ok: false, error: 'conversation id lookup failed (live+registry) for: ' + convName + ' → ' + (live||convId) };
      const isCurrent = await js(`(()=>{const a=document.querySelector('.history-item.active');return a? JSON.stringify(Object.values(a.attributes).map(x=>x.value)).includes('${convId}') : false;})()`);
      if (!isCurrent) {
        const item = await js(`(()=>{const el=[...document.querySelectorAll('.history-item')].find(e=>JSON.stringify(Object.values(e.attributes).map(x=>x.value)).includes('${convId}'));if(!el)return null;const r=el.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)});})()`);
        if (!item) return { ok: false, error: 'sidebar history-item not found for id ' + convId };
        const ip = JSON.parse(item); await clickXY(ip.x, ip.y); await sleep(1800);
        const nowActive = await js(`(()=>{const a=document.querySelector('.history-item.active');return a? JSON.stringify(Object.values(a.attributes).map(x=>x.value)).includes('${convId}') : false;})()`);
        if (!nowActive) return { ok: false, error: 'switched but target not active (id ' + convId + ')' };
      }
      targetId = convId;
    }

    // ── 忙碌检查（停止钮出现＝生成中·最长等 30s）──
    if (await js(isBusyExpr)) {
      const start = Date.now();
      while (Date.now() - start < 30000) { await sleep(2000); if (!(await js(isBusyExpr))) break; }
      if (await js(isBusyExpr)) return { ok: false, busy: true, error: 'TARGET_BUSY' };
    }

    // ── 注入 + 发送 + DOM 回读 ──
    const inject = `(async () => {
      const ta = document.querySelector('textarea');
      if (!ta) return { ok: false, error: 'textarea not found' };
      const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      setter.call(ta, ${JSON.stringify(text)});
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      await new Promise(r => setTimeout(r, 400));
      const sendBtn = [...document.querySelectorAll('button')].find(b => b.getAttribute('aria-label') === '发送消息');
      if (!sendBtn) return { ok: false, error: 'send button (发送消息) not found' };
      if (sendBtn.disabled) return { ok: false, error: 'send button still disabled after injection' };
      sendBtn.click();
      await new Promise(r => setTimeout(r, 800));
      const probe = ${JSON.stringify(text.slice(0, 40))};
      return { ok: true, deliveredText: ${JSON.stringify(text)}, domReadback: document.body.innerText.includes(probe) };
    })()`;
    const out = await js(inject);
    if (out?.ok) out.conversationId = targetId;   // 回执携带实际命中的会话 ID
    return out;
  } finally {
    ws.close();
  }
}

// CLI 直跑
if (process.argv[1] && /aws[-_]quick[-_]deliver\.mjs$/.test(process.argv[1])) {
  const convIdx = process.argv.indexOf('--conversation');
  const conversation = convIdx > -1 ? process.argv[convIdx + 1] : null;
  const text = process.argv[2] && !process.argv[2].startsWith('--') ? process.argv[2]
    : '【自动化通道测试】这是一条由 aws_quick_deliver.mjs 直投的消息。';
  console.log('投递目标:', conversation || '(当前活跃对话)');
  deliverToAwsQuick(text, { conversation })
    .then(res => {
      if (res?.busy) { console.log('⚠ [BUSY] 目标生成中，未投递'); process.exit(4); }
      console.log('投递结果:', JSON.stringify(res, null, 2));
      if (!res?.ok) process.exit(2);
      if (res.domReadback !== true) { console.log('⚠ 已点击发送但 DOM 回读未命中——需人工核验'); process.exit(3); }
    })
    .catch(err => { console.error('投递失败:', err); process.exit(1); });
}
