import json,sys,time,urllib.request,websocket
def page():
 pages=json.load(urllib.request.urlopen('http://127.0.0.1:9334/json'))
 return [p for p in pages if p.get('type')=='page' and 'quick.aws.com' in p.get('url','')][0]
def ev(expr):
 ws=websocket.create_connection(page()['webSocketDebuggerUrl'],timeout=30)
 ws.send(json.dumps({'id':1,'method':'Runtime.evaluate','params':{'expression':expr,'returnByValue':True}}))
 while True:
  m=json.loads(ws.recv())
  if m.get('id')==1: return m.get('result',{}).get('result',{}).get('value')
cmd=sys.argv[1]
if cmd=='new':
 print(ev("(()=>{const e=[...document.querySelectorAll('*')].find(x=>x.children.length===0&&x.textContent.trim()==='新对话');if(e){e.click();return 'clicked-new'}return 'not-found'})()"))
 time.sleep(2); print(page()['url'])
elif cmd=='goto':
 cid=sys.argv[2]
 print(ev("location.href='https://quick.aws.com/sn/account/757681542263/start/chat?conversationId=%s';'nav'"%cid))
 time.sleep(3); print(page()['url'])
elif cmd=='draft':
 text=sys.argv[2]
 js="(()=>{const t=document.querySelector('textarea');if(!t)return 'no';const s=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;s.call(t,%s);t.dispatchEvent(new Event('input',{bubbles:true}));return 'draft:'+t.value})()"%json.dumps(text)
 print(ev(js))
elif cmd=='clear':
 print(ev("(()=>{const t=document.querySelector('textarea');const s=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;s.call(t,'');t.dispatchEvent(new Event('input',{bubbles:true}));return 'cleared'})()"))
