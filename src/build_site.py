"""Render the unified AI market-event calendar (self-contained HTML, zero CDN)."""
from __future__ import annotations

import datetime as dt
import html
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.config import SITE_DIR, today_local
from src.event_window import visible_day
from src.events_model import CATEGORIES, IMPORTANCE_ZH, Event

DISCLAIMER = (
    "数据来源:财报与预期来自 Yahoo Finance(yfinance);宏观/货币政策日期来自 BLS/BEA/ISM/ADP/"
    "密歇根大学/Eurostat/美联储/日本央行等官方发布日历;期权到期/指数重构为日历推算;发布会/政策监管/IPO 为人工整理或 Nasdaq 抓取。日期可能变动或为预估,"
    "财报/IPO 精确日期与盘前盘后请以公司 IR 或来源链接为准。本页仅供研究参考,不构成投资建议。"
)

_WD = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

_ACTION_LABEL = {
    "earnings": "看财报 / 电话会",
    "macro": "看数据发布",
    "industry": "看数据发布",
    "fed": "看声明 / 发布会",
    "conference": "看直播 / 主题演讲",
    "policy": "看裁决 / 公告",
    "ipo": "看招股 / 行情",
    "options": "了解详情",
    "index": "了解详情",
}

# Crisp inline SVGs (consistent 1.7px stroke, zero emoji chrome).
_ICO_MARK = (
    '<svg class="brand-mark" width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
    '<rect x="2.5" y="3.5" width="19" height="17" rx="3.5" stroke="currentColor" stroke-width="1.7"/>'
    '<path d="M2.5 8.5h19" stroke="currentColor" stroke-width="1.7"/>'
    '<path d="M7.5 2v3M16.5 2v3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    '<rect x="6.5" y="11.8" width="3.2" height="3.2" rx="0.9" fill="var(--accent)"/>'
    '<rect x="11.4" y="11.8" width="6.1" height="1.5" rx="0.75" fill="currentColor" opacity=".45"/>'
    '<rect x="11.4" y="14.9" width="4.2" height="1.5" rx="0.75" fill="currentColor" opacity=".3"/>'
    '</svg>'
)
_ICO_CAL = (
    '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<rect x="2" y="3" width="12" height="11" rx="2" stroke="currentColor" stroke-width="1.5"/>'
    '<path d="M2 6.5h12M5.5 1.75v2.5M10.5 1.75v2.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>'
    '</svg>'
)
_ICO_DOWN = (
    '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<path d="M8 2.5v7.5m0 0L5.25 7.25M8 10l2.75-2.75M2.75 12.75h10.5" '
    'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)
_ICO_THEME = (
    '<svg class="ico-moon" width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<path d="M13.2 9.9A5.4 5.4 0 0 1 6.1 2.8a5.5 5.5 0 1 0 7.1 7.1Z" '
    'stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>'
    '</svg>'
    '<svg class="ico-sun" width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<circle cx="8" cy="8" r="2.75" stroke="currentColor" stroke-width="1.5"/>'
    '<path d="M8 1.75v1.5M8 12.75v1.5M1.75 8h1.5M12.75 8h1.5M3.6 3.6l1.05 1.05M11.35 11.35l1.05 1.05M12.4 3.6l-1.05 1.05M4.65 11.35L3.6 12.4" '
    'stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>'
    '</svg>'
)
_ICO_SEARCH = (
    '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<circle cx="7.2" cy="7.2" r="4.6" stroke="currentColor" stroke-width="1.5"/>'
    '<path d="M10.7 10.7L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>'
    '</svg>'
)
_ICO_EXT = (
    '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<path d="M5.5 3.5h7v7M12.2 3.8L4 12" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)
_ICO_WARN = (
    '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<path d="M8 2.4L14.2 13H1.8L8 2.4Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>'
    '<path d="M8 6.2v3.3M8 11.3h.01" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
    '</svg>'
)
_ICO_CHEVRON = (
    '<svg class="chev" width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<path d="M4.5 6.25L8 9.75l3.5-3.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)

_CSS = """
:root{
  --bg:#f4f6f9;
  --surface:#ffffff;
  --surface-2:#f8fafc;
  --surface-hover:#f1f5f9;
  --ink:#0b1220;
  --ink-2:#334155;
  --muted:#64748b;
  --line:#e2e8f0;
  --line-strong:#cbd5e1;
  --accent:#1d4ed8;
  --accent-soft:#eff6ff;
  --accent-line:#bfdbfe;
  --high:#dc2626;
  --high-bg:#fef2f2;
  --high-line:#fecaca;
  --warn:#b45309;
  --warn-bg:#fffbeb;
  --warn-line:#fde68a;
  --pos:#15803d;
  --pos-bg:#f0fdf4;
  --neg:#b91c1c;
  --neg-bg:#fef2f2;
  --cat-earnings:#1d4ed8;
  --cat-macro:#6d28d9;
  --cat-fed:#dc2626;
  --cat-policy:#be185d;
  --cat-conference:#0e7490;
  --cat-industry:#b45309;
  --cat-ipo:#15803d;
  --cat-options:#a16207;
  --cat-index:#475569;
  --shadow-sm:0 1px 2px rgba(15,23,42,.04);
  --radius-sm:6px;
  --radius-md:10px;
  --radius-lg:12px;
  --font-sans:-apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI","PingFang SC","Hiragino Sans GB","Noto Sans CJK SC","Microsoft YaHei",sans-serif;
  --font-mono:"SF Mono","JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  color-scheme:light;
}
[data-theme="dark"]{
  --bg:#0a0d12;
  --surface:#111620;
  --surface-2:#161d2b;
  --surface-hover:#1c2536;
  --ink:#eef2f7;
  --ink-2:#b6c2d4;
  --muted:#8494ab;
  --line:#1f293a;
  --line-strong:#304059;
  --accent:#60a5fa;
  --accent-soft:rgba(96,165,250,.13);
  --accent-line:rgba(96,165,250,.32);
  --high:#f87171;
  --high-bg:rgba(248,113,113,.13);
  --high-line:rgba(248,113,113,.3);
  --warn:#fbbf24;
  --warn-bg:rgba(251,191,36,.12);
  --warn-line:rgba(251,191,36,.28);
  --pos:#4ade80;
  --pos-bg:rgba(74,222,128,.13);
  --neg:#f87171;
  --neg-bg:rgba(248,113,113,.13);
  --cat-earnings:#60a5fa;
  --cat-macro:#a78bfa;
  --cat-fed:#f87171;
  --cat-policy:#f472b6;
  --cat-conference:#22d3ee;
  --cat-industry:#fbbf24;
  --cat-ipo:#4ade80;
  --cat-options:#facc15;
  --cat-index:#94a3b8;
  --shadow-sm:0 1px 2px rgba(0,0,0,.3);
  color-scheme:dark;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth;overflow-x:clip}
body{
  margin:0;
  background:var(--bg);
  color:var(--ink);
  font-family:var(--font-sans);
  font-size:14px;
  line-height:1.55;
  overflow-x:clip;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}
::selection{background:var(--accent-soft);color:var(--accent)}
a{color:var(--accent);text-decoration:none;text-underline-offset:3px}
a:hover{text-decoration:underline}
button,input{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.num{font-variant-numeric:tabular-nums}
.hide{display:none!important}

/* Shell */
.wrap{max-width:1120px;margin:0 auto;padding:0 20px}
.topbar{
  background:var(--surface);
  border-bottom:1px solid var(--line);
}
.topbar-in{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:16px;
  padding:16px 0;
  flex-wrap:wrap;
}
.brand{display:flex;align-items:center;gap:12px;min-width:0}
.brand-mark{color:var(--ink);flex-shrink:0}
.brand-text{min-width:0}
h1{
  margin:0;
  font-size:19px;
  font-weight:700;
  letter-spacing:-.02em;
  line-height:1.2;
}
.upd{
  margin-top:3px;
  font-size:12.5px;
  color:var(--muted);
  font-variant-numeric:tabular-nums;
}
.top-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.top-search{position:relative;display:flex;align-items:center}
.top-search svg{position:absolute;left:9px;color:var(--muted);pointer-events:none}
.search-input{
  height:32px;
  width:210px;
  padding:0 26px 0 28px;
  border-radius:var(--radius-sm);
  border:1px solid var(--line-strong);
  background:var(--surface-2);
  color:var(--ink);
  font-size:12.5px;
  transition:border-color .15s ease,background .15s ease,width .18s ease;
}
.search-input::placeholder{color:var(--muted)}
.search-input:focus{border-color:var(--accent);background:var(--surface);width:248px;outline:none}
.search-clear{
  position:absolute;
  right:6px;
  width:18px;
  height:18px;
  border:0;
  border-radius:999px;
  background:var(--surface-hover);
  color:var(--muted);
  font-size:12px;
  line-height:1;
  cursor:pointer;
  display:none;
  align-items:center;
  justify-content:center;
}
.search-clear.show{display:inline-flex}
.btn{
  display:inline-flex;
  align-items:center;
  gap:6px;
  height:32px;
  padding:0 11px;
  border-radius:var(--radius-sm);
  border:1px solid var(--line-strong);
  background:var(--surface);
  color:var(--ink-2);
  font-size:12.5px;
  font-weight:500;
  cursor:pointer;
  transition:background .15s ease,border-color .15s ease,color .15s ease;
  white-space:nowrap;
}
.btn:hover{background:var(--surface-hover);border-color:var(--muted);color:var(--ink);text-decoration:none}
.btn-primary{
  background:var(--ink);
  border-color:var(--ink);
  color:var(--surface);
}
.btn-primary:hover{opacity:.9;background:var(--ink);border-color:var(--ink);color:var(--surface)}
[data-theme="dark"] .btn-primary{background:var(--accent);border-color:var(--accent);color:#08101e}
.theme-btn .ico-sun{display:none}
[data-theme="dark"] .theme-btn .ico-moon{display:none}
[data-theme="dark"] .theme-btn .ico-sun{display:inline}

/* 7-Day Catalyst Strip */
.strip-wrap{padding:18px 0 6px}
.strip-head{
  display:flex;
  align-items:baseline;
  justify-content:space-between;
  gap:12px;
  margin-bottom:10px;
  flex-wrap:wrap;
}
.strip-title{font-size:13px;font-weight:600;color:var(--ink-2)}
.strip-sub{font-size:12px;color:var(--muted)}
.strip{
  display:grid;
  grid-template-columns:repeat(7,minmax(0,1fr));
  gap:8px;
}
.day-tile{
  display:flex;
  flex-direction:column;
  justify-content:space-between;
  gap:8px;
  min-height:92px;
  padding:10px 11px;
  background:var(--surface);
  border:1px solid var(--line);
  border-radius:var(--radius-md);
  color:var(--ink);
  text-decoration:none;
  transition:border-color .15s ease,background .15s ease,transform .15s ease;
}
.day-tile:hover{border-color:var(--line-strong);background:var(--surface-2);text-decoration:none}
.day-tile.is-today{border-color:var(--accent);box-shadow:inset 0 2px 0 var(--accent)}
.day-tile.is-empty{background:var(--surface-2);opacity:.72;cursor:default}
.day-tile.is-empty:hover{border-color:var(--line);background:var(--surface-2)}
.day-tile.is-wknd{background:var(--surface-2)}
.dt-top{display:flex;align-items:baseline;justify-content:space-between;gap:4px}
.dt-date{font-size:14px;font-weight:700;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.dt-wd{font-size:11.5px;color:var(--muted);font-weight:500}
.day-tile.is-today .dt-wd{color:var(--accent);font-weight:600}
.dt-dots{display:flex;align-items:center;gap:4px;flex-wrap:wrap;min-height:8px}
.pip{width:6px;height:6px;border-radius:999px;background:var(--line-strong);flex-shrink:0}
.pip.p3{background:var(--high)}
.pip.p2{background:var(--accent)}
.dt-foot{display:flex;flex-direction:column;gap:2px}
.dt-count{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
.dt-lead{
  font-size:11.5px;
  color:var(--ink-2);
  font-weight:500;
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
}
.day-tile.has-high .dt-lead{color:var(--ink);font-weight:600}

/* Sticky Controls */
.controls-bar{
  position:sticky;
  top:0;
  z-index:20;
  background:rgba(244,246,249,.94);
  backdrop-filter:blur(10px);
  -webkit-backdrop-filter:blur(10px);
  border-bottom:1px solid var(--line);
  margin-top:10px;
}
[data-theme="dark"] .controls-bar{background:rgba(10,13,18,.92)}
.controls-in{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  padding:9px 0;
}
.legend{
  display:flex;
  align-items:center;
  gap:5px;
  flex:1 1 auto;
  min-width:0;
  flex-wrap:wrap;
}
.lg{
  display:inline-flex;
  align-items:center;
  gap:4px;
  height:27px;
  padding:0 8px;
  border-radius:999px;
  border:1px solid var(--line);
  background:var(--surface);
  color:var(--ink-2);
  font-size:11.5px;
  font-weight:500;
  cursor:pointer;
  user-select:none;
  white-space:nowrap;
  flex-shrink:0;
  transition:background .15s ease,border-color .15s ease,color .15s ease,opacity .15s ease;
}
.lg:hover{border-color:var(--line-strong);color:var(--ink)}
.lg.active{
  background:var(--ink);
  border-color:var(--ink);
  color:var(--surface);
}
[data-theme="dark"] .lg.active{background:var(--ink);color:#0b1220}
.lg.dim{opacity:.42}
.lg-dot{width:6px;height:6px;border-radius:999px;flex-shrink:0}
.lg-n{font-size:11px;opacity:.75;font-variant-numeric:tabular-nums}
.right-tools{display:flex;align-items:center;gap:7px;flex-shrink:0}
.high-toggle{
  display:inline-flex;
  align-items:center;
  gap:6px;
  height:28px;
  padding:0 10px;
  border-radius:var(--radius-sm);
  border:1px solid var(--line-strong);
  background:var(--surface);
  color:var(--ink-2);
  font-size:12px;
  font-weight:500;
  cursor:pointer;
  white-space:nowrap;
  transition:all .15s ease;
}
.high-toggle:hover{border-color:var(--high);color:var(--high)}
.high-toggle.on{background:var(--high-bg);border-color:var(--high-line);color:var(--high);font-weight:600}
.high-dot{width:6px;height:6px;border-radius:999px;background:var(--high)}

/* Main Content */
main.wrap{padding-top:14px;padding-bottom:48px}
.tz-note{font-size:12px;color:var(--muted);margin:0 0 12px}

/* Schedule Updates Banner */
.updates{
  background:var(--warn-bg);
  border:1px solid var(--warn-line);
  border-radius:var(--radius-md);
  padding:10px 14px;
  margin-bottom:16px;
}
.updates h2{
  margin:0 0 6px;
  font-size:12.5px;
  font-weight:700;
  color:var(--warn);
  display:flex;
  align-items:center;
  gap:6px;
}
.update-row{
  display:flex;
  align-items:baseline;
  justify-content:space-between;
  gap:10px;
  padding:5px 0;
  border-top:1px solid var(--warn-line);
  flex-wrap:wrap;
}
.update-row:first-of-type{border-top:0;padding-top:0}
.update-row:last-of-type{padding-bottom:0}
.update-main{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;min-width:0}
.update-title{font-weight:600;font-size:13px;color:var(--ink)}
.update-desc{font-size:12.5px;color:var(--ink-2)}
.update-link{font-size:12px;font-weight:600;white-space:nowrap}

/* Section Headings */
.sec-head{
  display:flex;
  align-items:baseline;
  justify-content:space-between;
  gap:12px;
  margin:28px 0 14px;
  padding-bottom:8px;
  border-bottom:1px solid var(--line);
}
.sec-head:first-of-type{margin-top:6px}
.sec-head h2{
  margin:0;
  font-size:16px;
  font-weight:700;
  letter-spacing:-.015em;
}
.sec-meta{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}

/* Day Groups: Sticky Left Date Rail + Event Stack */
.daygrp{
  display:grid;
  grid-template-columns:148px minmax(0,1fr);
  gap:18px;
  padding:14px 0;
  border-bottom:1px solid var(--line);
  scroll-margin-top:68px;
}
.daygrp:last-child{border-bottom:0}
.daygrp.pulse{animation:dayPulse .95s ease-out}
@keyframes dayPulse{
  0%{background:var(--accent-soft);border-radius:var(--radius-md)}
  100%{background:transparent}
}
.dayhdr{
  position:sticky;
  top:64px;
  align-self:start;
  padding-top:4px;
}
.day-iso{
  font-size:16px;
  font-weight:700;
  letter-spacing:-.02em;
  color:var(--ink);
  font-variant-numeric:tabular-nums;
  line-height:1.25;
}
.day-sub{
  margin-top:3px;
  font-size:12.5px;
  color:var(--muted);
  display:flex;
  align-items:center;
  gap:5px;
  flex-wrap:wrap;
}
.rel{color:var(--ink-2);font-weight:600}
.dayhdr.is-today .day-iso{color:var(--accent)}
.dayhdr.is-today .rel{
  display:inline-block;
  padding:1px 6px;
  border-radius:999px;
  background:var(--accent-soft);
  color:var(--accent);
  font-size:11px;
}
.day-cnt{margin-top:6px;font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.day-cards{display:flex;flex-direction:column;gap:10px;min-width:0}

/* Event Card */
.card{
  background:var(--surface);
  border:1px solid var(--line);
  border-radius:var(--radius-lg);
  padding:14px 16px;
  box-shadow:var(--shadow-sm);
  transition:border-color .15s ease,background .15s ease;
}
.card:hover{border-color:var(--line-strong)}
.card.is-high{
  border-color:var(--high-line);
  background:linear-gradient(180deg,var(--high-bg) 0%,var(--surface) 44px);
}
[data-theme="dark"] .card.is-high{
  background:linear-gradient(180deg,rgba(248,113,113,.09) 0%,var(--surface) 48px);
}
.card.is-low{background:var(--surface-2)}
.card-top{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  flex-wrap:wrap;
}
.meta-left{display:flex;align-items:center;gap:7px;flex-wrap:wrap;min-width:0}
.catb{
  display:inline-flex;
  align-items:center;
  gap:5px;
  padding:2px 8px;
  border-radius:999px;
  font-size:11.5px;
  font-weight:600;
  background:var(--surface-2);
  border:1px solid var(--line);
  color:var(--ink-2);
}
.cat-dot{width:6px;height:6px;border-radius:999px;flex-shrink:0}
.imp{
  font-size:11px;
  font-weight:600;
  padding:2px 7px;
  border-radius:999px;
  border:1px solid var(--line);
  color:var(--muted);
  background:var(--surface-2);
}
.imp3{background:var(--high-bg);border-color:var(--high-line);color:var(--high)}
.imp2{color:var(--ink-2)}
.imp1{opacity:.8}
.tbd{
  font-size:11px;
  font-weight:600;
  padding:2px 8px;
  border-radius:999px;
  border:1px dashed var(--warn-line);
  background:var(--warn-bg);
  color:var(--warn);
}
.when{
  margin-left:auto;
  font-family:var(--font-mono);
  font-size:12px;
  font-weight:500;
  color:var(--muted);
  font-variant-numeric:tabular-nums;
  white-space:nowrap;
}
.title-row{
  display:flex;
  align-items:baseline;
  gap:8px;
  flex-wrap:wrap;
  margin-top:8px;
}
.title{
  font-size:15.5px;
  font-weight:700;
  letter-spacing:-.015em;
  color:var(--ink);
  line-height:1.35;
}
.tickers{display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}
.tk{
  font-family:var(--font-mono);
  font-size:11.5px;
  font-weight:600;
  padding:2px 6px;
  border-radius:5px;
  background:var(--accent-soft);
  color:var(--accent);
  border:1px solid var(--accent-line);
  letter-spacing:.01em;
}

/* Earnings Tabular Metrics Strip */
.metrics{
  display:grid;
  grid-template-columns:repeat(3,minmax(0,1fr));
  gap:1px;
  background:var(--line);
  border:1px solid var(--line);
  border-radius:var(--radius-sm);
  overflow:hidden;
  margin-top:10px;
}
.metric-cell{
  background:var(--surface-2);
  padding:8px 11px;
  min-width:0;
}
.metric-k{font-size:11px;color:var(--muted);font-weight:500}
.metric-v{
  margin-top:2px;
  font-size:14px;
  font-weight:700;
  color:var(--ink);
  font-variant-numeric:tabular-nums;
  display:flex;
  align-items:center;
  gap:6px;
  flex-wrap:wrap;
}
.metric-sub{font-size:12px;font-weight:500;color:var(--muted)}
.bm{
  font-size:11px;
  font-weight:600;
  padding:1px 6px;
  border-radius:999px;
  font-variant-numeric:tabular-nums;
}
.beat{background:var(--pos-bg);color:var(--pos)}
.miss{background:var(--neg-bg);color:var(--neg)}

.card-body{
  display:flex;
  align-items:flex-end;
  justify-content:space-between;
  gap:12px;
  margin-top:9px;
  flex-wrap:wrap;
}
.watch{
  flex:1 1 260px;
  min-width:0;
  font-size:13.5px;
  color:var(--ink-2);
  line-height:1.55;
  max-width:74ch;
  overflow-wrap:anywhere;
}
.watch b{color:var(--ink);font-weight:600}
.action{
  display:inline-flex;
  align-items:center;
  gap:5px;
  height:30px;
  padding:0 11px;
  border-radius:var(--radius-sm);
  border:1px solid var(--line-strong);
  background:var(--surface);
  color:var(--ink-2);
  font-size:12.5px;
  font-weight:600;
  white-space:nowrap;
  transition:border-color .15s ease,color .15s ease,background .15s ease;
}
.action:hover{
  border-color:var(--accent);
  color:var(--accent);
  background:var(--accent-soft);
  text-decoration:none;
}

/* Empty & Filter-empty States */
.empty,.filter-empty{
  padding:22px 18px;
  background:var(--surface);
  border:1px dashed var(--line-strong);
  border-radius:var(--radius-lg);
  color:var(--muted);
  font-size:13.5px;
  text-align:center;
}
.filter-empty button{
  margin-top:10px;
  height:30px;
  padding:0 12px;
  border-radius:var(--radius-sm);
  border:1px solid var(--line-strong);
  background:var(--surface-2);
  color:var(--ink);
  font-size:12.5px;
  font-weight:600;
  cursor:pointer;
}
.filter-empty button:hover{border-color:var(--accent);color:var(--accent)}

/* Compact Health & Review Drawer */
.health{
  margin-top:34px;
  background:var(--surface);
  border:1px solid var(--line);
  border-radius:var(--radius-lg);
  padding:14px 16px;
}
.health-top{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  flex-wrap:wrap;
  font-size:13px;
  color:var(--ink-2);
}
.health-badge{display:inline-flex;align-items:center;gap:7px;font-weight:600;color:var(--ink)}
.status-dot{width:8px;height:8px;border-radius:999px;background:var(--pos);flex-shrink:0}
.status-dot.warn{background:var(--warn)}
.health-alerts{margin-top:8px;display:flex;flex-direction:column;gap:4px}
.health p.warning{
  margin:0;
  font-size:12.5px;
  color:var(--warn);
  display:flex;
  align-items:center;
  gap:6px;
}
.health details{margin-top:10px;border-top:1px solid var(--line);padding-top:10px}
.health summary{
  list-style:none;
  display:flex;
  align-items:center;
  justify-content:space-between;
  cursor:pointer;
  font-size:13px;
  font-weight:600;
  color:var(--ink-2);
  user-select:none;
}
.health summary::-webkit-details-marker{display:none}
.health summary:hover{color:var(--ink)}
.health details[open] .chev{transform:rotate(180deg)}
.chev{transition:transform .18s ease}
.health-body{margin-top:10px;font-size:12.5px;color:var(--ink-2)}
.health-body p{margin:6px 0}
.health-grid{
  display:grid;
  grid-template-columns:repeat(auto-fit,minmax(210px,1fr));
  gap:8px;
  margin:8px 0 12px;
}
.health-stat{
  padding:8px 10px;
  border-radius:var(--radius-sm);
  background:var(--surface-2);
  border:1px solid var(--line);
  font-size:12px;
  font-variant-numeric:tabular-nums;
}
.health ul{padding-left:18px;margin:6px 0 12px}
.health li{margin:5px 0;overflow-wrap:anywhere}
.health-links{margin-top:10px;font-size:12.5px}

/* Footer */
footer{
  margin-top:20px;
  padding:18px 0 28px;
  border-top:1px solid var(--line);
  color:var(--muted);
  font-size:12.5px;
}
.disc{
  background:var(--surface);
  border:1px solid var(--line);
  border-radius:var(--radius-md);
  padding:12px 14px;
  color:var(--ink-2);
  line-height:1.6;
  margin-bottom:12px;
}
.foot-links{display:flex;align-items:center;gap:14px;flex-wrap:wrap}

/* Responsive */
@media (max-width:960px){
  .strip{grid-template-columns:repeat(7,minmax(122px,1fr));overflow-x:auto;max-width:100%;padding-bottom:4px;scroll-snap-type:x proximity}
  .day-tile{scroll-snap-align:start}
}
@media (max-width:760px){
  .wrap{padding:0 14px;max-width:100%}
  .topbar-in{padding:12px 0;gap:10px}
  .top-actions{width:100%}
  .top-search{flex:1 1 100%;order:4}
  .search-input,.search-input:focus{width:100%}
  h1{font-size:17px}
  .strip-wrap{padding:14px 0 4px}
  .strip-sub{display:none}
  .controls-in{gap:8px;padding:8px 0}
  .legend{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;-webkit-mask-image:linear-gradient(to right,#000 92%,transparent);mask-image:linear-gradient(to right,#000 92%,transparent);padding-right:16px}
  .legend::-webkit-scrollbar{display:none}
  .daygrp{grid-template-columns:1fr;gap:10px;padding:12px 0}
  .dayhdr{position:static;display:flex;align-items:baseline;justify-content:space-between;gap:8px;padding:0;flex-wrap:wrap}
  .day-cnt{margin-top:0}
  .metrics{grid-template-columns:1fr 1fr}
  .metric-cell.span-full{grid-column:1 / -1}
  .card{padding:12px 13px}
  .watch{flex:1 1 100%}
}
@media (prefers-reduced-motion:reduce){
  html{scroll-behavior:auto}
  *,*::before,*::after{transition:none!important;animation:none!important}
}
"""

_SCRIPT_JS = """
(function(){
  try{
    var saved=localStorage.getItem('ai-cal-theme');
    if(saved==='dark'||saved==='light'){document.documentElement.dataset.theme=saved;}
  }catch(e){}
})();
var _flt=null;
var _highOnly=false;
var _query='';
function _apply(){
  var q=_query.trim().toLowerCase();
  document.querySelectorAll('.lg[data-cat]').forEach(function(b){
    var isAll=b.dataset.cat==='__all__';
    b.classList.toggle('active', isAll ? _flt===null : _flt===b.dataset.cat);
    b.classList.toggle('dim', !isAll && _flt!==null && b.dataset.cat!==_flt);
  });
  var hb=document.getElementById('high-toggle');
  if(hb){hb.classList.toggle('on', _highOnly);hb.setAttribute('aria-pressed', String(_highOnly));}
  var visTotal=0;
  document.querySelectorAll('.tl-sec').forEach(function(sec){
    var secVis=0;
    sec.querySelectorAll('.daygrp').forEach(function(g){
      var dayVis=0;
      g.querySelectorAll('.card[data-cat]').forEach(function(c){
        var okCat=(_flt===null || c.dataset.cat===_flt);
        var okImp=(!_highOnly || c.dataset.imp==='3');
        var okQ=(!q || (c.dataset.search||'').indexOf(q)!==-1);
        var show=okCat && okImp && okQ;
        c.classList.toggle('hide', !show);
        if(show){dayVis++;secVis++;visTotal++;}
      });
      g.classList.toggle('hide', dayVis===0);
    });
    var emp=sec.querySelector('.filter-empty');
    if(emp){emp.classList.toggle('hide', secVis>0 || !sec.querySelector('.card[data-cat]'));}
  });
  var clr=document.getElementById('search-clear');
  if(clr){clr.classList.toggle('show', q.length>0);}
}
function flt(cat){
  _flt=(cat==='__all__' || _flt===cat)?null:cat;
  _apply();
}
function toggleHigh(){
  _highOnly=!_highOnly;
  _apply();
}
function onSearch(v){
  _query=v||'';
  _apply();
}
function clearSearch(){
  var el=document.getElementById('search-input');
  if(el){el.value='';el.focus();}
  _query='';
  _apply();
}
function resetFilters(){
  _flt=null;_highOnly=false;_query='';
  var el=document.getElementById('search-input');
  if(el){el.value='';}
  _apply();
}
function jumpDay(id){
  var el=document.getElementById(id);
  if(!el){return;}
  if(el.classList.contains('hide')){resetFilters();}
  el.scrollIntoView({behavior:'smooth',block:'start'});
  el.classList.remove('pulse');
  void el.offsetWidth;
  el.classList.add('pulse');
}
function toggleTheme(){
  var next=document.documentElement.dataset.theme==='dark'?'light':'dark';
  document.documentElement.dataset.theme=next;
  try{localStorage.setItem('ai-cal-theme',next);}catch(e){}
}
"""

# Yahoo revenue estimates arrive in the company's reporting currency.
_CUR_SYMBOL = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥",
               "TWD": "NT$", "KRW": "₩", "HKD": "HK$"}


def _esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _cat_var(cat: str) -> str:
    return f"var(--cat-{cat}, var(--muted))" if cat in CATEGORIES else "var(--muted)"


def _fmt_eps(v, cur: str = "") -> str:
    """EPS estimate. Yahoo's per-share figures for foreign reporters are not
    reliably USD, so when the reporting currency isn't USD we show a bare
    number rather than assert a wrong currency."""
    if v is None:
        return "—"
    if cur and cur != "USD":
        return f"{v:.2f}"
    return f"-${abs(v):.2f}" if v < 0 else f"${v:.2f}"


def _fmt_rev(v, cur: str = "") -> str:
    if v is None:
        return "—"
    cur = (cur or "USD").upper()
    sym = _CUR_SYMBOL.get(cur)
    pre = sym if sym else f"{cur} "
    if abs(v) >= 1e12:
        return f"{pre}{v/1e12:.2f}T"
    if abs(v) >= 1e9:
        return f"{pre}{v/1e9:.2f}B"
    if abs(v) >= 1e6:
        return f"{pre}{v/1e6:.0f}M"
    return f"{pre}{v:,.0f}"


def _rel(d: dt.date, today: dt.date) -> str:
    n = (d - today).days
    return {0: "今天", 1: "明天", 2: "后天"}.get(n, f"{n} 天后") if n >= 0 else "已过"


def _earnings_extra(meta: dict) -> str:
    eps, rev = meta.get("eps_estimate"), meta.get("revenue_estimate")
    cur = (meta.get("revenue_currency") or "").upper()
    la, le = meta.get("last_eps_actual"), meta.get("last_eps_estimate")
    last_cell = '<div class="metric-cell span-full"><div class="metric-k">上季 EPS</div><div class="metric-v">—</div></div>'
    if la is not None and le is not None:
        cls = "beat" if la >= le else "miss"
        word = "超预期" if la >= le else "不及预期"
        # a percentage against a near-zero estimate is meaningless noise
        if abs(le) >= 0.10:
            pct = (la - le) / abs(le) * 100
            badge = f'<span class="bm {cls}">{word} {"+" if pct>=0 else ""}{pct:.1f}%</span>'
        else:
            badge = f'<span class="bm {cls}">{word}</span>'
        q = f"（{meta['last_quarter']}）" if meta.get("last_quarter") else ""
        last_cell = (
            f'<div class="metric-cell span-full">'
            f'<div class="metric-k">上季 EPS{_esc(q)}</div>'
            f'<div class="metric-v"><span>实际 {_fmt_eps(la, cur)}</span>'
            f'<span class="metric-sub">预期 {_fmt_eps(le, cur)}</span>{badge}</div>'
            f'</div>'
        )
    return (
        f'<div class="metrics">'
        f'<div class="metric-cell"><div class="metric-k">EPS 预期</div><div class="metric-v">{_fmt_eps(eps, cur)}</div></div>'
        f'<div class="metric-cell"><div class="metric-k">营收 预期</div><div class="metric-v">{_fmt_rev(rev, cur)}</div></div>'
        f'{last_cell}'
        f'</div>'
    )


def _when_label(e: Event) -> str:
    """'06/15–06/18 · 13:00 ET', '14:00 ET', '06/15–06/18', or '' — never a
    dangling 'ET'."""
    parts = []
    if e.end_date and e.end_date != e.date:
        parts.append(f"{e.date[5:].replace('-', '/')}–{e.end_date[5:].replace('-', '/')}")
    if e.time_et:
        parts.append(f"{e.time_et} ET")
    return " · ".join(parts)


def _short_lead(e: Event) -> str:
    title = str(e.meta.get("display_title") or e.title)
    if e.tickers and e.category == "earnings":
        return f"{e.tickers[0]} 财报"
    return title


def _week_strip(events: list[Event], today: dt.date) -> str:
    by_day: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        by_day[visible_day(e, today).isoformat()].append(e)
    tiles = []
    for offset in range(7):
        d = today + dt.timedelta(days=offset)
        iso = d.isoformat()
        day_evs = sorted(by_day.get(iso, []), key=lambda x: (-x.importance, x.time_et or "99:99", x.title))
        is_today = offset == 0
        is_wknd = d.weekday() >= 5
        has_high = any(e.importance >= 3 for e in day_evs)
        classes = ["day-tile"]
        if is_today:
            classes.append("is-today")
        if is_wknd:
            classes.append("is-wknd")
        if has_high:
            classes.append("has-high")
        if not day_evs:
            classes.append("is-empty")
        wd_txt = "今天" if is_today else _WD[d.weekday()]
        pips = "".join(
            f'<span class="pip p{min(max(e.importance, 1), 3)}"></span>'
            for e in day_evs[:10]
        )
        if len(day_evs) > 10:
            pips += f'<span class="dt-count">+{len(day_evs) - 10}</span>'
        if day_evs:
            lead = _short_lead(day_evs[0])
            cnt_txt = f"{len(day_evs)} 项" + (" · 含高优先" if has_high else "")
            tiles.append(
                f'<a class="{" ".join(classes)}" href="#day-{iso}" onclick="jumpDay(\'day-{iso}\');return false">'
                f'<div class="dt-top"><span class="dt-date">{d:%m/%d}</span><span class="dt-wd">{wd_txt}</span></div>'
                f'<div class="dt-dots">{pips}</div>'
                f'<div class="dt-foot"><span class="dt-count">{cnt_txt}</span>'
                f'<span class="dt-lead" title="{_esc(lead)}">{_esc(lead)}</span></div>'
                f'</a>'
            )
        else:
            empty_txt = "周末休市" if is_wknd else "暂无日程"
            tiles.append(
                f'<div class="{" ".join(classes)}">'
                f'<div class="dt-top"><span class="dt-date">{d:%m/%d}</span><span class="dt-wd">{wd_txt}</span></div>'
                f'<div class="dt-dots"></div>'
                f'<div class="dt-foot"><span class="dt-count">—</span><span class="dt-lead">{empty_txt}</span></div>'
                f'</div>'
            )
    return (
        '<section class="strip-wrap" aria-label="未来 7 天催化节奏">'
        '<div class="strip-head"><span class="strip-title">未来 7 天催化节奏</span>'
        '<span class="strip-sub">红点 = 高重要度 · 蓝点 = 中重要度 · 点击日期直达</span></div>'
        f'<div class="strip">{"".join(tiles)}</div>'
        '</section>'
    )


def _card(e: Event, today: dt.date) -> str:
    cat_zh = CATEGORIES.get(e.category, e.category)
    dot_color = _cat_var(e.category)
    display_title = e.meta.get("display_title") or e.title
    tickers = "".join(f'<span class="tk">{_esc(t)}</span>' for t in (e.tickers or []))
    ticker_html = f'<span class="tickers">{tickers}</span>' if tickers else ""
    when = _when_label(e)
    when_html = f'<span class="when">{_esc(when)}</span>' if when else ""
    tbd = (f'<span class="tbd">{_esc(e.meta.get("date_label") or "日期待确认")}</span>'
           if e.meta.get("date_confirmed") is False else "")
    if e.meta.get("date_source_stale"):
        tbd += f'<span class="tbd">官方日期待复核 · 沿用 {_esc(e.meta.get("date_last_verified") or e.meta.get("last_verified") or "上次")} 记录</span>'
    elif e.meta.get("source_stale"):
        tbd += f'<span class="tbd">来源暂不可用 · 沿用 {_esc(e.meta.get("last_verified") or "上次")} 记录</span>'
    if e.meta.get("estimates_stale"):
        tbd += f'<span class="tbd">预期数据沿用 {_esc(e.meta.get("estimates_last_verified") or "上次")} 记录</span>'
    if e.meta.get("status") == "cancelled":
        tbd = '<span class="tbd">已取消</span>'
    extra = _earnings_extra(e.meta) if e.category == "earnings" else ""
    label = _ACTION_LABEL.get(e.category, "查看")
    action = (
        f'<a class="action" href="{_esc(e.source_url)}" target="_blank" rel="noopener">'
        f'<span>{label}</span>{_ICO_EXT}</a>'
        if e.source_url else ""
    )
    tier_cls = " is-high" if e.importance >= 3 else (" is-low" if e.importance <= 1 else "")
    search_blob = " ".join([
        str(display_title), str(e.title), str(e.watch),
        " ".join(str(t) for t in (e.tickers or [])), cat_zh, e.date
    ]).lower()
    return f"""<article class="card{tier_cls}" data-cat="{_esc(e.category)}" data-imp="{int(e.importance)}" data-search="{_esc(search_blob)}">
  <div class="card-top">
    <div class="meta-left">
      <span class="catb"><span class="cat-dot" style="background:{dot_color}"></span>{_esc(cat_zh)}</span>
      <span class="imp imp{e.importance}">重要度 {IMPORTANCE_ZH.get(e.importance,'中')}</span>
      {tbd}
    </div>
    {when_html}
  </div>
  <div class="title-row">
    <span class="title">{_esc(display_title)}</span>
    {ticker_html}
  </div>
  {extra}
  <div class="card-body">
    <div class="watch"><b>看点：</b>{_esc(e.watch)}</div>
    {action}
  </div>
</article>"""


def _timeline(events: list[Event], today: dt.date) -> str:
    if not events:
        return '<div class="empty">该区间暂无事件。</div>'
    by_day: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        by_day[visible_day(e, today).isoformat()].append(e)
    out = []
    for day in sorted(by_day):
        d = dt.date.fromisoformat(day)
        day_evs = sorted(by_day[day], key=lambda x: (-x.importance, x.time_et or "99:99", x.title))
        today_cls = " is-today" if d == today else ""
        out.append(f'<div class="daygrp" id="day-{day}">')
        out.append(
            f'<div class="dayhdr{today_cls}">'
            f'<div class="day-iso">{d:%Y-%m-%d}</div>'
            f'<div class="day-sub"><span>{_WD[d.weekday()]}</span> · <span class="rel">{_rel(d, today)}</span></div>'
            f'<div class="day-cnt">{len(day_evs)} 项日程</div>'
            f'</div>'
        )
        out.append('<div class="day-cards">')
        for e in day_evs:
            out.append(_card(e, today))
        out.append("</div></div>")
    out.append(
        '<div class="filter-empty hide">当前筛选条件下无匹配事件。'
        '<div><button type="button" onclick="resetFilters()">重置筛选</button></div></div>'
    )
    return "\n".join(out)


def _schedule_updates(events: list[Event], today: dt.date) -> str:
    """Surface moved dates relevant to this week without adding calendar events."""
    notices = []
    for e in events:
        try:
            original = dt.date.fromisoformat(e.meta.get("original_proposed_date", ""))
        except (TypeError, ValueError):
            continue
        if not 0 <= (original - today).days <= 7 or original.isoformat() == e.date:
            continue
        latest = "最新请求日期" if e.meta.get("date_confirmed") is False else "最新日期"
        status = "，尚未确认" if e.meta.get("date_confirmed") is False else ""
        title = e.meta.get("display_title") or e.title
        notices.append(
            f'<div class="update-row" data-cat="{_esc(e.category)}">'
            f'<div class="update-main"><div class="update-title">{_esc(title)}</div>'
            f'<div class="update-desc">原拟 {original:%m/%d}；{latest} '
            f'{_esc(e.date[5:].replace("-", "/"))}{status}。</div></div>'
            f'<a class="update-link" href="#day-{_esc(e.date)}" onclick="jumpDay(\'day-{_esc(e.date)}\');return false">查看最新日程与官方来源</a>'
            f'</div>'
        )
    if not notices:
        return ""
    return f'<section class="updates" aria-label="重要日程更新"><h2>{_ICO_WARN}重要日程更新</h2>{"".join(notices)}</section>'


def _safe_source_link(url: str, label: str) -> str:
    if not str(url).startswith(("https://", "http://")):
        return _esc(label)
    return f'<a href="{_esc(url)}" target="_blank" rel="noopener">{_esc(label)}</a>'


def _health_panel(health: dict | None, candidates: list[dict] | None) -> str:
    if not health:
        return ""
    pending = [c for c in (candidates or []) if c.get("review_status") == "needs_review"]
    failed = [r for r in health.get("sources", []) if r.get("status") in {"failed", "invalid_schema"}]
    due = health.get("manual_review_due", [])
    conflicts = health.get("date_conflicts", [])
    warnings = health.get("warnings", [])
    has_warn = bool(failed or due or conflicts or warnings)
    dot_cls = "status-dot warn" if has_warn else "status-dot"

    parts = ['<section class="health" aria-label="采集与核验状态">']
    parts.append(
        '<div class="health-top">'
        f'<span class="health-badge"><span class="{dot_cls}"></span>'
        f'覆盖 {int(health.get("company_count", 0))} 家上市公司'
        f' · {int(health.get("issuer_count", 0))} 个重点发行人/品牌'
        f' · {int(health.get("official_source_count", 0))} 个官方发现源</span>'
        f'<span class="num">待核验线索 {len(pending)}</span>'
        '</div>'
    )
    alerts = []
    if failed:
        alerts.append(
            f'<p class="warning">{_ICO_WARN}{len(failed)} 个来源分区暂不可用；'
            f'{int(health.get("stale_events", 0))} 条日程含沿用数据，已标注上次核验日期。</p>'
        )
    for warning in warnings:
        if warning.get("kind") == "coverage_drop":
            alerts.append(
                f'<p class="warning">{_ICO_WARN}{_esc(CATEGORIES.get(warning.get("category"), warning.get("category")))}日程由 '
                f'{int(warning.get("before", 0))} 条降至 {int(warning.get("after", 0))} 条，请核查来源。</p>'
            )
        elif warning.get("kind") == "macro_seed_expiring":
            alerts.append(
                f'<p class="warning">{_ICO_WARN}宏观人工日程仅覆盖至 {_esc(warning.get("last_date"))}，后续月份待补充核验。</p>'
            )
    if due or conflicts:
        alerts.append(
            f'<p class="warning">{_ICO_WARN}人工日程待复核 {len(due)} 项 · 来源日期分歧 {len(conflicts)} 项。</p>'
        )
    if alerts:
        parts.append(f'<div class="health-alerts">{"".join(alerts)}</div>')

    parts.append(f'<details><summary><span>查看来源状态与待核验线索（{len(pending)}）</span>{_ICO_CHEVRON}</summary>')
    parts.append('<div class="health-body">')
    names = {"earnings": "财报", "nasdaq_ipo": "IPO 定价", "nasdaq_lockup": "解禁", "official_discovery": "官方公告"}
    groups = Counter((r.get("source"), r.get("status")) for r in health.get("sources", []))
    source_keys = sorted({r.get("source", "") for r in health.get("sources", [])})
    if source_keys:
        parts.append('<div class="health-grid">')
        for source in source_keys:
            ok = groups[(source, "ok")] + groups[(source, "empty")]
            bad = groups[(source, "failed")] + groups[(source, "invalid_schema")]
            parts.append(
                f'<div class="health-stat"><b>{_esc(names.get(source, source))}</b>：'
                f'成功读取 {ok} 个分区，异常 {bad} 个</div>'
            )
        parts.append('</div>')
    if failed:
        parts.append('<ul>')
        for r in failed[:20]:
            parts.append(
                f'<li>{_esc(names.get(r.get("source"), r.get("source")))} / '
                f'{_esc(r.get("partition"))}：暂不可用；上次成功 '
                f'{_esc(r.get("last_success") or "暂无成功记录")}。</li>'
            )
        parts.append('</ul>')
    if conflicts:
        parts.append('<p><b>来源日期存在分歧：</b></p><ul>')
        for c in conflicts[:10]:
            resolution = "采用官方活动日历" if c.get("resolution") == "official_calendar" else "待复核"
            parts.append(
                f'<li>{_safe_source_link(c.get("source_url", ""), c.get("title", ""))}：'
                f'{_esc(c.get("current_date"))} / {_esc(c.get("other_date"))} · {resolution}</li>'
            )
        parts.append('</ul>')
    if due:
        parts.append('<p><b>人工维护记录需要重新核验：</b></p><ul>')
        for item in due[:10]:
            parts.append(
                f'<li>{_safe_source_link(item.get("source_url", ""), item.get("title", ""))}'
                f' · {_esc(item.get("date"))} · 上次核验 '
                f'{_esc(item.get("last_verified") or "未记录")}</li>'
            )
        parts.append('</ul>')
    if pending:
        parts.append('<p>以下是官方公告线索，尚未加入确定日程；公告发布日期不代表活动日期。</p><ul>')
        for item in pending[:20]:
            parts.append(
                f'<li>{_safe_source_link(item.get("url", ""), item.get("title", ""))}'
                f' · 公告日期 {_esc(item.get("published_date") or "未标明")}</li>'
            )
        parts.append('</ul>')
    else:
        parts.append('<p>本次未发现新的待核验线索；来源状态不代表已覆盖全部市场事件。</p>')
    parts.append(
        '<div class="health-links"><a href="source_status.json">完整来源与复核报告</a> · '
        '<a href="candidates.json">全部待核验线索</a></div></div></details></section>'
    )
    return "\n".join(parts)


def build_html(this_week: list[Event], upcoming: list[Event],
               today: dt.date | None = None, health: dict | None = None,
               candidates: list[dict] | None = None) -> str:
    today = today or today_local()
    all_events = this_week + upcoming
    total = len(all_events)
    cats = Counter(e.category for e in all_events)
    week_high = sum(1 for e in this_week if e.importance >= 3)
    up_high = sum(1 for e in upcoming if e.importance >= 3)

    parts: list[str] = []
    A = parts.append
    A('<!doctype html><html lang="zh"><head><meta charset="utf-8">')
    A('<meta name="viewport" content="width=device-width,initial-scale=1">')
    A('<meta name="theme-color" content="#f4f6f9">')
    A("<title>AI 市场事件日历</title>")
    A(f"<style>{_CSS}</style></head><body>")

    # Top Masthead
    A('<header class="topbar"><div class="wrap topbar-in">')
    A(f'<div class="brand">{_ICO_MARK}<div class="brand-text"><h1>AI 市场事件日历</h1>'
      f'<div class="upd">更新于 {today} (北京时间) · 7 天内 {len(this_week)} 件 · 45 天内共 {total} 件</div>'
      '</div></div>')
    A('<div class="top-actions">'
      f'<div class="top-search">{_ICO_SEARCH}'
      '<input id="search-input" class="search-input" type="search" placeholder="搜代码、公司或事件..." '
      'oninput="onSearch(this.value)" aria-label="搜索事件">'
      '<button type="button" id="search-clear" class="search-clear" onclick="clearSearch()" aria-label="清空搜索">×</button>'
      '</div>'
      f'<a class="btn btn-primary" href="events.ics">{_ICO_CAL}<span>订阅日历 ICS</span></a>'
      f'<a class="btn" href="events.json" download>{_ICO_DOWN}<span>JSON</span></a>'
      f'<button type="button" class="btn theme-btn" onclick="toggleTheme()" aria-label="切换深浅色主题">{_ICO_THEME}<span>主题</span></button>'
      '</div>')
    A('</div></header>')

    # 7-Day Catalyst Strip
    A(f'<div class="wrap">{_week_strip(all_events, today)}</div>')

    # Sticky Filter & High-Priority Controls
    legend_btns = [
        f'<button type="button" class="lg active" data-cat="__all__" onclick="flt(\'__all__\')">'
        f'<span>全部</span><span class="lg-n">{total}</span></button>'
    ]
    for c in CATEGORIES:
        if cats.get(c):
            legend_btns.append(
                f'<button type="button" class="lg" data-cat="{c}" onclick="flt(\'{c}\')">'
                f'<span class="lg-dot" style="background:{_cat_var(c)}"></span>'
                f'<span>{CATEGORIES[c]}</span><span class="lg-n">{cats[c]}</span></button>'
            )
    A('<div class="controls-bar"><div class="wrap controls-in">')
    A(f'<div class="legend" role="group" aria-label="按类别筛选">{"".join(legend_btns)}</div>')
    A('<div class="right-tools">'
      '<button type="button" id="high-toggle" class="high-toggle" onclick="toggleHigh()" aria-pressed="false">'
      '<span class="high-dot"></span><span>仅看高重要度</span></button>'
      '</div>')
    A('</div></div>')

    # Main Content
    A('<main class="wrap">')
    A('<p class="tz-note">事件日期按来源当地日历；美股及美国事件为美东日期。预计日程与请求日期会单独标注。</p>')

    A(_schedule_updates(all_events, today))

    A('<section class="tl-sec" aria-label="本周大事">')
    A(f'<div class="sec-head"><h2>本周大事（未来 7 天）</h2>'
      f'<span class="sec-meta">高重要度 {week_high} · 共 {len(this_week)} 件</span></div>')
    A(_timeline(this_week, today))
    A('</section>')

    A('<section class="tl-sec" aria-label="未来 8–45 天">')
    A(f'<div class="sec-head"><h2>未来 8–45 天</h2>'
      f'<span class="sec-meta">高重要度 {up_high} · 共 {len(upcoming)} 件</span></div>')
    A(_timeline(upcoming, today))
    A('</section>')

    A(_health_panel(health, candidates))

    A(f'<footer><div class="disc">{_esc(DISCLAIMER)}</div>'
      '<div class="foot-links">'
      f'<a href="events.ics">订阅日历 (ICS，手机日历可直接订阅)</a>'
      '<a href="events.json" download>下载数据 (JSON)</a>'
      '</div></footer>')
    A('</main>')
    A(f"<script>{_SCRIPT_JS}</script>")
    A("</body></html>")
    return "\n".join(parts)


def build_site(this_week: list[Event], upcoming: list[Event],
               site_dir: Path = SITE_DIR, today: dt.date | None = None,
               health: dict | None = None, candidates: list[dict] | None = None) -> Path:
    site_dir = Path(site_dir)
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "index.html").write_text(build_html(this_week, upcoming, today, health, candidates),
                                         encoding="utf-8")
    payload = {"updated": (today or today_local()).isoformat(),
               "this_week": [e.to_dict() for e in this_week],
               "upcoming": [e.to_dict() for e in upcoming]}
    (site_dir / "events.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return site_dir / "index.html"
