import json,sys,time,urllib.request
import websocket
text=sys.argv[1]
pages=json.load(urllib.request.urlopen('http://127.0.0.1:9334/json'))
page=[p for p in pages if p.get('type')=='page' and 'quick.aws.com' in p.get('url','')][0]
ws=websocket.create_connection(page['webSocketDebuggerUrl'],timeout=30)
def ev(expr):
 ws.send(json.dumps({'id':1,'method':'Runtime.evaluate','params':{'expression':expr,'returnByValue':True}}))
 while True:
  m=json.loads(ws.recv())
  if m.get('id')==1: return m.get('result',{}).get('result',{}).get('value')
js="""(()=>{const t=document.querySelector('textarea');if(!t)return 'no-textarea';const s=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;s.call(t,%s);t.dispatchEvent(new Event('input',{bubbles:true}));return 'filled:'+t.value.length})()""" % json.dumps(text)
print(ev(js))
time.sleep(1)
print(ev("(()=>{const b=[...document.querySelectorAll('button')].find(x=>!x.disabled&&(x.getAttribute('aria-label')||'').includes('发送'));if(b){b.click();return 'clicked'}return 'no-button'})()"))
time.sleep(2)
print('readback',ev("document.body.innerText.includes(%s)" % json.dumps(text[:40])))
