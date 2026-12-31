import json
import re
import sys
import time
import urllib.request
import websocket

USAGE = '用法：python3 deliver.py "<消息正文>"'
UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)


def validate_args(argv):
    if len(argv) < 2:
        return None, '缺少消息正文位置参数'
    if len(argv) > 2:
        return None, f'多余的位置参数：{" ".join(argv[2:])}'
    raw = argv[1]
    stripped = raw.strip()
    if not stripped:
        return None, '消息正文为空'
    if stripped.startswith('-'):
        return None, f'疑似误把选项参数当正文传入：{stripped}'
    if UUID_RE.match(stripped):
        return None, f'检测到裸 UUID（{stripped}），疑似误把对话 ID 当正文传入'
    return raw, None


def main():
    text, err = validate_args(sys.argv)
    if err:
        print(f'参数错误：{err}\n{USAGE}', file=sys.stderr)
        sys.exit(2)
    pages = json.load(urllib.request.urlopen('http://127.0.0.1:9334/json', timeout=5))
    page = [p for p in pages if p.get('type') == 'page' and 'quick.aws.com' in p.get('url', '')][0]
    ws = websocket.create_connection(page['webSocketDebuggerUrl'], timeout=30)

    def ev(expr):
        ws.send(json.dumps({'id': 1, 'method': 'Runtime.evaluate', 'params': {'expression': expr, 'returnByValue': True}}))
        while True:
            m = json.loads(ws.recv())
            if m.get('id') == 1:
                return m.get('result', {}).get('result', {}).get('value')

    try:
        js = (
            "(()=>{const t=document.querySelector('textarea');if(!t)return 'no-textarea';"
            "const s=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;"
            "s.call(t,%s);t.dispatchEvent(new Event('input',{bubbles:true}));return 'filled:'+t.value.length})()"
            % json.dumps(text)
        )
        print(ev(js))
        time.sleep(1)
        print(ev("(()=>{const b=[...document.querySelectorAll('button')].find(x=>!x.disabled&&(x.getAttribute('aria-label')||'').includes('发送'));if(b){b.click();return 'clicked'}return 'no-button'})()"))
        time.sleep(2)
        left = ev("(()=>{const t=document.querySelector('textarea');return t?t.value.trim().length:-1})()")
        hit = ev("document.body.innerText.includes(%s)" % json.dumps(text.strip()[:40]))
        print('composer_left', left, 'readback', hit)
        if left not in (0, 1) or hit is not True:
            print('DELIVERY_UNCONFIRMED: 清空或回读校验未通过，不得报送达', file=sys.stderr)
            sys.exit(3)
    finally:
        ws.close()


if __name__ == '__main__':
    main()
