#!/usr/bin/env python3
"""grok-bot read/status v2 —— 终端直读（后端持久层，秒出，不碰 GUI）
用法：
  grokbot_read.py                    # 会话清单：id | 名称 | 最新消息 | unread
  grokbot_read.py <id前缀>           # 只看指定会话
  grokbot_read.py flow [N]           # 完整对话流：各会话日志最近 N 条（默认 10）
数据源：~/Library/Application Support/Grok Bot/sand-client-persistence/*.blob（只读）
说明：
  · schema v4 blob = 会话清单（rows）
  · schema v1 blob 含 entries = 单会话完整消息流（kind: send-message/message/voice-call）
    （kind 方向标注可能不精确，以内容为准）
"""
import json, glob, sys, os, time

BASE = os.path.expanduser('~/Library/Application Support/Grok Bot/sand-client-persistence')
argv = sys.argv[1:]
mode, flt, n = 'list', '', 10
if argv and argv[0] == 'flow':
    mode = 'flow'
    n = int(argv[1]) if len(argv) > 1 else 10
elif argv:
    flt = argv[0]

def ts(ms):
    return time.strftime('%m-%d %H:%M', time.localtime(ms / 1000))

if mode == 'flow':
    for f in glob.glob(os.path.join(BASE, '*.blob')):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        entries = d.get('value', {}).get('entries') if isinstance(d.get('value'), dict) else None
        if not entries:
            continue
        print(f'=== 对话日志 {os.path.basename(f)[:20]}… 共 {len(entries)} 条，最近 {n} 条 ===')
        for e in entries[-n:]:
            kind = e.get('kind', '?')
            who = '我→' if kind == 'send-message' else ('Bot←' if kind == 'message' else f'[{kind}]')
            c = str(e.get('message', {}).get('content', '')).replace('\n', ' ')
            print(f"{ts(e.get('timestampMs', 0))} {who} {c[:90]}")
else:
    rows = []
    for f in glob.glob(os.path.join(BASE, '*.blob')):
        try:
            d = json.load(open(f))
            for r in d.get('value', {}).get('rows', []):
                if r.get('id'):
                    rows.append(r)
        except Exception:
            pass
    seen = set()
    for r in sorted(rows, key=lambda x: x.get('updatedAt', 0), reverse=True):
        rid = r['id']
        if rid in seen or not rid.startswith(flt):
            continue
        seen.add(rid)
        flag = '🔴未读' if r.get('unreadCount') else '  '
        print(f"{rid[:8]} {flag} {ts(r.get('updatedAt', 0))} | {r.get('name')} | 最新: {str(r.get('lastEntry', {}).get('text', ''))[:80]}")
    if not rows:
        print('（未发现会话——app 未运行过或存储为空）')
