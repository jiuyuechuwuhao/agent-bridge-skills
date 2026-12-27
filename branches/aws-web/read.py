import json,urllib.request,websocket
pages=json.load(urllib.request.urlopen('http://127.0.0.1:9334/json'))
page=[p for p in pages if p.get('type')=='page' and 'quick.aws.com' in p.get('url','')][0]
ws=websocket.create_connection(page['webSocketDebuggerUrl'],timeout=30)
ws.send(json.dumps({'id':1,'method':'Runtime.evaluate','params':{'expression':'document.body.innerText.slice(-1200)','returnByValue':True}}))
while True:
 m=json.loads(ws.recv())
 if m.get('id')==1:
  print(m['result']['result'].get('value')); break
