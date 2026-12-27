import http from 'http';

/**
 * WorkBuddy 自动化投递客户端
 * 原理：通过 CDP 调试端口（9226）直连 WorkBuddy 渲染进程，
 * 穿透 React Fiber 树获取 Slate Store API 实例，调用 setText + send()。
 */
export async function deliverToWorkBuddy(text, cdpPort = 9226) {
  const res = await fetch(`http://127.0.0.1:${cdpPort}/json`);
  const pages = await res.json();
  if (!pages || !pages.length) throw new Error('No CDP pages found on port ' + cdpPort);

  // 多窗口守卫 v2：曾现双窗（页0＝设置窗·无 composer）——逐窗探测·真聊天窗才投递
  const candidates = pages.filter(p => p.type === 'page' && p.webSocketDebuggerUrl);
  if (!candidates.length) throw new Error('No CDP page targets');
  let lastResult = null;
  for (const page of candidates) {
    const out = await deliverOnPage(page, text);
    if (out && out.ok === false && /cr-send-button not found/.test(out.error || '')) {
      lastResult = out; // 此窗无 composer·换下一窗
      continue;
    }
    return out;
  }
  return lastResult;
}

async function deliverOnPage(page, text) {
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = reject;
  });

  return new Promise((resolve, reject) => {
    let msgId = 1;
    ws.onmessage = (e) => {
      const data = JSON.parse(e.data);
      if (data.id === 1) {
        ws.close();
        if (data.result?.exceptionDetails) {
          reject(new Error(JSON.stringify(data.result.exceptionDetails)));
        } else {
          resolve(data.result?.result?.value);
        }
      }
    };

    const script = '(async () => {\n' +
      '  const btn = document.querySelector("button.cr-send-button");\n' +
      '  if (!btn) return { ok: false, error: "cr-send-button not found" };\n' +
      '  const label = (btn.getAttribute("aria-label") || btn.innerText || btn.title || "").trim();\n' +
      '  const hasStop = !![...document.querySelectorAll("button")].find(b => /stop|停止/i.test(b.getAttribute("aria-label")||b.innerText||b.title||""));\n' +
      '  if (hasStop || /排队|queue/i.test(label)) {\n' +
      '    const start = Date.now();\n' +
      '    while (Date.now() - start < 25000) {\n' +
      '      await new Promise(r => setTimeout(r, 2000));\n' +
      '      const curBtn = document.querySelector("button.cr-send-button");\n' +
      '      const curLabel = (curBtn?.getAttribute("aria-label") || curBtn?.innerText || curBtn?.title || "").trim();\n' +
      '      const curStop = !![...document.querySelectorAll("button")].find(b => /stop|停止/i.test(b.getAttribute("aria-label")||b.innerText||b.title||""));\n' +
      '      if (!curStop && !/排队|queue/i.test(curLabel)) break;\n' +
      '    }\n' +
      '  }\n' +
      '  const finalBtn = document.querySelector("button.cr-send-button");\n' +
      '  const finalLabel = (finalBtn?.getAttribute("aria-label") || finalBtn?.innerText || finalBtn?.title || "").trim();\n' +
      '  if (/排队|queue/i.test(finalLabel)) {\n' +
      '    return { ok: false, queued: true, error: "TARGET_RUNNING_QUEUED" };\n' +
      '  }\n' +
      '  const fiberKey = Object.keys(finalBtn).find(k => k.startsWith("__reactFiber"));\n' +
      '  let curr = finalBtn[fiberKey];\n' +
      '  let store = null;\n' +
      '  while (curr) {\n' +
      '    if (curr.memoizedProps && curr.memoizedProps.store) {\n' +
      '      store = curr.memoizedProps.store;\n' +
      '      break;\n' +
      '    }\n' +
      '    curr = curr.return;\n' +
      '  }\n' +
      '  if (!store || !store.api) return { ok: false, error: "Slate store api not found in Fiber" };\n' +
      '  const textToDeliver = ' + JSON.stringify(text) + ';\n' +
      '  store.api.setText(textToDeliver);\n' +
      '  const res = await store.api.send();\n' +
      '  return {\n' +
      '    ok: res?.ok ?? true,\n' +
      '    deliveredText: textToDeliver,\n' +
      '    activeSessionId: store.getSnapshot()?.activeSessionId\n' +
      '  };\n' +
      '})()';

    ws.send(JSON.stringify({
      id: 1,
      method: 'Runtime.evaluate',
      params: { expression: script, returnByValue: true, awaitPromise: true }
    }));
  });
}

// CLI 直跑测试
if (process.argv[1] && /workbuddy[-_]deliver\.mjs$/.test(process.argv[1])) {
  const text = process.argv[2] || '【自动化通道测试】这是一条由 workbuddy-deliver.mjs 脚本直投的消息。';
  console.log('正在向 WorkBuddy 投递:', text);
  deliverToWorkBuddy(text)
    .then(res => {
      if (res?.queued) {
        console.log('⚠ [QUEUED] 目标会话当前正在生成中，消息已落入排队队列（未进入当前回合上下文）：', JSON.stringify(res, null, 2));
        process.exit(4);
      }
      console.log('投递成功:', JSON.stringify(res, null, 2));
    })
    .catch(err => { console.error('投递失败:', err); process.exit(1); });
}
