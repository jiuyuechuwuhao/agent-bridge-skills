#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chatgpt_web_bridge.py -- ChatGPT 网页通道（专用 Chrome 实例 + CDP 9336）

照 gemini-web 分支模式转化（2026-12-26 建）：专用 Chrome 实例、独立 profile（CHATGPT_PROFILE 环境变量或 local-config.md 指定，本地默认旧路径带登录态）、CDP 端口 9336（CHATGPT_CDP_PORT 可覆盖），
不污染日常 Dia/Chrome。登录须 Owner 在专用窗口手动完成，桥不碰密码/验证码。

用法：
  python3 chatgpt_web_bridge.py launch          # 按本地配置 profile 拉起专用 Chrome
  python3 chatgpt_web_bridge.py status          # 端口/页面/登录态/编辑器
  python3 chatgpt_web_bridge.py open [URL]      # 新开对话页（默认 chatgpt.com/）
  python3 chatgpt_web_bridge.py attach <片段>   # 切到已有指定对话（派单先 attach）
  python3 chatgpt_web_bridge.py send <文本文件> # 插入并发送，带回读断言
  python3 chatgpt_web_bridge.py insert <文本文件> # 只插不发（草稿）
  python3 chatgpt_web_bridge.py read [N]        # 读最后 N 条助手回复
  python3 chatgpt_web_bridge.py text            # 读正文末尾 2000 字

选择器（2026-12-26 调研口径，实测为准）：
  输入 #prompt-textarea（ProseMirror contenteditable）
  发送 #composer-submit-button / [data-testid=send-button]
  回复 [data-message-author-role=assistant]，用户 [data-message-author-role=user]
送达判据：SUBMITTED + 回读 URL 属 chatgpt.com 且正文含派单文字；SENT 不算。
"""
import base64
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

CDP_PORT = int(os.environ.get('CHATGPT_CDP_PORT', '9336'))
def _profile():
    env = os.environ.get('CHATGPT_PROFILE')
    if env:
        return os.path.expanduser(env)
    cfg = pathlib.Path(__file__).resolve().parents[2] / 'local-config.md'
    try:
        m = re.search(r'CHATGPT_PROFILE\s*=\s*"?([^"\n]+)', cfg.read_text())
        if m:
            return os.path.expanduser(m.group(1).strip().strip('"').replace('$HOME', '~'))
    except OSError:
        pass
    legacy = os.path.expanduser('~/.hermes/cache/chatgpt-chrome')
    return legacy if os.path.isdir(legacy) else os.path.expanduser('~/.cache/agent-bridge/chatgpt-chrome')

PROFILE = _profile()


def _pages():
    with urllib.request.urlopen(f'http://127.0.0.1:{CDP_PORT}/json/list', timeout=5) as r:
        lst = json.load(r)
    return [t for t in lst if t.get('type') == 'page']


def _cdp_page():
    pages = [t for t in _pages() if 'chatgpt.com' in (t.get('url') or '')]
    if not pages:
        raise RuntimeError(f'CDP {CDP_PORT} 上没有 ChatGPT 页（先拉起专用 Chrome，见 SKILL.md）')
    return pages[0]


def js(expr, timeout=90):
    """走 CDP Runtime.evaluate（专用 Chrome 实例），不依赖最前窗口。"""
    import websocket
    flat = ' '.join(expr.splitlines())
    page = _cdp_page()
    ws = websocket.create_connection(page['webSocketDebuggerUrl'], timeout=timeout)
    try:
        ws.send(json.dumps({'id': 1, 'method': 'Runtime.evaluate',
                            'params': {'expression': flat, 'returnByValue': True,
                                       'awaitPromise': True}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(ws.recv())
            if msg.get('id') == 1:
                res = msg.get('result', {})
                if res.get('exceptionDetails'):
                    raise RuntimeError(str(res['exceptionDetails'])[:400])
                v = (res.get('result') or {}).get('value')
                return '' if v is None else str(v)
        raise RuntimeError('CDP evaluate 超时')
    finally:
        ws.close()


def b64(text):
    return base64.b64encode(text.encode('utf-8')).decode('ascii')


JS_STATUS = (
    "JSON.stringify({url:location.href,title:document.title,"
    "composer:!!document.querySelector('#prompt-textarea, div.ProseMirror[contenteditable=true]'),"
    "login_hint:/Log in|Sign up|登录|注册/.test(document.body.innerText.slice(0,3000)),"
    "msgs:(document.body.innerText.match(/ChatGPT 说：/g)||[]).length,"
    "tail:document.body.innerText.slice(-160)})"
)

# ProseMirror: focus 后 selectAll 清空，再 execCommand insertText 整段插入
# （触发 ProseMirror 自身事务，比直接改 textContent 稳）；大文本同样走此路。
JS_INSERT = """
(() => {
  const txt = new TextDecoder().decode(Uint8Array.from(atob('%s'), c => c.charCodeAt(0)));
  const el = document.querySelector('#prompt-textarea, div.ProseMirror[contenteditable=true]');
  if (!el) return 'NO_COMPOSER';
  el.focus();
  document.execCommand('selectAll', false, null);
  document.execCommand('delete', false, null);
  const ok = document.execCommand('insertText', false, txt);
  el.dispatchEvent(new Event('input', {bubbles: true}));
  return JSON.stringify({ok: ok, len: el.innerText.length, head: el.innerText.slice(0, 40)});
})()
"""

JS_SEND = """
(() => {
  const btn = document.querySelector('#composer-submit-button')
    || document.querySelector('[data-testid=send-button]');
  const el = document.querySelector('#prompt-textarea, div.ProseMirror[contenteditable=true]');
  if (btn && !btn.disabled) { btn.click(); return 'CLICKED'; }
  if (el) {
    el.focus();
    el.dispatchEvent(new KeyboardEvent('keydown',
      {key:'Enter', code:'Enter', keyCode:13, which:13, bubbles:true}));
    return 'ENTER';
  }
  return 'NO_SEND_TARGET';
})()
"""

JS_EDITOR_LEN = (
    "(()=>{const e=document.querySelector('#prompt-textarea, div.ProseMirror[contenteditable=true]');"
    "return String(e?e.innerText.trim().length:-1)})()"
)

JS_READ = """
(() => {
  const blocks = [...document.querySelectorAll('[data-message-author-role=assistant]')];
  if (blocks.length) return JSON.stringify(blocks.slice(-%d).map(e => e.innerText.trim()));
  const parts = document.body.innerText.split('ChatGPT 说：').slice(1);
  const cleaned = parts.map(t => t.split('ChatGPT 可能会出错')[0].split('你说：')[0].trim());
  return JSON.stringify(cleaned.slice(-%d));
})()
"""


def attach(fragment):
    """把已有 ChatGPT 标签页切到前台（指定对话派单先 attach，禁新开）。"""
    hit = [t for t in _pages() if fragment in (t.get('url') or '')]
    if not hit:
        # 指定对话不在已开标签里：用现有 ChatGPT 页导航到 /c/<ID>（不新开标签）
        import re as _re
        m = _re.search(r'[0-9a-f]{8}-[0-9a-f-]{27,}', fragment)
        if not m:
            return 'MISSING'
        js("location.href='https://chatgpt.com/c/" + m.group(0) + "'")
        time.sleep(6)
        return js("location.href")
    t = hit[0]
    try:
        import websocket
        ws = websocket.create_connection(t['webSocketDebuggerUrl'], timeout=10)
        ws.send(json.dumps({'id': 1, 'method': 'Page.bringToFront'}))
        ws.recv()
        ws.close()
    except Exception:
        pass
    return t.get('url') or ''


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if cmd == 'launch':
        try:
            pages = _pages()
            print(json.dumps({'already_running': True, 'port': CDP_PORT, 'profile': PROFILE,
                              'pages': [x.get('url') for x in pages]}, ensure_ascii=False))
            return
        except Exception:
            pass
        chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
        subprocess.Popen([chrome, f'--user-data-dir={PROFILE}',
                          f'--remote-debugging-port={CDP_PORT}',
                          '--no-first-run', '--no-default-browser-check',
                          'https://chatgpt.com/'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            time.sleep(1)
            try:
                pages = _pages()
                print(json.dumps({'launched': True, 'port': CDP_PORT, 'profile': PROFILE,
                                  'pages': [x.get('url') for x in pages]}, ensure_ascii=False))
                return
            except Exception:
                continue
        print(json.dumps({'launched': False, 'profile': PROFILE, 'error': 'CDP 30s 未通'}, ensure_ascii=False))
        sys.exit(1)
    if cmd == 'attach':
        print(attach(sys.argv[2] if len(sys.argv) > 2 else 'chatgpt.com'))
        return
    if cmd == 'status':
        try:
            pages = _pages()
        except Exception as e:
            print(json.dumps({'port': CDP_PORT, 'profile': PROFILE,
                              'error': f'CDP 不通: {e}'}, ensure_ascii=False))
            sys.exit(1)
        print(json.dumps({'port': CDP_PORT, 'profile': PROFILE,
                          'pages': [p.get('url') for p in pages]},
                         ensure_ascii=False))
        print(js(JS_STATUS))
    elif cmd == 'open':
        url = sys.argv[2] if len(sys.argv) > 2 else 'https://chatgpt.com/'
        req = urllib.request.Request(
            f'http://127.0.0.1:{CDP_PORT}/json/new?{url}', method='PUT')
        with urllib.request.urlopen(req, timeout=10) as r:
            json.load(r)
        time.sleep(8)
        print(js(JS_STATUS))
    elif cmd in ('send', 'insert'):
        text = open(sys.argv[2], encoding='utf-8').read()
        print(js(JS_INSERT % b64(text)))
        time.sleep(1.5)
        if cmd == 'send':
            submitted = False
            for _ in range(3):
                print(js(JS_SEND))
                time.sleep(2.5)
                left = js(JS_EDITOR_LEN)
                print('editor_left=', left)
                if left in ('0', '1', '-1'):
                    submitted = True
                    break
            if not submitted:
                print('NOT_SUBMITTED: 编辑器仍有正文，发送被页面吞掉，不得报送达')
                sys.exit(2)
            print('SUBMITTED')
            time.sleep(1)
            status = js(JS_STATUS)
            print(status)
            # 回读断言：URL 属 chatgpt.com 且正文含派单文字头段
            probe = text.strip()[:24]
            body_has = js(
                "document.body.innerText.includes("
                "new TextDecoder().decode(Uint8Array.from(atob('%s'),"
                " c => c.charCodeAt(0))))" % b64(probe))
            print('readback_url_ok=', 'chatgpt.com' in status,
                  'readback_text_hit=', body_has)
            if 'chatgpt.com' not in status or str(body_has).lower() != 'true':
                print('READBACK_FAIL: 回读未命中，不得报送达')
                sys.exit(3)
            print('DELIVERED')
    elif cmd == 'read':
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 1
        print(js(JS_READ % (n, n)))
    elif cmd == 'text':
        print(js('document.body.innerText.slice(-2000)'))
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
