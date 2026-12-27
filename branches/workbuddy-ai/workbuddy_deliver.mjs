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

  const page = pages.find(p => p.type === 'page') || pages[0];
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

    const script = `(async () => {
      // 1. 获取发送按钮及 Fiber
      const btn = document.querySelector("button.cr-send-button");
      if (!btn) return { ok: false, error: "cr-send-button not found" };

      const fiberKey = Object.keys(btn).find(k => k.startsWith("__reactFiber"));
      let curr = btn[fiberKey];
      let store = null;
      while (curr) {
        if (curr.memoizedProps && curr.memoizedProps.store) {
          store = curr.memoizedProps.store;
          break;
        }
        curr = curr.return;
      }
      if (!store || !store.api) return { ok: false, error: "Slate store api not found in Fiber" };

      // 2. 注入文本并发送
      const textToDeliver = ${JSON.stringify(text)};
      store.api.setText(textToDeliver);
      const res = await store.api.send();

      return {
        ok: res?.ok ?? true,
        deliveredText: textToDeliver,
        activeSessionId: store.getSnapshot()?.activeSessionId
      };
    })()`;

    ws.send(JSON.stringify({
      id: 1,
      method: 'Runtime.evaluate',
      params: { expression: script, returnByValue: true, awaitPromise: true }
    }));
  });
}

// CLI 直跑测试（★ WorkBuddy AI 分支：默认端口 9227，可用 env 覆盖）
  if (process.argv[1] && /workbuddy[-_]deliver\.mjs$/.test(process.argv[1])) {
    const isVerify = process.argv[2] === '--verify';
    const text = isVerify ? (process.argv[3] || '') : (process.argv[2] || '【自动化通道测试】这是一条由 workbuddy-deliver.mjs 脚本直投的消息。');
    const port = Number(process.argv[isVerify ? 4 : 3] || process.env.WORKBUDDY_AI_CDP_PORT || 9227);
    if (isVerify) {
      // 只读回读：确认某段文本是否已出现在界面（送达判据）
      verifyInDom(text, port)
        .then(r => { console.log(JSON.stringify(r)); process.exit(r.found ? 0 : 1); })
        .catch(err => { console.error('回读失败:', err); process.exit(2); });
    } else {
      console.log('正在向 WorkBuddy AI 投递:', text, '| CDP:', port);
      deliverToWorkBuddy(text, port)
        .then(res => console.log('投递成功:', JSON.stringify(res, null, 2)))
        .catch(err => { console.error('投递失败:', err); process.exit(1); });
    }
  }

  /** 只读回读：检查 text 是否已出现在 WorkBuddy AI 界面（送达判据）。 */
  export async function verifyInDom(text, cdpPort = 9227) {
    const pages = await (await fetch(`http://127.0.0.1:${cdpPort}/json`)).json();
    const page = pages.find(p => p.type === 'page') || pages[0];
    if (!page) throw new Error('No CDP page on ' + cdpPort);
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    const needle = text.slice(0, 24);
    const val = await new Promise((resolve) => {
      ws.onmessage = (e) => { const d = JSON.parse(e.data); if (d.id === 1) { ws.close(); resolve(d.result?.result?.value); } };
      ws.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params: { returnByValue: true, expression:
        `(() => { const t = document.body.innerText; return { found: t.includes(${JSON.stringify(needle)}), needle: ${JSON.stringify(needle)} }; })()` } }));
    });
    return val;
  }
