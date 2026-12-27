#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trae CN CDP DOM 探针 —— 找真实的输入框与发送按钮"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from trae_cn_bridge import cdp_run_js, cdp_alive

if not cdp_alive():
    print("CDP 未开"); sys.exit(2)

print("════ ① 候选输入框（textarea / contenteditable / 富文本编辑器）════")
r = cdp_run_js("""(()=>{
  const out=[];
  const push=(el,kind)=>{ if(!el) return;
    const r=el.getBoundingClientRect();
    if(r.width<50||r.height<10) return;
    out.push({kind, tag:el.tagName, cls:(el.className||'').toString().slice(0,90),
      ce:el.getAttribute('contenteditable'), ph:el.getAttribute('placeholder')||'',
      aria:el.getAttribute('aria-label')||'', w:Math.round(r.width), h:Math.round(r.height)});
  };
  document.querySelectorAll('textarea').forEach(e=>push(e,'textarea'));
  document.querySelectorAll('[contenteditable="true"],[contenteditable=""]').forEach(e=>push(e,'contenteditable'));
  document.querySelectorAll('[role="textbox"]').forEach(e=>push(e,'role=textbox'));
  return JSON.stringify(out.slice(0,12));
})()""")
print(" ", r[:2000])

print("\n════ ② 候选按钮（aria-label / 类名含 发送|Send|submit）════")
r2 = cdp_run_js("""(()=>{
  const out=[];
  document.querySelectorAll('button,[role=button],a').forEach(el=>{
    const t=(el.getAttribute('aria-label')||el.title||el.textContent||'').trim();
    const cls=(el.className||'').toString();
    if(/发送|Send|submit/i.test(t) || /send|submit/i.test(cls)){
      const r=el.getBoundingClientRect();
      out.push({t:t.slice(0,30), cls:cls.slice(0,80), disabled:!!el.disabled, w:Math.round(r.width), h:Math.round(r.height)});
    }
  });
  return JSON.stringify(out.slice(0,12));
})()""")
print(" ", r2[:1800])

print("\n════ ③ 页面结构速览（找聊天容器）════")
r3 = cdp_run_js("""(()=>{
  const names=[];
  document.querySelectorAll('[class*="chat"],[class*="editor"],[class*="input"],[class*="assistant"]').forEach(el=>{
    const c=(el.className||'').toString().split(' ')[0];
    if(c && names.indexOf(c)<0) names.push(c);
  });
  return JSON.stringify(names.slice(0,40));
})()""")
print(" ", r3[:1500])