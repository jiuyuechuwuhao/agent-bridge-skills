#!/usr/bin/env node
/**
 * AWS Quick 会话内容抓取（巡航判活正典·Owner 2026-11-22 钉）
 * 用法：
 *   node aws_quick_read_chat.mjs                                  // 列出全部对话（ID+标题+最后消息时间）
 *   node aws_quick_read_chat.mjs <对话ID|线名> [条数]              // 抓指定对话尾部消息（默认 6 条）
 * 数据源：渲染进程 localStorage['quickwork-chat-storage']（经 CDP 9288）·云架构无本地文件
 * 判读：role=user＝总协调派单｜role=assistant＝它的回复/进展；「Interrupted by user」＝回合被打断
 */
import http from 'http';

const CDP = 9288;
const res = await fetch(`http://127.0.0.1:${CDP}/json`);
const pages = await res.json();
const page = pages.find(p => p.type === 'page') || pages[0];
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((res2, rej) => { ws.onopen = res2; ws.onerror = rej; });
let msgId = 1;
const js = (expr) => new Promise((resolve, reject) => {
  const id = ++msgId;
  ws.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression: expr, returnByValue: true } }));
  const on = (e) => { const d = JSON.parse(e.data); if (d.id === id) { ws.removeEventListener('message', on); d.error ? reject(new Error(JSON.stringify(d.error))) : resolve(d.result?.result?.value); } };
  ws.addEventListener('message', on);
});

const arg = process.argv[2];
const count = parseInt(process.argv[3] || '6', 10);

if (!arg) {
  const list = await js(`(()=>{try{const st=JSON.parse(localStorage.getItem('quickwork-chat-storage')).state;return JSON.stringify(Object.entries(st.conversations||{}).map(([k,v])=>({id:k,title:(v.title||'').slice(0,30),updated:v.updatedAt,msgs:(v.messages||[]).length})).sort((a,b)=>b.updated-a.updated));}catch(e){return 'ERR:'+e.message;}})()`);
  console.log('对话清单（按更新时间排序）：');
  for (const c of JSON.parse(list)) console.log(`  ${c.id}  「${c.title}」  ${c.msgs}条  ${new Date(c.updated).toLocaleString('zh-CN')}`);
} else {
  const isId = /^[0-9a-f-]{36}$/.test(arg);
  const data = await js(`(()=>{try{
    const st=JSON.parse(localStorage.getItem('quickwork-chat-storage')).state;
    const chats=st.conversations||{};
    let id=${JSON.stringify(arg)};
    if(!${isId}){ for(const[k,v]of Object.entries(chats)){if(v&&v.title===${JSON.stringify(arg)}){id=v.id;break;}} }
    const c=chats[id]||chats[${JSON.stringify(arg)}];
    if(!c) return 'NOT_FOUND:'+id;
    const msgs=(c.messages||[]).slice(-${count}).map(m=>({role:m.role,text:(typeof m.content==='string'?m.content:(m.content||[]).map(x=>x.text||'').join('')).slice(0,400),ts:m.createdAt}));
    return JSON.stringify({id,title:c.title,msgs});
  }catch(e){return 'ERR:'+e.message;}})()`);
  if (String(data).startsWith('ERR') || String(data).startsWith('NOT_FOUND')) { console.error(data); process.exit(1); }
  const j = JSON.parse(data);
  console.log(`「${j.title}」（${j.id.slice(0,8)}…）尾部 ${j.msgs.length} 条：`);
  for (const m of j.msgs.reverse()) {
    const t = m.ts ? new Date(m.ts).toLocaleString('zh-CN', {hour12:false}) : '?';
    console.log(`\n[${m.role}] ${t}\n  ${m.text.replace(/\n/g, '\n  ')}`);
  }
}
ws.close();
