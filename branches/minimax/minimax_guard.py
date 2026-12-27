#!/usr/bin/env python3
# MiniMax 一击即中守卫：①框有残留且不忙→自动送达 ②观察器回执核验（观察器死了就复活）
# 巡航每轮调用
import sys, os, time, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import minimax_bridge as b

st = b._state()
n = st.get('composer_len', -1)
busy = st.get('busy')

# ② 观察器回执核验：框仍有正文＋不忙＋无活观察器 → 重挂观察器（或直接送达）
rcpt = b._PORT_FILE.parent / 'last-delivery.json'
if n > 1 and not busy and st.get('send_div'):
    # 直接送达（比复活观察器更快）
    ok = b.send_existing()
    print(f'GUARD residual={n} healed={ok} after={b._state().get("composer_len")}')
    sys.exit(0 if ok else 6)

# ① 回执状态报知：上一笔入队单是否已送达
try:
    d = json.load(open(rcpt))
    print(f'GUARD last-delivery delivered={d.get("delivered")} at={d.get("at")} in_stream={d.get("in_stream")}')
except Exception:
    print(f'GUARD ok composer_len={n} busy={busy} (无回执记录)')
    sys.exit(0)
sys.exit(0)
