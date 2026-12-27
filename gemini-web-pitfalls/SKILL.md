---
name: gemini-web-pitfalls
description: Use when Gemini 网页通道派单出现残文/乱码/半截文件时
---

# gemini-web 输入框残文坑（2026-12-17 夜战实测）

- send 失败/超时后残文会留在 composer（框架管控 DIV·execCommand/textContent/Range 选择删除均清不动·勿再跟框架斗）。
- 铁律：每次派单前先 `status` 验 composer 是否干净；若残留＝已送达件的副本，直接重发全文并加【更正·以此条为准】头，勿试图清框。
- 长派单先写临时文件（heredoc）再 send；禁 printf 含 % 的中文串（格式符翻车产出半截文件→SUBMITTED 空件）。
- 双 tab 陷阱：9335 的 /json 里有两个 gemini tab（含 accounts 登录页）——CDP 直操必须按 title 过滤目标 tab，且 mweb 变体 DOM 无 contenteditable 常规结构。
