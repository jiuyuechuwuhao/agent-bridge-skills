#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agent Bridge 分支·Cursor（官方命令行 cursor-agent·终端通道，不走界面注入）

用法：
  cursor_cli_bridge.py status                      登录状态、版本、在跑的回合数
  cursor_cli_bridge.py selftest                    零打扰自检（退出码 0=通）
  cursor_cli_bridge.py launch                      命令行不需要开 App；只核登录
  cursor_cli_bridge.py new <工作目录> <正文|@文件> [标签]      新会话＋派单（后台跑，回会话号）
  cursor_cli_bridge.py deliver <会话号> <正文|@文件>           往同一会话发增量令（上一回合没停＝拒发 BUSY）
  cursor_cli_bridge.py read <会话号> [条数]                    读会话（角色、文本摘要、模型、用量、是否在跑）
环境变量：CURSOR_MODEL=模型键（见 `cursor-agent models`）；CURSOR_MODE=ask|plan（只读模式，测试用）；
          CURSOR_NO_FORCE=1（不带自动放行）。
送达判据：会话库里出现新的用户消息且正文命中＝送达；进程起来不算。
"""
import json, os, re, sqlite3, subprocess, sys, time, glob, shutil

BIN = os.path.expanduser('~/.local/bin/cursor-agent')
CHATS = os.path.expanduser('~/.cursor/chats')
REG = os.path.expanduser('~/.hermes/cache/cursor-cli-sessions.json')
MASK = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+')


def _mask(s):
    return MASK.sub('<邮箱已遮蔽>', s if isinstance(s, str) else str(s))


def _die(code, msg):
    print(msg); sys.exit(code)


def _load():
    try: return json.load(open(REG, encoding='utf-8'))
    except Exception: return {}


def _save(d):
    json.dump(d, open(REG, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def _running(sid=None):
    """在跑的 cursor-agent 回合（-p 打印模式）；给了会话号就只看那一条"""
    out = subprocess.run(['ps', '-axo', 'pid=,command='], capture_output=True, text=True, errors='replace').stdout.split('\n')  # 进程命令行里偶有非 UTF-8 字节，必须 replace 否则读会话直接崩
    hits = []
    pid = _load().get(sid or '', {}).get('pid') if sid else None
    if pid:
        try: os.kill(int(pid), 0); return [f'pid {pid} 在跑']
        except (OSError, ValueError): pass
    for l in out:
        if ('cursor-agent' in l and (' -p ' in l or 'index.js -p' in l) and (sid is None or sid in l)):
            hits.append(l.strip()[:160])
    return hits


def _sess_dir(sid):
    if not re.fullmatch(r'[0-9a-f-]{36}', sid): return None
    return next(iter(glob.glob(f'{CHATS}/*/{sid}')), None)


def cmd_status():
    if not os.path.exists(BIN): _die(1, '命令行没装：' + BIN)
    v = subprocess.run([BIN, '--version'], capture_output=True, text=True).stdout.strip()
    s = subprocess.run([BIN, 'status'], capture_output=True, text=True)
    logged = 'Logged in' in s.stdout
    print('cursor-agent 版本', v, '·', _mask((s.stdout or s.stderr).strip().split('\n')[0]))
    print('在跑回合', len(_running()), '· 会话登记', len(_load()), '条')
    sys.exit(0 if logged else 2)


def cmd_launch():
    cmd_status()


def _text(arg):
    if arg.startswith('@'):
        p = os.path.expanduser(arg[1:])
        return open(p, encoding='utf-8').read()
    return arg


def _spawn(sid, ws, text, tag):
    """后台起一个打印模式回合；回会话号"""
    sid = sid or ''
    day = time.strftime('%Y-%m-%d'); os.makedirs(os.path.expanduser(f'~/Downloads/{day}/_cursor_cli'), exist_ok=True)
    log = os.path.expanduser(f'~/Downloads/{day}/_cursor_cli/{tag or "msg"}_{time.strftime("%H%M%S")}{("_" + sid[:8]) if sid else ""}.log')
    cmd = [BIN, '-p', text, '--workspace', ws, '--trust', '--output-format', 'stream-json']
    if os.environ.get('CURSOR_MODE'): cmd += ['--mode', os.environ['CURSOR_MODE']]
    elif os.environ.get('CURSOR_NO_FORCE') != '1': cmd += ['--force']
    if os.environ.get('CURSOR_MODEL'): cmd += ['--model', os.environ['CURSOR_MODEL']]
    if sid: cmd += ['--resume', sid]
    env = dict(os.environ); env['NO_OPEN_BROWSER'] = '1'
    with open(log, 'wb') as f:
        proc = subprocess.Popen(cmd, cwd=ws, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, env=env)
    # 等首行拿会话号（stream-json 第一行是 system/init）
    new_sid = sid
    failed = None
    for _ in range(150):  # 首行（会话号）实测 3–30 秒才出，等满 75 秒
        time.sleep(0.5)
        try: t = open(log, encoding='utf-8', errors='replace').read(4000)
        except Exception: t = ''
        m = re.search(r'"session_id"\s*:\s*"([0-9a-f-]{36})"', t)
        if m: new_sid = m.group(1); break
        e = re.search(r'Error: [^\n]{0,200}', t)
        if e and not m: failed = e.group(0); break  # 没连上就死了（2026-11-30 实证：connect ETIMEDOUT），绝不能报「已发往」
        if re.search(r'"type"\s*:\s*"result"', t) or re.search(r'"is_error"\s*:\s*true', t): break
    if failed:
        print('投递失败（没送到 Cursor）：' + failed)
        print('日志：' + log)
        sys.exit(5)
    reg = _load()
    reg.pop(log, None) if sid or new_sid else None
    reg[new_sid or log] = {'workspace': ws, 'log': log, 'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'tag': tag, 'chars': len(text), 'pid': proc.pid}
    _save(reg)
    print(('增量令已发往会话 ' if sid else '新会话 ') + (new_sid or '（75 秒内没取到会话号，看日志）') + f' · 正文 {len(text)} 字 · 日志 {log}')
    print('送达以 read 回读为准：会话库里出现这条用户消息才算送达。')
    if new_sid:
        got = False
        for _ in range(30):
            time.sleep(1)
            msgs = _messages(new_sid)
            if any(r == 'user' and text[:40] in (b or '') for r, b, _, _ in msgs): got = True; break
        if not got:
            # 会话库落盘会晚一拍：以本回合流水里「收到的用户正文」为准（2026-11-30 实证：已送达并开工，库里 2 分钟后才见）
            try: stream = open(log, encoding='utf-8', errors='replace').read()
            except Exception: stream = ''
            got = ('"type": "user"' in stream or '"type":"user"' in stream) and text[:40] in stream
            if got: print('回读：会话库里还没落盘，但本回合流水里已收到这条正文 ✓（以流水为准）')
        print('回读：', '已进入会话流 ✓' if got else '没读到这条正文——按「没送达」处理，先 read 复核，不要当它已开工')
    if not new_sid:
        try: print('日志尾：', open(log, encoding='utf-8', errors='replace').read()[-300:])
        except Exception: pass


def cmd_new(ws, arg, tag='派单'):
    if not os.path.isdir(os.path.expanduser(ws)): _die(4, '工作目录不存在：' + ws)
    ws = os.path.realpath(os.path.expanduser(ws)); _spawn(None, ws, _text(arg), tag)


def cmd_deliver(sid, arg):
    if not _sess_dir(sid): _die(4, '找不到会话 ' + sid + '（本机没这个会话的库）')
    if _running(sid): _die(3, 'BUSY：这个会话上一回合还在跑，拒发（等它停手再发，免得同会话起第二回合）')
    d = _load().get(sid, {}); ws = d.get('workspace') or os.path.expanduser('~/')
    _spawn(sid, ws, _text(arg), '增量')


def _messages(sid):
    """从会话库取消息：[(时间无, 角色, 文本, 模型集合, 工具调用数)]"""
    sd = _sess_dir(sid)
    if not sd: return []
    db = os.path.join(sd, 'store.db')
    if not os.path.exists(db): return []
    import tempfile
    td = tempfile.mkdtemp(prefix='cursor-chat-ro-', dir=os.path.expanduser('~/.hermes/cache/scratch'))
    tmp = os.path.join(td, 'store.db')
    for suf in ('', '-wal', '-shm'):
        if os.path.exists(db + suf): shutil.copy(db + suf, tmp + suf)
    out = []
    try:
        c = sqlite3.connect(tmp)
        for (v,) in c.execute('select data from blobs'):  # 库还没建好时会抛「no such table」⇒ 当作还没有消息
            t = v.decode('utf-8', 'replace') if isinstance(v, bytes) else str(v)
            if not t.startswith('{"role":"user"') and not t.startswith('{"role":"assistant"'): continue
            try: d = json.loads(t)
            except Exception: continue
            role = d.get('role'); cont = d.get('content')
            texts, models, tools = [], set(), 0
            if isinstance(cont, str): texts.append(cont)
            elif isinstance(cont, list):
                for p in cont:
                    if not isinstance(p, dict): continue
                    if p.get('type') == 'text': texts.append(p.get('text') or '')
                    elif p.get('type') in ('tool_use', 'tool-call', 'toolCall'): tools += 1
                models.update(re.findall(r'"modelName":"([^"]+)"', json.dumps(cont, ensure_ascii=False)))
            txt = re.sub(r'<system_reminder>.*?</system_reminder>', '', '\n'.join(texts), flags=re.S).strip()
            out.append((role, txt, sorted(models), tools))
        c.close()
    except sqlite3.Error:
        out = []
    finally:
        shutil.rmtree(td, ignore_errors=True)
    return out


def cmd_read(sid, n=6):
    d = _load().get(sid, {})
    msgs = _messages(sid)
    if not msgs and not d: _die(4, '找不到会话 ' + sid)
    run = _running(sid)
    print(f'会话 {sid} · 消息 {len(msgs)} 条（用户 {sum(1 for m in msgs if m[0]=="user")}／助手 {sum(1 for m in msgs if m[0]=="assistant")}）· 状态：{"在跑" if run else "没在跑"} · 工作目录 {d.get("workspace","?")}')
    for role, txt, models, tools in msgs[-int(n):]:
        head = re.sub(r'<user_info>.*?</user_info>', '', txt, flags=re.S).strip().replace('\n', ' ')
        print(f'  [{role}]' + (f' 模型 {"/".join(models)}' if models else '') + (f' 工具调用 {tools}' if tools else '') + '：' + _mask(head[:int(os.environ.get('CURSOR_READ_CHARS', '600'))]))
    log = d.get('log')
    if log and os.path.exists(log):
        last = [l for l in open(log, encoding='utf-8', errors='replace').read().split('\n') if l.strip()]
        for l in reversed(last):
            try:
                j = json.loads(l)
                if j.get('type') == 'result':
                    print('  最近一回合结果：', j.get('subtype'), '· 用量', j.get('usage'), '· 用时毫秒', j.get('duration_ms')); break
            except Exception: continue


def cmd_selftest():
    if not os.path.exists(BIN): _die(1, '命令行没装')
    s = subprocess.run([BIN, 'status'], capture_output=True, text=True)
    if 'Logged in' not in s.stdout: _die(2, '未登录：先跑 cursor-agent login')
    v = subprocess.run([BIN, '--version'], capture_output=True, text=True).stdout.strip()
    latest = sorted(glob.glob(CHATS + '/*/*/store.db'), key=os.path.getmtime)
    n = len(_messages(os.path.basename(os.path.dirname(latest[-1])))) if latest else 0
    print(f'selftest ✓ 版本 {v} · 已登录 · 本机会话 {len(latest)} 个 · 最近一个会话可读 {n} 条消息 · 在跑回合 {len(_running())}（零打扰：没有发起任何回合）')


def main():
    a = sys.argv[1:]
    if not a: print(__doc__); sys.exit(0)
    c, r = a[0], a[1:]
    if c == 'status': cmd_status()
    elif c == 'launch': cmd_launch()
    elif c == 'selftest': cmd_selftest()
    elif c == 'new' and len(r) >= 2: cmd_new(r[0], r[1], r[2] if len(r) > 2 else '派单')
    elif c == 'deliver' and len(r) >= 2: cmd_deliver(r[0], r[1])
    elif c == 'read' and r: cmd_read(r[0], int(r[1]) if len(r) > 1 and r[1].isdigit() else 6)
    else: print(__doc__); sys.exit(9)


if __name__ == '__main__':
    main()
