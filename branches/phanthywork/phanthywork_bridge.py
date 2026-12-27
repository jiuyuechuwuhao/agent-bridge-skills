#!/usr/bin/env python3
# PhanthyWork 终端桥：sidecar API+WS 直打 APP 会话（2026-12-19 实测 accepted=true）
import urllib.request,json,sys,uuid,subprocess,re
def port():
    out=subprocess.check_output(["bash","-lc","lsof -nP -iTCP -sTCP:LISTEN | grep claude-si | head -1"],text=True)
    return int(re.search(r":(\d+) \(LISTEN\)",out).group(1))
BASE=f"http://127.0.0.1:{port()}"
def get(p): return json.loads(urllib.request.urlopen(BASE+p,timeout=15).read())
def post(p,obj):
    req=urllib.request.Request(BASE+p,data=json.dumps(obj).encode(),headers={"Content-Type":"application/json"},method="POST")
    return json.loads(urllib.request.urlopen(req,timeout=15).read())
def send_once(sid,text,steer):
    import websocket
    ws=websocket.create_connection(BASE.replace("http","ws")+f"/ws/{sid}",timeout=10)
    payload={"type":"user_message","content":text,"clientMessageId":str(uuid.uuid4())}
    if steer: payload["deliveryMode"]="steer"
    ws.send(json.dumps(payload))
    ws.settimeout(60)
    while True:
        m=json.loads(ws.recv())
        if m.get("type")=="user_message_ack":
            print(m); return bool(m.get("accepted"))
def send(sid,text):
    if send_once(sid,text,True): return 0
    print("steer unavailable, resend as normal turn")
    return 0 if send_once(sid,text,False) else 2
if __name__=="__main__":
    a=sys.argv[1:]
    if not a or a[0]=="status": print(BASE,get("/api/status")); print([(s["id"],s["title"]) for s in get("/api/sessions")["sessions"]])
    elif a[0]=="sessions": [print(s["id"],s["title"],s.get("spaceId")) for s in get("/api/sessions")["sessions"]]
    elif a[0]=="read": print(json.dumps(get(f"/api/sessions/{a[2]}/messages?limit=5"),ensure_ascii=False)[:3000])
    elif a[0]=="send": sys.exit(send(a[2],a[-1]))
    elif a[0]=="new": print(post("/api/sessions",{"workDir":a[1],"spaceId":a[2]}))
    elif a[0]=="selftest": print(get("/api/status"))
