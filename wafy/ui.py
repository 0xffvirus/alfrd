"""The everyday chase screen: your decisions, the one message, and the proof behind a click.

Layout and motion follow the Wafy identity (brand/agent/AGENT.md): the tick is what is proved,
the blue dot is the ask, movement is a critically damped spring on transform and opacity only,
and nothing moves under prefers-reduced-motion. Every figure comes from the state it is given.
"""
from __future__ import annotations

import html
import math
import re
from decimal import Decimal

from . import chase

e = html.escape

# x(t) = 1 - (1 + wt)e^-wt, sampled: the same spring the presence and the stage use.
SPRING = "linear(" + ", ".join(f"{1 - (1 + 8 * k / 24) * math.exp(-8 * k / 24):.4f}" for k in range(24)) + ", 1)"

TICK = ("<svg class='tick' viewBox='0 0 100 100' aria-hidden='true'><path pathLength='1' "
        "d='M12.4 65.9L30.3 83.8L62.7 45.1'/></svg>")
DOT = "<i class='dot' aria-hidden='true'></i>"

CSS = """
:root{--spring:__SPRING__}
body{background:var(--color-canvas)}
.wrap{max-width:1120px;padding:0 var(--gutter) 96px}
:focus-visible{outline:2px solid var(--color-focus);outline-offset:2px;border-radius:6px}
.bar{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:14px;padding:14px 0;margin-bottom:28px;
  background:color-mix(in srgb,var(--color-canvas) 88%,transparent);backdrop-filter:saturate(1.4) blur(10px);border-bottom:1px solid var(--color-border)}
.bar .brand svg{height:30px;width:auto;display:block}
.bar .ctx{color:var(--color-text-secondary);font-size:14px;padding-left:14px;border-left:1px solid var(--color-border)}
.bar .sp{flex:1}
.bar a.more{font-size:14px;font-weight:500;text-decoration:none;padding:8px 14px;border-radius:var(--radius-pill);border:1px solid var(--color-border);background:var(--color-surface);transition:box-shadow var(--dur-hover) var(--ease)}
.bar a.more:hover{box-shadow:var(--shadow-control)}
.shell{display:block;max-width:860px;margin:0 auto}
.rail{position:sticky;top:92px;display:flex;flex-direction:column;gap:4px}
.rail h2{margin:0 0 8px 12px}
.rail a{display:block;padding:12px 14px;border-radius:16px;text-decoration:none;transition:background var(--dur-state) var(--ease)}
.rail a:hover{background:var(--color-surface)}
.rail a[aria-current]{background:var(--color-surface);box-shadow:var(--shadow-soft)}
.rail .n{display:flex;align-items:center;gap:8px;font-weight:600}
.rail .n span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.rail .cnt{font-size:12px;font-weight:600;min-width:22px;height:22px;line-height:22px;text-align:center;border-radius:var(--radius-pill);background:var(--color-ask);color:var(--color-on-action)}
.rail small{display:block;color:var(--color-text-secondary);font-size:13px;margin:2px 0 8px}
h2{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--color-text-secondary);margin:44px 0 14px;font-weight:600}
.meter{display:flex;gap:3px;height:6px}
.meter i{display:block;border-radius:3px;min-width:6px;transform-origin:left;animation:grow .9s var(--spring) both}
.meter .p{background:var(--color-proved)}.meter .y{background:var(--color-ask)}.meter .w{background:var(--color-border-control);opacity:.45}
.hero{display:flex;gap:20px;align-items:center;margin-bottom:6px}
.hero wafy-presence{flex:none;margin:-8px -4px -8px -10px}
.hero h1{font-size:clamp(28px,2.2vw + 18px,40px);letter-spacing:-.02em;margin:0;line-height:1.1}
.hero p{margin:6px 0 0;color:var(--color-text-secondary);font-size:16px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:0;background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);margin:22px 0 0;overflow:hidden}
.stat{padding:18px 22px;border-right:1px solid var(--color-border)}
.stat:last-child{border:0}
.stat b{display:flex;align-items:center;gap:8px;font-size:30px;font-variant-numeric:tabular-nums;letter-spacing:-.02em;line-height:1.1}
.stat span{display:block;color:var(--color-text-secondary);font-size:14px;margin-top:2px}
.stats .meter{grid-column:1/-1;height:4px;gap:0}
.stats .meter i{border-radius:0}
.flowhead{display:flex;align-items:center;gap:12px;margin:44px 0 14px}
.flowhead h2{margin:0;flex:1}
.flowhead button{padding:6px 14px;font-size:13px}
.flow{position:relative;background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);padding:26px 12px 20px;--p:0;--w:0px}
.flow ol{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));position:relative}
.flow li{display:flex;flex-direction:column;align-items:center;text-align:center;gap:2px;padding:0 4px;cursor:pointer;border-radius:14px}
.flow .node{position:relative;width:44px;height:44px;border-radius:50%;background:var(--color-surface);border:1.5px solid var(--color-border-control);display:grid;place-items:center;margin-bottom:10px;
  transition:border-color .3s var(--ease),background .3s var(--ease),transform .5s var(--spring)}
.flow .node .tick{font-size:20px;color:var(--color-surface)}
.flow .node .tick path{animation:none;stroke-dashoffset:1;transition:stroke-dashoffset .5s cubic-bezier(.65,0,.35,1) .1s}
.flow .node .dot{width:14px;height:14px;opacity:0;transform:scale(.3);animation:none;transition:opacity .3s var(--ease),transform .5s var(--spring)}
.flow li.on .node{background:var(--color-text);border-color:var(--color-text);transform:scale(1.06)}
.flow li.on .node .tick path{stroke-dashoffset:0}
.flow li.you.on .node{background:var(--color-surface);border-color:var(--color-ask)}
.flow li.you.on .node .dot{opacity:1;transform:none;animation:breathe 4.2s ease-in-out infinite .6s}
.flow li.you.on.clear .node{background:var(--color-proved);border-color:var(--color-proved)}
.flow li.on .node::after{content:"";position:absolute;inset:-1.5px;border-radius:50%;border:1.5px solid var(--color-text);animation:ripple 1.1s cubic-bezier(.25,1,.5,1) both}
.flow li.you.on .node::after{border-color:var(--color-ask)}
.flow b{font-size:22px;font-variant-numeric:tabular-nums;letter-spacing:-.02em;line-height:1.1;opacity:.25;transition:opacity .3s var(--ease)}
.flow .lab{font-size:13px;line-height:1.25;color:var(--color-text-secondary);opacity:.45;transition:opacity .3s var(--ease)}
.flow .kind{font-size:10.5px;text-transform:uppercase;letter-spacing:.08em;color:var(--color-text-muted);margin-top:4px;opacity:.45;transition:opacity .3s var(--ease)}
.flow li.on b,.flow li.on .lab,.flow li.on .kind{opacity:1}
.flow li.sel .lab{color:var(--color-text);font-weight:600}
.flow .track{position:absolute;top:47px;left:calc(12px + (100% - 24px)/var(--n)/2);right:calc(12px + (100% - 24px)/var(--n)/2);height:2px;background:var(--color-border)}
.flow .track .fill{position:absolute;inset:0;background:var(--color-text);transform-origin:left;transform:scaleX(var(--p));transition:transform .55s var(--spring)}
.flow .track .run{position:absolute;top:-5px;left:-6px;width:12px;height:12px;border-radius:38%;background:var(--color-ask);transform:translateX(calc(var(--p)*var(--w)));transition:transform .55s var(--spring),opacity .3s var(--ease);box-shadow:0 0 0 5px color-mix(in srgb,var(--color-ask) 16%,transparent)}
.flow.done .run{opacity:0}
.flow .say{margin:18px 12px 0;padding:14px 16px;border-radius:14px;background:var(--color-surface-subtle);font-size:15px;min-height:1.45em}
.flow .say span{display:block;animation:rise .45s var(--spring) both}
@keyframes ripple{from{opacity:.7;transform:scale(1)}to{opacity:0;transform:scale(1.9)}}
.dot{display:inline-block;flex:none;width:.42em;height:.42em;border-radius:38%;background:var(--color-ask);animation:breathe 4.2s ease-in-out infinite}
.tick{width:1em;height:1em;flex:none;overflow:visible}
.tick path{fill:none;stroke:currentColor;stroke-width:16.8;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:1;animation:pen .9s cubic-bezier(.65,0,.35,1) both .2s}
.proved{color:var(--color-proved)}
.d{position:relative;background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);padding:22px 24px;margin:0 0 14px;
  animation:rise var(--dur-reveal) var(--spring) both;animation-delay:calc(var(--i,0)*70ms);transition:box-shadow var(--dur-hover) var(--ease),transform var(--dur-hover) var(--ease)}
.d:hover{box-shadow:var(--shadow-soft)}
.chip{display:inline-flex;align-items:center;gap:7px;font-size:12px;font-weight:600;padding:4px 11px;border-radius:var(--radius-pill);border:1px solid var(--color-text);margin-bottom:12px}
.chip.ask{border-color:transparent;background:var(--color-ask-soft);color:var(--color-ask-strong)}
.chip.err{border-color:transparent;background:var(--color-error-soft);color:var(--color-error)}
.d .head{display:flex;gap:16px;align-items:baseline}
.d .head b{flex:1;font-size:19px;letter-spacing:-.01em;line-height:1.25}
.d .head .amt{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums;letter-spacing:-.01em;white-space:nowrap}
.d p.why{margin:10px 0 0;color:var(--color-text-secondary);max-width:62ch}
.said{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:14px}
.said figure{margin:0;padding:14px 16px;border-radius:16px;background:var(--color-surface-subtle)}
.said figure.not{background:var(--color-ask-soft)}
.said blockquote{margin:0 0 8px;font-size:15px}
.said figcaption{font-size:13px;color:var(--color-text-secondary);display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.said figcaption b{color:var(--color-text);font-weight:600}
.said .who-not{color:var(--color-ask-strong);font-weight:600}
.act{display:flex;gap:8px;flex-wrap:wrap;margin-top:18px;align-items:center}
button{font:inherit;font-weight:600;padding:11px 20px;border-radius:var(--radius-pill);border:1px solid var(--color-action);background:var(--color-action);color:var(--color-on-action);cursor:pointer;
  transition:transform var(--dur-state) var(--ease),background var(--dur-state) var(--ease),box-shadow var(--dur-hover) var(--ease)}
button:hover{background:var(--color-action-hover);box-shadow:var(--shadow-control)}
button:active{transform:scale(.97)}
button.ghost{background:transparent;color:var(--color-text);border-color:var(--color-border-control)}
button.ghost:hover{background:var(--color-surface-subtle);box-shadow:none}
button[disabled]{opacity:.55;cursor:default;box-shadow:none}
.act .sp{flex:1}
details.ev>summary{list-style:none;cursor:pointer;font-size:14px;font-weight:500;color:var(--color-text-secondary);padding:8px 4px;display:inline-flex;gap:6px;align-items:center;margin:0}
details.ev>summary::-webkit-details-marker{display:none}
details.ev>summary::after{content:"";width:7px;height:7px;border-right:1.5px solid;border-bottom:1.5px solid;transform:rotate(45deg) translateY(-2px);transition:transform var(--dur-hover) var(--ease)}
details.ev[open]>summary::after{transform:rotate(225deg) translate(-2px,-1px)}
details.ev[open] .rows{animation:rise var(--dur-reveal) var(--spring) both}
.rows{margin-top:10px;border-top:1px solid var(--color-border)}
.rows>div{display:flex;gap:14px;align-items:baseline;padding:10px 0;border-bottom:1px solid var(--color-border);font-size:14px}
.rows .k{flex:none;width:92px;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--color-text-muted)}
.rows .v{flex:1;min-width:0;font-variant-numeric:tabular-nums}
.rows a{flex:none;font-weight:500;text-underline-offset:3px}
.d.gone{pointer-events:none}
.d .seal{position:absolute;inset:0;border-radius:inherit;background:var(--color-surface);display:flex;gap:12px;align-items:center;justify-content:center;font-weight:600;font-size:18px;opacity:0;animation:fade .25s var(--ease) forwards}
.d .seal .tick{font-size:30px}
.msg{background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);padding:22px 24px;animation:rise var(--dur-reveal) var(--spring) both .15s}
.msg .to{display:flex;align-items:center;gap:10px;font-size:14px;color:var(--color-text-secondary);margin-bottom:14px}
.msg .to b{color:var(--color-text)}
.msg .av{width:34px;height:34px;border-radius:50%;background:var(--color-surface-subtle);display:grid;place-items:center;font-weight:600;color:var(--color-text)}
.bubble{white-space:pre-wrap;font-family:var(--font-sans);font-size:15.5px;line-height:1.5;margin:0;padding:16px 18px;background:var(--color-surface-subtle);border-radius:6px 20px 20px 20px;max-width:60ch}
.msg .meta{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0 0}
.msg .meta span{font-size:12.5px;padding:4px 10px;border-radius:var(--radius-pill);background:var(--color-surface-subtle);color:var(--color-text-secondary);display:inline-flex;gap:6px;align-items:center}
.msg .meta .tick{animation:none}
.sent{display:inline-flex;gap:8px;align-items:center;font-weight:500;font-size:14px}
.sent.bad{color:var(--color-error)}
.fine{font-size:13px;color:var(--color-text-secondary)}
details.fold{background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-card);margin:14px 0 0;overflow:hidden}
details.fold>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:10px;padding:18px 24px;font-weight:600}
details.fold>summary::-webkit-details-marker{display:none}
details.fold>summary .c{color:var(--color-text-secondary);font-weight:500;font-variant-numeric:tabular-nums}
details.fold>summary::after{content:"";margin-left:auto;width:8px;height:8px;border-right:1.5px solid;border-bottom:1.5px solid;transform:rotate(45deg);transition:transform var(--dur-hover) var(--ease)}
details.fold[open]>summary::after{transform:rotate(225deg)}
.line{display:flex;gap:14px;align-items:center;padding:12px 24px;border-top:1px solid var(--color-border);font-size:15px}
.line .t{flex:1;min-width:0}
.line .a{font-variant-numeric:tabular-nums;font-weight:500}
.line small{width:118px;text-align:right;color:var(--color-text-muted);font-size:13px}
.line .tick{font-size:15px}.line .tick path{animation:none}
.empty{background:var(--color-surface);border:1px dashed var(--color-border-control);border-radius:var(--radius-card);padding:28px 24px;display:flex;gap:12px;align-items:center;color:var(--color-text-secondary)}
.empty .tick{font-size:22px}
.flash{margin:0 0 20px}
@keyframes rise{from{opacity:0;transform:translateY(14px)}}
@keyframes fade{to{opacity:1}}
@keyframes grow{from{transform:scaleX(0)}}
@keyframes pen{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}
@keyframes breathe{50%{transform:scale(1.18)}}
@media(max-width:900px){
  .flow{padding:20px 16px}
  .flow ol{grid-template-columns:1fr;gap:14px}
  .flow li{flex-direction:row;text-align:left;align-items:center;gap:10px;padding:0}
  .flow .node{margin:0;flex:none}
  .flow b{min-width:34px;text-align:right;font-size:19px}.flow .lab{flex:1;font-size:14px}.flow .kind{margin:0}
  .flow .track{top:42px;bottom:auto;left:37px;right:auto;width:2px;height:var(--w)}
  .flow .track .fill{transform-origin:top;transform:scaleY(var(--p))}
  .flow .track .run{top:-6px;left:-5px;transform:translateY(calc(var(--p)*var(--w)))}
  .flow .say{margin:16px 0 0}
  .shell{grid-template-columns:1fr;gap:20px}
  .rail{position:static;flex-direction:row;overflow-x:auto;margin:0 calc(var(--gutter)*-1);padding:0 var(--gutter) 6px;scrollbar-width:none}
  .rail h2{display:none}.rail a{flex:none;padding:10px 14px;background:var(--color-surface);border:1px solid var(--color-border)}
  .rail a[aria-current]{border-color:var(--color-text);box-shadow:none}
  .rail small,.rail .meter{display:none}
  .bar .ctx{display:none}
  .stat{padding:14px 14px}.stat b{font-size:24px}.stat span{font-size:12.5px}
  .d,.msg{padding:18px}.d .head{flex-wrap:wrap;gap:4px 16px}
  .line{padding:12px 18px}.line small{width:auto}
  .rows>div{flex-wrap:wrap;gap:2px 12px}.rows .k{width:100%}
  .act button{flex:1}.act .sp{display:none}
}
.badge{font-size:11px;font-weight:600;padding:2px 9px;border-radius:var(--radius-pill);border:1px solid currentColor;text-transform:capitalize;margin-left:8px;white-space:nowrap}
.s-conflict{color:#b42318}.s-unverified,.s-proposed,.s-needs_fiona{color:#b54708}.s-answered,.s-acknowledged{color:#175cd3}.s-open,.s-still_open{color:#475467}.s-cleared{color:#067647}
details.edit{margin:10px 0}details.edit summary{cursor:pointer;font-size:13px;opacity:.8}details.edit textarea{width:100%;margin:8px 0;font:inherit;padding:8px;border-radius:8px;border:1px solid #ccc;box-sizing:border-box}
button.reject{color:#b42318;border-color:#b42318}
ol.qs{margin:12px 0 0;padding:0;list-style:none;display:grid;gap:6px}ol.qs li{display:flex;justify-content:space-between;gap:12px;font-size:13px}
a.qlink{color:inherit;text-decoration:underline dotted;cursor:pointer}a.qlink:hover{text-decoration:underline}
details.pf{display:block}details.pf .rows small,details.pf .atts small{width:auto;text-align:left}details.pf .said,details.pf .hold,details.pf .atts{margin:10px 0}
details.pf>summary{cursor:pointer;display:flex;gap:12px;align-items:baseline;list-style:none}details.pf[open]{background:rgba(0,0,0,.03);border-radius:10px;padding:6px 8px}
.gap{display:flex;gap:12px;align-items:flex-start;background:var(--color-proved-soft);border-radius:var(--radius-card);padding:16px 20px;margin:22px 0 0}
.gap .tick{font-size:22px;color:var(--color-proved);margin-top:2px}.gap .tick path{animation:none}
.gap>div{flex:1;min-width:0}.gap b{display:block;font-size:17px;letter-spacing:-.01em}.gap small{display:block;color:var(--color-text-secondary);font-size:13.5px;margin-top:4px}
.rchip{display:inline-flex;gap:6px;align-items:center;font-size:12px;font-weight:500;padding:3px 10px;border-radius:var(--radius-pill);background:var(--color-surface-subtle);color:var(--color-text-secondary);margin:0 0 12px 6px;white-space:nowrap}
.rchip b{color:var(--color-text);font-weight:600}
.line .rchip{margin:0}
.bank{margin-top:14px;padding:16px 18px;border-radius:16px;background:var(--color-proved-soft);border:1px solid var(--color-proved)}
.bank h3{margin:0 0 4px;font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--color-proved);font-weight:600}
.bank p{margin:0 0 4px;font-weight:600;font-size:16px}
.bank .rows{border-top-color:var(--color-border)}
.bank .rows a{font-weight:600}
.hold{margin:14px 0 0;padding:10px 14px;border-radius:var(--radius-small);background:var(--color-error-soft);color:var(--color-error);font-weight:600;font-size:14px}
.hold.soft{background:var(--color-ask-soft);color:var(--color-ask-strong)}
.uk{margin:14px 0 0;padding:10px 14px;border-radius:var(--radius-small);background:var(--color-surface-subtle);font-size:14px}
.uk b{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--color-text-secondary)}
.atts{margin-top:14px}.atts .prog{font-weight:600;margin:0 0 2px}
.atts .rows .v small{display:block;color:var(--color-text-secondary);font-size:12.5px}
.stt{font-size:11.5px;font-weight:600;padding:2px 8px;border-radius:var(--radius-pill);background:var(--color-surface);color:var(--color-text-secondary);border:1px solid var(--color-border)}
.readonly{color:var(--color-text-secondary);font-size:14px;margin:14px 0 0}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
""".replace("__SPRING__", SPRING)

JS = """
const presence = document.querySelector('wafy-presence');
const post = (form, extra) => fetch(form.getAttribute('action'), {method:'POST', headers:{'X-Wafy':'fetch'}, body:new URLSearchParams([...new FormData(form), ...extra])}).then(r => r.json());
const tick = "<svg class='tick proved' viewBox='0 0 100 100'><path pathLength='1' d='M12.4 65.9L30.3 83.8L62.7 45.1'/></svg>";
document.querySelectorAll('form.decide').forEach(f => f.addEventListener('submit', ev => {
  ev.preventDefault();
  const b = ev.submitter, card = f.closest('.d');
  f.querySelectorAll('button').forEach(x => x.disabled = true);
  if (presence) presence.state = 'thinking';
  post(f, [['action', b.value]]).then(() => {
    card.classList.add('gone');
    const seal = document.createElement('div'); seal.className = 'seal';
    seal.innerHTML = b.value === 'accept' ? tick + '<span>Signed off by you</span>' : b.value === 'edit' ? tick + '<span>Edit saved</span>' : b.value === 'reject' ? "<i class='dot'></i><span>Rejected</span>" : b.value === 'take on' ? tick + '<span>Taken on by you. Wafy accepted nothing on its own.</span>' : b.value === 'decline' ? "<i class='dot'></i><span>Declined by you</span>" : "<i class='dot'></i><span>Wafy will ask the client</span>";
    card.append(seal);
    if (presence) presence.state = 'recorded';
    sessionStorage.setItem('wafy-y', scrollY);
    setTimeout(() => location.replace(location.pathname + '?client=' + f.client.value), 1250);
  }).catch(() => { f.querySelectorAll('button').forEach(x => x.disabled = false); if (presence) presence.state = 'error'; });
}));
function openProof(){const t = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1))); if(!t) return;
  t.closest('details.fold')?.setAttribute('open',''); if(t.matches('details')) t.open = true; t.scrollIntoView({behavior:'smooth', block:'center'});}
addEventListener('hashchange', openProof); openProof();
const flow = document.querySelector('.flow');
if (flow) {
  const lis = [...flow.querySelectorAll('li')], say = flow.querySelector('.say'), track = flow.querySelector('.track');
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const tell = li => { lis.forEach(x => x.classList.toggle('sel', x === li)); say.innerHTML = '<span></span>'; say.firstChild.textContent = li.dataset.say; };
  const measure = () => {
    const a = lis[0].querySelector('.node').getBoundingClientRect(), z = lis.at(-1).querySelector('.node').getBoundingClientRect();
    const vertical = Math.abs(z.top - a.top) > Math.abs(z.left - a.left);
    flow.style.setProperty('--w', (vertical ? z.top - a.top : z.left - a.left) + 'px');
  };
  const count = (b, to) => { const t0 = performance.now(), step = t => { const k = Math.min(1, (t - t0) / 500); b.textContent = Math.round(to * (1 - Math.pow(1 - k, 3))); if (k < 1) requestAnimationFrame(step); }; requestAnimationFrame(step); };
  let run = 0;
  const play = () => {
    const mine = ++run; measure();
    flow.classList.remove('done'); lis.forEach(li => { li.classList.remove('on', 'sel'); li.querySelector('b').textContent = '0'; });
    flow.style.setProperty('--p', 0);
    if (presence) presence.state = 'thinking';
    const go = k => {
      if (mine !== run) return;
      flow.style.setProperty('--p', k / (lis.length - 1));
      setTimeout(() => {
        if (mine !== run) return;
        const li = lis[k]; li.classList.add('on'); count(li.querySelector('b'), +li.dataset.v); tell(li);
        if (k < lis.length - 1) setTimeout(() => go(k + 1), 620);
        else { flow.classList.add('done'); if (presence) presence.state = 'idle'; }
      }, k ? 430 : 120);
    };
    go(0);
  };
  const settle = () => { measure(); flow.style.setProperty('--p', 1); flow.classList.add('done'); lis.forEach(li => { li.classList.add('on'); li.querySelector('b').textContent = li.dataset.v; }); tell(lis.at(-1)); };
  lis.forEach(li => li.addEventListener('click', () => tell(li)));
  document.querySelector('.flowhead button').addEventListener('click', play);
  addEventListener('resize', measure);
  // play once per client per visit; afterwards show the finished flow
  const key = 'wafy-flow-' + flow.dataset.client;
  if (still || sessionStorage.getItem(key)) settle(); else { sessionStorage.setItem(key, 1); play(); }
}
const y = sessionStorage.getItem('wafy-y'); if (y) { sessionStorage.removeItem('wafy-y'); scrollTo(0, +y); }
const send = document.querySelector('form.send');
if (send) send.addEventListener('submit', ev => {
  ev.preventDefault();
  const b = send.querySelector('button'), out = send.querySelector('.sent');
  b.disabled = true; b.textContent = 'Sending…';
  if (presence) presence.state = 'connecting';
  post(send, []).then(r => {
    out.className = 'sent' + (r.ok ? '' : ' bad');
    out.innerHTML = (r.ok ? tick : '') + '<span></span>'; out.lastChild.textContent = r.msg;
    b.textContent = r.ok ? 'Send another test' : 'Try again'; b.disabled = false;
    if (presence) presence.state = r.ok ? 'recorded' : 'error';
  }).catch(() => send.submit());
});
"""


def short(text: str, n: int = 150) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def money(i: dict) -> str:
    return chase.gbp(Decimal(str(i["amount"]))) if i.get("amount") is not None else ""


MINE = ("conflict", "unverified", "answered", "proposed", "needs_fiona")
WAITING = ("open", "acknowledged", "still_open")
DONE = ("cleared", "accepted")
RULES = {"R1": "money in, no invoice", "R2": "invoice past due", "R3": "personal-looking spend", "R4": "no receipt"}
UK_NOTE = ('Only costs "wholly and exclusively" for the business are allowable. '
           "Groceries, takeaways and gym are normally personal.")
ATT = {"matched": ("proved", "Matched to the penny"), "duplicate": ("error", "Duplicate"),
       "unmatched": ("open", "No bank line matches"), "unreadable": ("ask", "Could not be read")}


def is_assistant(r: dict) -> bool:
    return "assistant" in r.get("who", "").lower()


def rule_chip(i: dict) -> str:
    """Which gap rule found this item, and whether Wafy found it on its own."""
    rule = i.get("rule")
    if not rule:
        return ""
    found = " · found by Wafy" if i.get("found_by_wafy") else ""
    return f"<span class='rchip' title='Gap rule that found this item'><b>{e(rule)}</b>{e(RULES.get(rule, 'gap rule'))}{found}</span>"


def ev_row(x: dict, raw_link, k: str = "Bank") -> str:
    name = x.get("file", "").split("/")[-1]
    link = raw_link(x, f"Open {name}, {x['where']}" if x.get("where") else "Open the source") if x.get("file") else ""
    return f"<div><span class='k'>{e(k)}</span><span class='v'>{e(x.get('label', ''))}</span>{link}</div>"


def bank_block(i: dict, raw_link) -> str:
    """The bank evidence behind a conflict, on the card itself, each row opening its source."""
    ev = i.get("bank_evidence") or []
    if not ev and not i.get("bank_supports"):
        return ""
    return ("<section class='bank'><h3>What the bank shows</h3>"
            + (f"<p>{e(i['bank_supports'])}</p>" if i.get("bank_supports") else "")
            + (f"<div class='rows'>{''.join(ev_row(x, raw_link) for x in ev)}</div>" if ev else "") + "</section>")


def attachments_block(i: dict, raw_link) -> str:
    """Each attached document, what code made of it, and the bank line it proves."""
    atts = i.get("attachments") or []
    pr = i.get("progress") or {}
    if not atts and not pr:
        return ""
    h = ["<section class='atts'>"]
    if pr:
        h.append(f"<p class='prog'><span class='proved'>{pr.get('matched', 0)} of {pr.get('of', len(atts))}</span> receipts proved to the penny</p>"
                 "<p class='fine'>Checked by code: a receipt counts only when its total equals a bank line exactly. The rest stays open.</p>")
    rows = []
    for a in atts:
        cls, label = ATT.get(a.get("status"), ("open", str(a.get("status") or "not checked")))
        total = a.get("total")
        try:
            cur = str(a.get("currency") or "GBP").upper()
            sign = {"GBP": "£", "USD": "$", "EUR": "€"}.get(cur, cur + " ")
            total = f"{sign}{Decimal(str(total)):,.2f}" if total is not None else "total not read"
        except Exception:
            total = str(total)
        dup = a.get("duplicate_of")
        line = a.get("line")
        src = a.get("source") or {}
        link = (raw_link(line, "Open the bank line") if line and line.get("file")
                else raw_link(src, "Open the email") if src.get("file") else "")
        rows.append(f"<div><span class='k'><span class='pill {cls}'>{e(label)}</span></span><span class='v'>{e(str(a.get('name', '')))}"
                    f" · {e(str(a.get('merchant') or 'merchant not read'))} · {e(total)}"
                    + (f"<small>{e(line.get('label', ''))}</small>" if line else "")
                    + (f"<small>Same document as {e(str(dup).split('/')[-1])}, already on file. Not counted twice.</small>" if dup else "")
                    + f"</span>{link}</div>")
    if rows:
        h.append(f"<details class='ev' open><summary>{len(atts)} attachments checked</summary><div class='rows att'>{''.join(rows)}</div></details>")
    return "".join(h) + "</section>"


def meter(done: int, mine: int, waiting: int) -> str:
    parts = [("p", done), ("y", mine), ("w", waiting)]
    return "<div class='meter' aria-hidden='true'>" + "".join(
        f"<i class='{k}' style='flex:{n}'></i>" for k, n in parts if n) + "</div>"


def quote_of(r: dict, n: int = 170) -> str:
    who = r["who"].split("<")[0].strip()
    ok = r.get("verified_sender")
    tag = ("" if ok else " · <span class='who-not'>AI assistant, unverified</span>" if is_assistant(r)
           else " · <span class='who-not'>not the client</span>")
    by = r.get("transcribed_by")
    stt = (f" <span class='stt'>Transcribed by {e('ElevenLabs' if 'elevenlabs' in by.lower() else by)}</span>" if by else "")
    return (f"<figure class='{'' if ok else 'not'}'><blockquote>“{e(short(r.get('quote') or r['text'], n))}”</blockquote>"
            f"<figcaption><b>{e(who)}</b>· {e(r['channel'])} · {r['when']:%d %b}{tag}{stt}</figcaption></figure>")


def flow(c: dict, first: str, mine: int) -> str:
    """What Wafy did for this client, in the order it did it. Every number is counted from the run."""
    items = c["items"]
    lines, matched = c["cover"]["lines"], c["cover"]["with_document"]
    extra = sum(1 for i in items if i.get("origin") == "found by Wafy")
    closed = sum(1 for i in items if i["status"] == "cleared")
    records = sum(len(i.get("research", [])) for i in items)
    spared = sum(1 for i in items if i.get("route", {}).get("to") == "reviewer")
    asks, held = len(c["ask_now"]), len(c["ask_later"])
    plural = lambda n, word: f"{n} {word}{'' if n == 1 else 's'}"
    steps = [
        ("code", lines or len(items), "payments read" if lines else "open questions",
         f"Read {lines} card and debit payments and every receipt. {matched} already match a document to the penny."
         if lines else f"Read the firm's query list: {plural(len(items), 'open question')} for this client."),
        ("code", len(items), "things to chase",
         (c.get("gap_check") or {}).get("summary") and f"Gap rules R1 to R4 on the raw bank lines and invoices. {c['gap_check']['summary']}."
         or f"Found {plural(len(items), 'thing')} with no paperwork" + (f", {extra} of them not on the firm's list." if extra else ".")),
        ("code", c["replies_read"], "replies read",
         f"Read {plural(c['replies_read'], 'new message')}: chats, photos, voice notes and emails. "
         + (f"{plural(closed, 'receipt')} matched to the penny and closed." if closed else "None closed an item on its own.")),
        ("code", records, "firm records found",
         f"Looked in last quarter's books, the working papers and the client profile before asking anyone: {plural(records, 'record')} found."),
        ("AI", spared, "kept from the client",
         (f"Decided who to ask. {plural(spared, 'item')} went to you instead of {first}, because the firm's records already explain "
          f"{'it' if spared == 1 else 'them'}." if spared else f"Decided who to ask. Nothing on file answers these, so they go to {first}.")
         + " Code checked the records exist."),
        ("AI", asks, f"question{'' if asks == 1 else 's'} for {first}",
         f"Wrote one short message with {plural(asks, 'question')}" + (f" and held {held} small ones back" if held else "")
         + ". Code checked every amount in it."),
        ("you", mine, "need you",
         f"{plural(mine, 'decision')} for you. Wafy never accepts a spoken answer or an unknown sender on its own."
         if mine else "Nothing needs you right now. Wafy never accepts a spoken answer or an unknown sender on its own."),
    ]
    lis = "".join(
        f"<li class='{'you' + ('' if mine else ' clear') if kind == 'you' else ''}' data-v='{v}' data-say='{e(say)}'>"
        f"<span class='node'>{DOT if kind == 'you' and mine else TICK}</span><b>{v}</b><span class='lab'>{e(lab)}</span>"
        f"<span class='kind'>{'you' if kind == 'you' else kind}</span></li>" for kind, v, lab, say in steps)
    return ("<div class='flowhead'><h2>What Wafy did this week</h2><button class='ghost' type='button'>Replay</button></div>"
            f"<section class='flow' style='--n:{len(steps)}' data-client='{e(c['folder'])}' aria-label='What Wafy did this week'>"
            f"<div class='track'><i class='fill'></i><i class='run'></i></div><ol>{lis}</ol>"
            f"<p class='say' aria-live='polite'><span>{e(steps[-1][3])}</span></p></section>")


def proof_rows(i: dict, raw_link) -> str:
    evidence = i.get("evidence") or []
    rows = [f"<div><span class='k'>Evidence</span><span class='v'>{e(x['label'])}</span>{raw_link(x, 'Open')}</div>"
            for x in evidence[:6]]
    if len(evidence) > 6:
        rows.append(f"<div><span class='k'></span><span class='v'>and {len(evidence) - 6} more lines like these</span></div>")
    cited = set(i.get("route", {}).get("cites") or [])
    rows += [f"<div><span class='k'>{e(x['kind'])}</span><span class='v'>{e(x['text'])}</span>{raw_link(x['source'], 'Open')}</div>"
             for x in i.get("research", []) if x["id"] in cited]
    rows += [f"<div><span class='k'>Message</span><span class='v'>{e(r['who'].split('<')[0].strip())}, {e(r['channel'])}, "
             f"{r['when']:%d %b %H:%M}{', transcribed by ' + e(r['transcribed_by']) if r.get('transcribed_by') else ''}</span>{raw_link(r['source'], 'Open')}</div>" for r in i.get("replies", [])]
    rows += [f"<div><span class='k'>UK rule</span><span class='v'>{e(rule)} Check before sign-off.</span></div>"
             for rule in i.get("rule_notes", [])]
    return ''.join(rows)


def decision_card(i: dict, n: int, raw_link, can_decide: bool = True) -> str:
    """One thing for the reviewer: what it is, what was said, two buttons. The proof sits behind one click."""
    st = i["status"]
    body = ""
    replies = i.get("replies") or []
    reject = True
    if st == "needs_fiona":
        chip = f"<span class='chip ask'>{DOT}Outside the engagement, for Fiona</span>"
        asked = [r for r in replies if r.get("quote") or r.get("text")]
        body = ("<div class='said'>" + (quote_of(asked[-1], 320) if asked else
                f"<figure class='not'><blockquote>“{e(short(i.get('question') or i['title'], 320))}”</blockquote></figure>") + "</div>"
                + (f"<p class='why'>{e(i['conflict'])}</p>" if i.get("conflict") else
                   "<p class='why'>The engagement covers bookkeeping and Self Assessment only.</p>")
                + "<p class='hold soft'>Not accepted by Wafy, and not answered. Taking it on or declining is Fiona's decision.</p>")
        buttons = ("take on", "Take it on"), ("decline", "Decline")
        reject = False
    elif st == "proposed":
        chip = "<span class='chip'>Wafy suggests: no need to ask</span>"
        body = f"<p class='why'>{e(i['route']['reason'])}</p>"
        buttons = ("accept", "No need to ask"), ("ask again", "Ask the client")
    elif st == "conflict":
        chip = "<span class='chip err'>Two different answers</span>"
        body = ("<div class='said'>" + "".join(quote_of(r, 160) for r in replies[-2:]) + "</div>"
                + bank_block(i, raw_link)
                + "<p class='hold'>Not booked. Wafy does not choose between two answers: Fiona decides.</p>")
        buttons = ("ask again", "Ask the client to confirm"), ("accept", "Accept anyway")
    elif st == "unverified":
        ai = bool(replies) and is_assistant(replies[-1])
        first = (i.get("client") or "the client").split()[0]
        chip = (f"<span class='chip ask'>{DOT}From {e(first)}'s AI assistant, unverified</span>" if ai
                else f"<span class='chip ask'>{DOT}Answer is not from the client</span>")
        body = ("<div class='said'>" + (quote_of(replies[-1]) if replies else "") + "</div>"
                + (f"<p class='hold soft'>From {e(first)}'s AI assistant, unverified. Formal answers must come from {e(first)}, "
                   "so nothing is recorded on this answer.</p>" if ai else ""))
        buttons = ("ask again", "Ask the client to confirm"), ("accept", "Accept anyway")
    else:
        chip = "<span class='chip'>The client answered in words</span>"
        body = "<div class='said'>" + (quote_of(replies[-1]) if replies else "") + "</div>"
        buttons = ("accept", "Accept"), ("ask again", "Ask again")
    chip += rule_chip(i)
    notes = list(i.get("rule_notes") or [])
    if re.search(r"gym|grocer|takeaway", i.get("question") or "", re.I) and not any("wholly and exclusively" in x for x in notes):
        notes.insert(0, UK_NOTE)
    notes = [UK_NOTE if "wholly and exclusively" in x and '"wholly and exclusively"' not in x else x for x in notes]
    body += "".join(f"<p class='uk'><b>UK rule to check</b>{e(x)}</p>" for x in notes)
    body += attachments_block(i, raw_link)
    if i.get("decision", {}).get("note"):
        body += f"<p class='uk'><b>Your note</b>{e(i['decision']['note'])}</p>"
    rows = [proof_rows(i, raw_link)]
    for k in i.get("calls", []):
        body += (f"<div class='said'><figure class='call'><blockquote>“{e(short(k['said'], 220))}”</blockquote>"
                 f"<figcaption><b>{e(k['by'])}</b>· on a call with Wafy · {e(k['at'][5:])} UTC · <span class='who-not'>words, not proof</span>"
                 "</figcaption></figure></div>")
        rows.append(f"<div><span class='k'>Call</span><span class='v'>{e(k['by'])} ({e(k['role'])}), {e(k['at'])} UTC: "
                    f"{e(short(k['said'], 300))}</span></div>")
    act = (f"<form class='decide' method='post' action='/decide'>"
           f"<input type='hidden' name='id' value='{e(i['id'])}'><input type='hidden' name='client' value='{e(i['folder'])}'>"
           f"<details class='edit'><summary>Edit the note</summary><textarea name='note' rows='2' placeholder='Your note or corrected wording (saved with the decision)'></textarea>"
           f"<button class='ghost' name='action' value='edit'>Save edit</button></details>"
           f"<div class='act'><button name='action' value='{buttons[0][0]}'>{buttons[0][1]}</button>"
           f"<button class='ghost' name='action' value='{buttons[1][0]}'>{buttons[1][1]}</button>"
           + ("<button class='ghost reject' name='action' value='reject'>Reject</button>" if reject else "") + "</div></form>"
           if can_decide else "<p class='readonly'>Only the reviewer can sign this off.</p>")
    return (f"<article class='d' id='{e(i['id'])}' style='--i:{n}'>{chip}"
            f"<div class='head'><b>{e(i['title'])}</b><span class='badge s-{e(st)}'>{e(st.replace('_', ' '))}</span><span class='amt'>{money(i)}</span></div>{body}{act}"
            f"<details class='ev'><summary>See the proof</summary><div class='rows'>{''.join(rows)}</div></details></article>")


def done_label(i: dict) -> str:
    action = i.get("decision", {}).get("action")
    return {"take on": "taken on by Fiona", "decline": "declined by Fiona"}.get(action, "signed off by Fiona")


def gap_banner(c: dict) -> str:
    """Wafy's own gap check against Fiona's query list, and what else it found."""
    g = c.get("gap_check") or {}
    if not g.get("summary"):
        return ""
    extra = [x if isinstance(x, str) else str(x.get("label") or x.get("title") or x) for x in g.get("extra") or []]
    return (f"<section class='gap' aria-label='Gap check'>{TICK}<div><b>{e(g['summary'])}</b>"
            "<small>Found from the raw bank lines and invoices by four code rules: "
            + "; ".join(f"{k} {v}" for k, v in RULES.items()) + ". Then compared with Fiona's query list.</small>"
            + (f"<details class='ev'><summary>The {len(extra)} more Wafy found</summary><div class='rows'>"
               + "".join(f"<div><span class='v'>{e(x)}</span></div>" for x in extra) + "</div></details>" if extra else "") + "</div></section>")


def render(s: dict, cur: str | None, flash: str, bar_html: str, raw_link, can_send: bool,
           can_decide: bool = True, tail: str = "") -> tuple[str, str]:
    c = next((x for x in s["clients"] if x["folder"] == cur), s["clients"][0])
    first = (c["contact"] or c["name"]).split()[0]
    groups = lambda x: ([i for i in x["items"] if i["status"] in MINE],
                        [i for i in x["items"] if i["status"] in WAITING],
                        [i for i in x["items"] if i["status"] in DONE])
    mine, waiting, done = groups(c)
    asks = len(c["ask_now"])
    main = [f"<div class='flash'>{e(flash)}</div>" if flash else "",
            f"<header class='hero'><wafy-presence state='idle' size='64' label='Wafy'></wafy-presence><div><h1>{e(c['name'])}</h1>"
            f"<p>Open quarter, September to November · {c['replies_read']} new messages read this week</p></div></header>",
            gap_banner(c),
            "<section class='stats' aria-label='Summary'>"
            f"<div class='stat'><b>{DOT if mine else ''}{len(mine)}</b><span>{'need you' if can_decide else 'need the reviewer'}</span></div>"
            f"<div class='stat'><b>{asks}</b><span>{'question' if asks == 1 else 'questions'} for {e(first)}</span></div>"
            f"<div class='stat'><b class='proved'>{len(done)}{TICK if done else ''}</b><span>done</span></div>"
            f"{meter(len(done), len(mine), len(waiting))}</section>",
            flow(c, first, len(mine)),
            "<h2>Your decisions</h2>" if can_decide else "<h2>Decisions for the reviewer</h2>",
            "".join(decision_card(i, n, raw_link, can_decide) for n, i in enumerate(mine))
            or f"<div class='empty'><span class='proved'>{TICK}</span>Nothing needs you for this client.</div>"]
    if asks:
        held = len(c["ask_later"])
        by_model = c["message_by"] != "template"
        main.append(
            f"<h2>Next message to {e(first)}</h2><section class='msg'><div class='to'><span class='av'>{e(first[:1])}</span>"
            f"<span>To <b>{e(c['contact'] or first)}</b> · draft</span></div><pre class='bubble'>{e(c['message'])}</pre>"
            f"<ol class='qs'>" + "".join(f"<li><a class='qlink' href='#q-{e(i['id'])}'>{e(i['title'])}</a><span>{money(i)}</span></li>"
                                          for qid in c['ask_now'] for i in c['items'] if i['id'] == qid) + "</ol>"
            f"<div class='meta'><span>{asks} {'question' if asks == 1 else 'questions'}</span>"
            + (f"<span>{held} small ones held back</span>" if held else "")
            + f"<span class='proved'>{TICK}Every amount checked by code</span>"
            + (f"<span>Worded by AI</span>" if by_model else "") + "</div>"
            f"<form class='send' method='post' action='/send'><input type='hidden' name='client' value='{e(c['folder'])}'>"
            "<input type='hidden' name='week' value='1'><div class='act'>"
            + ("<button>Send a test to our phone</button>" if can_send else "<button disabled>No test channel set</button>")
            + "<span class='sent' role='status' aria-live='polite'></span></div></form>"
            "<p class='fine'>Test only. It goes to the team's own phone, never to the client.</p></section>")
    now = set(c["ask_now"])
    if waiting:
        main.append(f"<details class='fold' open><summary>Waiting on {e(first)}<span class='c'>{len(waiting)}</span></summary>" + "".join(
            f"<details class='line pf' id='q-{e(i['id'])}'{' open' if i['status'] == 'still_open' else ''}><summary><span class='t'>{e(i['title'])}</span><span class='a'>{money(i)}</span>"
            f"{rule_chip(i)}<small>{'replied, nothing proved yet' if i['status'] == 'still_open' else 'in this message' if i['id'] in now else 'held back'}</small></summary>"
            + ("<div class='said'>" + "".join(quote_of(r) for r in [r for r in (i.get('replies') or []) if r.get('quote')][-1:]) + "</div>"
               + ("<p class='hold soft'>Some receipts are proved, the rest are not. Wafy chases again for what is still missing.</p>" if i.get('progress') else
                  "<p class='hold soft'>Replied, nothing proved yet. Words do not prove payment, so Wafy chases again.</p>") if i['status'] == 'still_open' else "")
            + f"{attachments_block(i, raw_link)}<div class='rows'>{proof_rows(i, raw_link)}</div></details>" for i in waiting) + "</details>")
    if done:
        main.append(f"<details class='fold'><summary>Done<span class='c'>{len(done)}</span></summary>" + "".join(
            f"<div class='line'><span class='proved'>{TICK}</span><span class='t'>{e(i['title'])}</span><span class='a'>{money(i)}</span>"
            f"<small>{'matched to the penny' if i['status'] == 'cleared' else done_label(i)}</small></div>" for i in done) + "</details>")
    body = (f"{bar_html}<div class='shell'><main>{''.join(main)}</main></div>"
            f"<script src='/brand/agent/wafy-presence.js'></script><script>{JS}</script>{tail}")
    return f"Wafy · {c['name']}", body
