"""Shared pieces for the Tola assistant boards (A02 and the T jobs pages).

Components, CSS and the page wrapper. Boards are written by a02_assistant.py
and assistant_jobs.py.
"""
import re
from pathlib import Path

ROOT = Path(__file__).parent / 'project'
AVATAR = '/_blob/1edc867478209be5350f9ab937b5d1f3'
NAME = 'Tola'
ASSISTANTS = {'tola': ('Tola', '/_blob/1edc867478209be5350f9ab937b5d1f3'),
              'chidi': ('Chidi', '/_blob/61279614aa22644779933258650fcb2f')}


def set_assistant(key):
    global AVATAR, NAME
    NAME, AVATAR = ASSISTANTS[key]
STATES = re.search(r'<style id="psl-states">.*?</style>',
                   (ROOT / 'A01-concept-a-chat-cards-desktop.dc.html').read_text(), re.S).group(0)
FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100,500;'
         '100,700;125,800&amp;family=IBM+Plex+Sans:wght@400;500;600&amp;family=IBM+Plex+Mono:wght@400;500&amp;display=swap">')
MONO = "'IBM Plex Mono',monospace"

# ---------------------------------------------------------------- icons
def svg(path, size=18, sw=1.6, fill='none'):
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 20 20" aria-hidden="true" fill="{fill}" '
            f'stroke="currentColor" stroke-width="{sw}" stroke-linecap="square">{path}</svg>')

I = {
    'plus': '<path d="M10 4v12M4 10h12"/>',
    'clip': '<path d="M15 9.5l-5.6 5.6a3.3 3.3 0 01-4.7-4.7l6-6a2.2 2.2 0 013.1 3.1l-5.9 5.9a1.1 1.1 0 01-1.6-1.6l5.3-5.3"/>',
    'mic': '<path d="M10 3a2.5 2.5 0 00-2.5 2.5v4a2.5 2.5 0 005 0v-4A2.5 2.5 0 0010 3zM5 9.5a5 5 0 0010 0M10 14.5V17"/>',
    'up': '<path d="M10 16V4M5 9l5-5 5 5"/>',
    'down': '<path d="M5 8l5 5 5-5"/>',
    'tick': '<path d="M4 10.5l4 4 8-9"/>',
    'doc': '<path d="M5 2.5h7l3 3v12H5zM12 2.5v3h3M7.5 10h5M7.5 13h5"/>',
    'notes': '<path d="M4 3.5h12v13H4zM7 7h6M7 10h6M7 13h3.5"/>',
    'flag': '<path d="M5 17.5V3M5 3.5h9.5l-2 3.25 2 3.25H5"/>',
    'inbox': '<path d="M3 11l2.5-7h9L17 11v5.5H3zM3 11h4l1 2h4l1-2h4"/>',
    'search': '<path d="M8.5 3.5a5 5 0 100 10 5 5 0 000-10zM12.2 12.2L16.5 16.5"/>',
    'menu': '<path d="M3 5.5h14M3 10h14M3 14.5h14"/>',
    'lock': '<path d="M5 9h10v8H5zM7 9V6.5a3 3 0 016 0V9"/>',
    'cal': '<path d="M3.5 5h13v11.5h-13zM3.5 8.5h13M7 3v3.5M13 3v3.5"/>',
    'arrow': '<path d="M4 10h11M11 6l4 4-4 4"/>',
    'more': '<path d="M5 10h.01M10 10h.01M15 10h.01" stroke-width="2.6" stroke-linecap="round"/>',
    'stop': '<path d="M6 6h8v8H6z" fill="currentColor"/>',
    'bell': '<path d="M10 3a4.5 4.5 0 00-4.5 4.5c0 4-1.5 5.5-1.5 5.5h12s-1.5-1.5-1.5-5.5A4.5 4.5 0 0010 3zM8.3 16a1.8 1.8 0 003.4 0"/>',
}


def ic(name, size=18, sw=1.6):
    return svg(I[name], size, sw)


# ---------------------------------------------------------------- CSS
CSS = """
*{box-sizing:border-box}
.app{display:flex;flex-direction:column;background:#fff;color:#1F2427;font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:14px}
:where(.app) a{color:inherit;text-decoration:none}
.lnk{color:#2459D6!important;text-decoration:underline!important;text-underline-offset:2px;font-size:13px}
.shell{flex:1;display:grid;grid-template-columns:280px minmax(0,1fr)}
.side{background:#F7F8F6;border-right:1px solid #D5D9D3;padding:20px 16px;display:flex;flex-direction:column;gap:20px}
.newchat svg{flex:none;display:block}
.newchat{display:flex;align-items:center;justify-content:center;gap:8px;min-height:44px;padding:0 14px;line-height:1;background:#fff;box-shadow:inset 0 0 0 2px #1F2427;font-weight:600;border-radius:2px}
.search{display:flex;align-items:center;gap:8px;min-height:40px;padding:0 12px;background:#fff;border:1px solid #D5D9D3;color:#626B6F;font-size:13px}
.group{display:flex;flex-direction:column;gap:2px}
.glabel{font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.06em;color:#4A5357;padding:0 10px 6px}
.chat{display:flex;flex-direction:column;gap:3px;padding:9px 10px;border-radius:2px}
.chat b{font-weight:500;font-size:14px;line-height:1.3}
.chat span{font-family:'IBM Plex Mono',monospace;font-size:11px;color:#626B6F}
.chat:hover{background:#EEF0ED}
.chat.on{background:#fff;box-shadow:inset 0 0 0 1px #D5D9D3}
.chat.on b{font-weight:600}
.role{margin-top:auto;padding:12px;background:#fff;border:1px solid #D5D9D3;font-size:13px;line-height:1.45;color:#4A5357;display:grid;grid-template-columns:28px minmax(0,1fr);gap:10px;align-items:start}
.role img{width:28px;height:28px;border-radius:50%;object-fit:cover;background:#F8E1D3}
.role b{color:#1F2427;font-weight:600}
.main{display:flex;flex-direction:column;min-width:0}
.bar{display:flex;align-items:center;gap:12px;min-height:60px;padding:0 32px;border-bottom:1px solid #D5D9D3}
.bar h2{margin:0;font-size:15px;font-weight:600}
.bar .r{margin-left:auto;display:flex;align-items:center;gap:14px;font-size:13px;color:#4A5357}
.bar .burger{display:none}
.tag{display:inline-flex;align-items:center;gap:6px;padding:3px 8px;font-size:12px;font-weight:600;letter-spacing:.02em;white-space:nowrap;border-radius:2px;line-height:17px}
.t-work{background:#E9EEFB;color:#16388F}.t-you{background:#FBE3D9;color:#9A2F10}.t-ok{background:#DDEFE3;color:#16502F}
.t-wait{background:#FFF1D6;color:#6E4700}.t-neu{background:#E2E5E0;color:#3F474B}
.dots{display:inline-flex;gap:2px}.dots i{width:4px;height:4px;background:currentColor;animation:b3 1s infinite}
.dots i:nth-child(2){animation-delay:.2s}.dots i:nth-child(3){animation-delay:.4s}
.thread{width:100%;max-width:780px;margin:0 auto;padding:36px 0 24px;display:flex;flex-direction:column;gap:26px}
.you{align-self:flex-end;max-width:540px;background:#EEF0ED;padding:12px 16px;font-size:15px;line-height:1.55;display:flex;flex-direction:column;gap:10px;align-items:flex-end}
.file{display:inline-flex;align-items:center;gap:10px;padding:8px 12px 8px 10px;background:#fff;border:1px solid #D5D9D3;font-size:13px;font-weight:500}
.file small{font-family:'IBM Plex Mono',monospace;color:#4A5357;font-size:11px;font-weight:400}
.ai{display:grid;grid-template-columns:36px minmax(0,1fr);gap:14px;align-items:start}
.av{width:36px;height:36px;border-radius:50%;object-fit:cover;background:#F8E1D3;box-shadow:0 0 0 2px #fff,0 0 0 3.5px #C77A52;display:block}
.ai .c{display:flex;flex-direction:column;gap:14px;padding-top:6px;min-width:0}
.ai p{margin:0;font-size:15px;line-height:1.6}
.sys{align-self:center;font-size:12px;color:#4A5357;font-family:'IBM Plex Mono',monospace;letter-spacing:.02em}
.steps{display:flex;flex-direction:column}
.st{position:relative;display:grid;grid-template-columns:20px minmax(0,1fr);column-gap:12px;padding:6px 0}
.st:not(:last-child)::after{content:'';position:absolute;left:9.5px;top:30px;bottom:-2px;width:1px;background:#C9CDC7}
.ico{position:relative;width:20px;height:20px}
.ico>i{position:absolute;inset:0;display:grid;place-items:center;opacity:0}
.ico .pend span{width:10px;height:10px;border:1.5px solid #C9CDC7}
.ico .busy span{display:flex;gap:2px}.ico .busy b{width:4.5px;height:4.5px;background:#C9CDC7;animation:b3 1s infinite}
.ico .busy b:first-child{background:#2459D6}.ico .busy b:nth-child(2){animation-delay:.2s}.ico .busy b:nth-child(3){animation-delay:.4s}
.ico .tick{color:#1F2427}
.is-pend .pend,.is-busy .busy,.is-done .tick{opacity:1}
.lb{font-size:14.5px;font-weight:500;line-height:20px;color:#1F2427}
.is-pend .lb{color:#626B6F}
.metas{display:inline-grid;margin-left:8px}.metas>span{grid-area:1/1;font-size:13.5px;color:#4A5357;opacity:0;white-space:nowrap}
.is-busy .mb,.is-done .mt{opacity:1}
.mb{color:#16388F!important}
.act{display:grid;font-size:14px;margin-top:2px}.act>span{grid-area:1/1;opacity:0}
.shim{background:linear-gradient(90deg,#4A5357 0%,#4A5357 38%,#C9CDC7 50%,#4A5357 62%,#4A5357 100%);background-size:220% 100%;-webkit-background-clip:text;background-clip:text;color:transparent;animation:shim 1.8s linear infinite}
.found{display:flex;flex-wrap:wrap;gap:8px}
.found>span{display:inline-flex;gap:6px;align-items:center;padding:6px 10px;background:#F7F8F6;border:1px solid #D5D9D3;font-size:13px}
.found>span em{font-style:normal;color:#4A5357}
.flabel{font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.06em;color:#4A5357}
.fold{display:inline-flex;align-items:center;gap:10px;font-size:14px;color:#4A5357;align-self:flex-start;min-height:32px;padding:0 10px 0 0}
.fold b{font-weight:500;color:#1F2427}
.fold .tk{width:20px;height:20px;display:grid;place-items:center;color:#22764A}
.replies{display:flex;flex-wrap:wrap;gap:8px}
.rp{display:inline-flex;align-items:center;gap:8px;min-height:40px;padding:0 14px;background:#fff;box-shadow:inset 0 0 0 1.5px #1F2427;font-weight:500;border-radius:2px}
.rp:hover{background:#EEF0ED}
.rp.pick{background:#1F2427;color:#fff;box-shadow:none}
.card{border:2px solid #1F2427;background:#fff}
.card .hd{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid #D5D9D3}
.card .hd b{font-family:Archivo,sans-serif;font-stretch:112%;font-weight:800;font-size:18px}
.card .hd .k{font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.06em;color:#4A5357;margin-left:auto}
.row{display:grid;grid-template-columns:140px minmax(0,1fr) auto;gap:6px 14px;padding:12px 18px;border-bottom:1px solid #D5D9D3;align-items:baseline}
.row .l{color:#4A5357;font-size:13px}
.row .v{font-weight:600;font-size:14.5px;line-height:1.45}
.row .s{display:flex;align-items:center;gap:10px;justify-self:end}
.src{font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.04em;padding:2px 7px;background:#E2E5E0;color:#3F474B;border-radius:2px;white-space:nowrap}
.src.src-you{background:#FBE3D9;color:#9A2F10}
.why{grid-column:2 / 4;background:#F7F8F6;padding:10px 12px;font-size:13px;line-height:1.5;color:#1F2427}
.ft{display:flex;align-items:center;gap:10px;padding:14px 18px;background:#F7F8F6;flex-wrap:wrap}
.ft .note{flex-basis:100%;font-size:13px;color:#4A5357;margin-top:2px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:44px;padding:0 18px;font-weight:600;border-radius:2px;white-space:nowrap}
.b-pri{background:#2459D6;color:#fff!important}.b-sec{background:#fff;box-shadow:inset 0 0 0 2px #1F2427}
.ok{display:grid;grid-template-columns:24px minmax(0,1fr) auto;gap:12px;align-items:center;padding:14px 18px;background:#DDEFE3;color:#16502F}
.ok b{font-weight:600}.ok .tk{color:#22764A}
.ok a{font-weight:600;display:inline-flex;align-items:center;gap:6px;color:#16502F!important;text-decoration:underline!important;text-underline-offset:2px}
.opts{display:flex;flex-direction:column;border:1px solid #D5D9D3}
.opt{display:grid;grid-template-columns:40px minmax(0,1fr) auto;gap:14px;align-items:center;padding:12px 16px;border-bottom:1px solid #D5D9D3}
.opt:last-child{border-bottom:0}.opt:hover{background:#F7F8F6}
.ini{width:40px;height:40px;border-radius:50%;display:grid;place-items:center;background:#E2E5E0;color:#3F474B;font-weight:600;font-size:13px}
.opt b{font-weight:600}.opt small{display:block;color:#4A5357;font-size:13px;margin-top:2px}
.box{border:1px solid #D5D9D3;background:#fff}
.box .bh{display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid #D5D9D3}
.box .bh .k{font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.06em;color:#4A5357}
.box .bb{padding:12px 16px;display:flex;flex-direction:column;gap:8px;font-size:14px;line-height:1.5}
.box .bf{display:flex;gap:10px;padding:12px 16px;border-top:1px solid #D5D9D3;flex-wrap:wrap}
.li{display:grid;grid-template-columns:96px minmax(0,1fr);gap:10px}.li em{font-style:normal;color:#4A5357;font-size:13px}
.dock{margin-top:auto;padding:12px 32px 26px}
.composer{max-width:780px;margin:0 auto;background:#fff;border:2px solid #1F2427;padding:14px 12px 10px 18px;display:flex;flex-direction:column;gap:12px}
.composer .tx{font-size:15px;color:#626B6F;min-height:24px;line-height:1.5}
.composer .tx.typed{color:#1F2427}
.caret{display:inline-block;width:1.5px;height:18px;background:#1F2427;vertical-align:-3px;margin-left:1px;animation:caret 1s steps(1) infinite}
.tools{display:flex;align-items:center;gap:8px}
.tb{display:inline-flex;align-items:center;gap:8px;min-height:40px;padding:0 12px;border:1px solid #D5D9D3;background:#fff;font-size:13px;font-weight:500;border-radius:2px}
.tb:hover{background:#F7F8F6}
.sq{width:40px;height:40px;display:inline-flex;align-items:center;justify-content:center;border-radius:2px;color:#1F2427}
.send{background:#2459D6;color:#fff}.send.off{background:#C9CDC7;color:#4A5357}.stopb{background:#1F2427;color:#fff}
.hint{font-size:12.5px;color:#4A5357;text-align:center;margin-top:10px}
.home{flex:1;display:flex;flex-direction:column;align-items:center;padding:64px 32px 48px}
.halo{position:relative;width:210px;height:210px;display:grid;place-items:center}
.halo::before{content:'';position:absolute;inset:0;border-radius:50%;background:radial-gradient(circle,#F8E1D3 0%,rgba(248,225,211,.6) 42%,rgba(248,225,211,0) 70%);animation:breathe 4.5s ease-in-out infinite}
.halo::after{content:'';position:absolute;inset:38px;border-radius:50%;border:1.5px solid rgba(199,122,82,.35);animation:ring 4.5s ease-in-out infinite}
.halo img{width:118px;height:118px;border-radius:50%;object-fit:cover;position:relative;box-shadow:0 0 0 4px #fff;background:#F8E1D3}
.greet{margin:14px 0 0;text-align:center;font-family:Archivo,sans-serif;font-stretch:112%;font-weight:800;font-size:40px;line-height:1.12}
.greet span{display:block;color:#626B6F}
.home .composer{width:820px;max-width:820px;margin-top:36px;min-height:150px}
.home .composer .tx{flex:1}
.starters{width:820px;margin-top:40px;display:flex;flex-direction:column;gap:12px}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.sc{background:#F7F8F6;padding:16px;min-height:150px;display:flex;flex-direction:column;gap:6px;border:1px solid transparent}
.sc:hover{border-color:#1F2427;background:#fff}
.sc .top{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}.sc .ii{width:34px;height:34px;display:grid;place-items:center;background:#fff;border:1px solid #D5D9D3}
.sc b{font-weight:600;font-size:14.5px}.sc small{font-size:13px;color:#4A5357;line-height:1.45}
.sc .cnt{font-size:12px;font-weight:600;background:#FBE3D9;color:#9A2F10;padding:3px 8px;border-radius:2px}
@keyframes b3{0%,100%{background:#C9CDC7}35%{background:#2459D6}}
@keyframes shim{0%{background-position:100% 0}100%{background-position:-120% 0}}
@keyframes breathe{0%,100%{transform:scale(.94);opacity:.85}50%{transform:scale(1.04);opacity:1}}
@keyframes ring{0%,100%{transform:scale(1);opacity:.9}50%{transform:scale(1.08);opacity:.35}}
@keyframes caret{50%{opacity:0}}
/* phone */
.ph .shell{display:block}.ph .side{display:none}
.ph .bar{padding:0 12px 0 6px;min-height:52px;gap:8px}.ph .bar .burger{display:inline-flex;width:44px;height:44px;align-items:center;justify-content:center}
.ph .bar h2{font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.ph .bar .r .hide{display:none}
.ph .thread{padding:20px 16px 16px;gap:20px}
.ph .you{max-width:300px;font-size:15px}
.ph .ai{grid-template-columns:28px minmax(0,1fr);gap:10px}.ph .av{width:28px;height:28px}
.ph .ai .c{padding-top:3px;gap:12px}
.ph .metas{display:grid;margin:2px 0 0}.ph .metas>span{white-space:normal}
.ph .row{grid-template-columns:minmax(0,1fr) auto;padding:12px 14px}
.ph .row .l{grid-column:1;grid-row:1}.ph .row .s{grid-column:2;grid-row:1}.ph .row .v{grid-column:1 / 3;grid-row:2}.ph .why{grid-column:1 / 3;grid-row:3}
.ph .card .hd{padding:12px 14px;flex-wrap:wrap}.ph .card .hd .k{margin-left:0;flex-basis:100%}
.ph .ft{padding:12px 14px}.ph .ft .btn{flex:1 1 100%;min-height:50px}
.ph .ok{grid-template-columns:24px minmax(0,1fr);padding:12px 14px}.ph .ok a{grid-column:2}
.ph .opt{grid-template-columns:40px minmax(0,1fr);padding:12px 14px}.ph .opt .btn{grid-column:2;justify-self:start}
.ph .rp{min-height:44px}.ph .fold .lnk{white-space:nowrap}
.ph .dock{padding:10px 12px 14px;border-top:1px solid #D5D9D3}
.ph .composer{padding:10px 8px 8px 14px;gap:8px}.ph .composer .tx{font-size:15px}
.ph .tb span{display:none}.ph .tb{min-height:44px;width:44px;justify-content:center;padding:0}.ph .sq{width:44px;height:44px}
.ph .hint{font-size:12px}
.ph .home{padding:28px 16px 20px}
.ph .halo{width:150px;height:150px}.ph .halo::after{inset:26px}.ph .halo img{width:86px;height:86px}
.ph .greet{font-size:26px;margin-top:8px}
.ph .home .composer{width:100%;margin-top:22px;min-height:120px}
.ph .starters{width:100%;margin-top:22px}
.ph .cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.ph .sc{min-height:132px;padding:14px}
.ph .box .bh,.ph .box .bb,.ph .box .bf{padding-left:14px;padding-right:14px}.ph .li{grid-template-columns:1fr;gap:2px}
@media (prefers-reduced-motion: reduce){*,*::before,*::after{animation:none!important}}
"""


# ---------------------------------------------------------------- pieces
USERS = {
    'kosi': ('Kosisochukwu Eze', 'PMO Lead'),
    'camala': ('Camala Chelsea', 'PM'),
    'tunde': ('Tunde Bakare', 'CTO'),
    'ojowa': ('Ojowa Odunayo', 'CEO'),
}


def nav_desktop(user):
    name, role = USERS[user]
    tabs = ['My work'] + (['Invoices'] if 'Finance' in role or 'Payroll' in role else []) + ['Projects', 'Overview', 'Finance', 'Assistant', 'Setup']
    links = ''.join(
        f'<a href="#" style="padding:18px 14px 16px;color:{"#fff" if t == "Assistant" else "#C8CDD0"};'
        f'text-decoration:none;border-bottom:3px solid {"#C8401C" if t == "Assistant" else "transparent"};font-weight:500">{t}</a>'
        for t in tabs)
    return ('<nav aria-label="Main" style="flex:none;background:#1F2427;color:#fff"><div style="padding:0 28px;min-height:56px;'
            'display:flex;align-items:center;gap:24px"><span style="font-family:Archivo,sans-serif;font-stretch:125%;font-weight:800;'
            f'font-size:17px;letter-spacing:.02em">PSL FACTORY</span><div style="display:flex">{links}</div>'
            '<div style="margin-left:auto;display:flex;align-items:center;gap:14px"><span style="font-size:13px;color:#C8CDD0">'
            f'{name} &#183; {role}</span><a href="#" style="min-height:40px;display:inline-flex;align-items:center;padding:0 16px;'
            'background:#C8401C;color:#fff;text-decoration:none;font-weight:600;border-radius:2px">Start work</a></div></div></nav>')


def nav_phone(user):
    name, role = USERS[user]
    tabs = ['My work'] + (['Invoices'] if 'Finance' in USERS[user][1] or 'Payroll' in USERS[user][1] else []) + ['Projects', 'Overview', 'Assistant']
    links = ''.join(
        f'<a href="#" style="padding:11px 7px 9px;color:{"#fff" if t == "Assistant" else "#C8CDD0"};text-decoration:none;'
        f'border-bottom:3px solid {"#C8401C" if t == "Assistant" else "transparent"};font-weight:500;font-size:12px;white-space:nowrap">{t}</a>'
        for t in tabs)
    return ('<nav aria-label="Main" style="flex:none;background:#1F2427;color:#fff"><div style="padding:0 16px;min-height:52px;'
            'display:flex;align-items:center;justify-content:space-between"><span style="font-family:Archivo,sans-serif;'
            'font-stretch:125%;font-weight:800;font-size:15px;letter-spacing:.02em">PSL FACTORY</span>'
            f'<span style="font-size:12px;color:#C8CDD0">{name} &#183; {role}</span></div>'
            f'<div style="display:flex;overflow:hidden;border-top:1px solid #353D41">{links}</div></nav>')


CHATS = {
    'kosi': [('TODAY', [('Log Lagos Metro Pharmacies bid', 'New project'),
                        ('What is waiting on me?', '3 things'),
                        ('Ogun minutes from Friday', 'Ogun Fresh Farms')]),
             ('EARLIER', [('Kano Agro plan change', 'Kano Agro · Planning'),
                          ('Harbourline price check', 'Harbourline Fleet Tracker'),
                          ('Assign a PM to Edo Water', 'Edo Water Board')])],
    'camala': [('TODAY', [('Approve Harbourline price', 'Harbourline Fleet Tracker'),
                          ('Add the weekly transcript', 'Ogun Fresh Farms'),
                          ('What is late this week?', '2 projects')]),
               ('EARLIER', [('Complete Designs approved', 'Ogun Fresh Farms'),
                            ('Weekly report for Harbourline', 'Harbourline Fleet Tracker')])],
}


def side(user, selected=None, selected_sub=''):
    name, role = USERS[user]
    groups = ''
    chats = CHATS.get(user, CHATS['kosi' if role != 'PM' else 'camala'])
    if selected and all(t != selected for _, items in chats for t, _p in items):
        today = [(selected, selected_sub)] + [c for c in chats[0][1]][:2]
        chats = [('TODAY', today), chats[1]]
    for label, items in chats:
        rows = ''.join(f'<a href="#" class="chat{" on" if t == selected else ""}"><b>{t}</b><span>{p}</span></a>'
                       for t, p in items)
        groups += f'<div class="group"><span class="glabel">{label}</span>{rows}</div>'
    first = name.split()[0]
    return (f'<aside class="side"><a href="#" class="newchat">{ic("plus")}New chat</a>'
            f'<div class="search">{ic("search", 16)}Search chats</div>{groups}'
            f'<div class="role"><img src="{AVATAR}" alt=""><span>{NAME} works as <b>{first}, {role}</b>. '
            'It can do what you can do, and asks before it records anything.</span></div></aside>')


def bar(title, tag_html='', right=''):
    return (f'<div class="bar"><a href="#" class="burger" aria-label="Chats">{ic("menu", 20)}</a><h2>{title}</h2>{tag_html}'
            f'<div class="r">{right}<span class="tag t-wait hide">SAMPLE DATA</span>'
            f'<a href="#" class="sq" aria-label="More">{ic("more", 20)}</a></div></div>')


def tag(kind, text, dots=False):
    d = '<span class="dots"><i></i><i></i><i></i></span>' if dots else ''
    return f'<span class="tag t-{kind}">{d}{text}</span>'


def you(text, files=()):
    f = ''.join(f'<span class="file">{ic("doc", 18)}<span>{n}<br><small>{m}</small></span></span>' for n, m in files)
    t = f'<span>{text}</span>' if text else ''
    return f'<div class="you">{t}{f}</div>'


def ai(inner):
    return f'<div class="ai"><img class="av" src="{AVATAR}" alt="{NAME}"><div class="c">{inner}</div></div>'


def composer(text=None, typed=False, working=False, big=False):
    if typed:
        tx = f'<div class="tx typed">{text}<span class="caret"></span></div>'
    else:
        tx = f'<div class="tx">{text}</div>'
    if working:
        right = f'<a href="#" class="sq stopb" aria-label="Stop">{ic("stop", 16)}</a>'
    else:
        right = f'<a href="#" class="sq send{"" if typed else " off"}" aria-label="Send">{ic("up", 18, 1.9)}</a>'
    return (f'<div class="composer">{tx}<div class="tools"><a href="#" class="tb">{ic("clip", 17)}<span>Attach</span></a>'
            f'<a href="#" class="tb">{ic("flag", 16)}<span>Project: any</span>{ic("down", 14)}</a>'
            f'<span style="margin-left:auto"></span><a href="#" class="sq" aria-label="Speak">{ic("mic", 18)}</a>{right}</div></div>')


def dock(**kw):
    hint = kw.pop('hint', f'{NAME} can make mistakes. It shows where each value came from, and records nothing until you say yes.')
    return f'<div class="dock">{composer(**kw)}<div class="hint">{hint}</div></div>'


def step(label, state, done_meta='', busy_meta='', cls=''):
    return (f'<div class="st is-{state} {cls}"><span class="ico"><i class="pend"><span></span></i>'
            f'<i class="busy"><span><b></b><b></b><b></b></span></i><i class="tick">{ic("tick", 16, 2)}</i></span>'
            f'<span><span class="lb">{label}</span><span class="metas"><span class="mt">{done_meta}</span>'
            f'<span class="mb">{busy_meta}</span></span></span></div>')


def fold(text, more='Show the steps'):
    return (f'<a href="#" class="fold"><span class="tk">{ic("tick", 16, 2)}</span><b>{text}</b>'
            f'<span class="lnk" style="font-size:13px">{more}</span>{ic("down", 14)}</a>')


# ---------------------------------------------------------------- thinking animation
T = 12.0
STEP_T = [(0.8 + i * 2.0, 2.8 + i * 2.0) for i in range(5)]
HOLD_END, RESET = 11.6, 11.8
NOW = 5.8  # the still frame: steps 1-2 done, step 3 busy


def pct(t):
    return f'{t / T * 100:.2f}%'


def frames(name, prop, segs):
    """segs: [(start, value)], held until the next start, 0.25s fade between."""
    out = []
    for k, (t0, v) in enumerate(segs):
        t1 = segs[k + 1][0] if k + 1 < len(segs) else T
        a = t0 + (0.25 if k else 0)
        out.append(f'{pct(a)},{pct(max(a, t1))}{{{prop}:{v}}}')
    return f'@keyframes {name}{{{"".join(out)}}}'


def anim_css():
    css, rules = [], []
    for i, (s, e) in enumerate(STEP_T):
        css += [frames(f'p{i}', 'opacity', [(0, 1), (s, 0), (RESET, 1)]),
                frames(f'u{i}', 'opacity', [(0, 0), (s, 1), (e, 0)]),
                frames(f'd{i}', 'opacity', [(0, 0), (e, 1), (RESET, 0)]),
                frames(f'l{i}', 'color', [(0, '#626B6F'), (s, '#1F2427'), (RESET, '#626B6F')]),
                frames(f'a{i}', 'opacity', [(0, 0), (s, 1), (e, 0)])]
        rules += [f'.s{i} .pend{{animation:p{i} {T}s linear -{NOW}s infinite}}',
                  f'.s{i} .busy{{animation:u{i} {T}s linear -{NOW}s infinite}}',
                  f'.s{i} .tick,.s{i} .mt{{animation:d{i} {T}s linear -{NOW}s infinite}}',
                  f'.s{i} .mb{{animation:u{i} {T}s linear -{NOW}s infinite}}',
                  f'.s{i} .lb{{animation:l{i} {T}s linear -{NOW}s infinite}}',
                  f'.a{i}{{animation:a{i} {T}s linear -{NOW}s infinite}}']
    css.append(frames('a5', 'opacity', [(0, 0), (STEP_T[4][1], 1), (RESET, 0)]))
    rules.append(f'.a5{{animation:a5 {T}s linear -{NOW}s infinite}}')
    s2, e2 = STEP_T[2]
    for j in range(5):
        css.append(frames(f'f{j}', 'opacity', [(0, 0), (s2 + 0.2 + j * 0.4, 1), (RESET, 0)]))
        rules.append(f'.f{j}{{animation:f{j} {T}s linear -{NOW}s infinite}}')
    return '\n'.join(css + rules)


# ---------------------------------------------------------------- boards
def page(fname, title, body, w, h, phone=False):
    html = (f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>{title}</title>\n'
            f'<script src="./support.js"></script>\n</head>\n<body>\n<x-dc>\n<helmet>\n{FONTS}\n'
            f'<style>body{{margin:0;background:#fff}}</style>\n<style>{CSS}\n{JOB_CSS}\n{anim_css()}</style>{STATES}</helmet>'
            f'<div class="app{" ph" if phone else ""}" style="width:{w}px;min-height:{h}px">{body}</div>\n</x-dc>\n'
            f'<script type="text/x-dc" data-dc-script data-props=\'{{"$preview":{{"width":{w},"height":{h}}}}}\'>\n'
            'class Component extends DCLogic { renderVals() { return {}; } }\n</script>\n</body>\n</html>\n')
    (ROOT / fname).write_text(html)


def frame(user, phone, sidebar_sel, main):
    if phone:
        return nav_phone(user) + f'<div class="shell"><section class="main" style="min-height:inherit">{main}</section></div>'
    return nav_desktop(user) + f'<div class="shell">{side(user, sidebar_sel)}<section class="main">{main}</section></div>'




# ---------------------------------------------------------------- job conversations (T pages)
def btn(kind, label):
    k = {'pri': 'b-pri', 'sec': 'b-sec', 'ok': 'b-ok', 'link': 'b-link', 'ret': 'b-ret'}[kind]
    return f'<a href="#" class="btn {k}">{label}</a>'


def b_card(c):
    rows = ''
    for r in c.get('rows', []):
        label, value, src = r[0], r[1], r[2]
        why = r[3] if len(r) > 3 else None
        mine = src.upper().startswith(('FROM YOU', 'YOU'))
        rows += (f'<div class="row"><span class="l">{label}</span><span class="v">{value}</span><span class="s">'
                 + (f'<span class="src{" src-you" if mine else ""}">{src}</span>' if src else '')
                 + f'<a href="#" class="lnk">{"Hide" if why else "Why?"}</a></span>'
                 + (f'<div class="why">{why}</div>' if why else '') + '</div>')
    buttons = ''.join(btn(k, l) for k, l in c.get('buttons', [('pri', 'Confirm'), ('sec', 'Change something')]))
    note = f'<span class="note">{c["note"]}</span>' if c.get('note') else ''
    head_tag = tag(*c['tag']) if c.get('tag') else ''
    return (f'<div class="card"><div class="hd">{head_tag}<b>{c["title"]}</b><span class="k">{c.get("k", "CHECK IT, THEN CONFIRM")}</span></div>'
            f'{rows}<div class="ft">{buttons}{note}</div></div>')


def b_box(c):
    icon = ic(c['icon'], 16) if c.get('icon') else ''
    head_tag = tag(*c['tag']) if c.get('tag') else ''
    k = c.get('k')
    title = f'<b style="font-size:15px">{c["title"]}</b>' if c.get('title') else ''
    head = f'{icon}{head_tag}<span class="k">{k}</span>' if k else f'{icon}{head_tag}{title}'
    lines = ''.join(f'<div class="li"><em>{a}</em><span>{b}</span></div>' if a else f'<span>{b}</span>'
                    for a, b in c.get('lines', []))
    if k and title:
        lines = title + lines
    body = f'<div class="bb">{lines}</div>' if lines else ''
    buttons = ''.join(btn(kk, l) for kk, l in c.get('buttons', []))
    foot = f'<div class="bf">{buttons}</div>' if buttons else ''
    return f'<div class="box"><div class="bh">{head}</div>{body}{foot}</div>'


def b_table(head, rows):
    th = ''.join(f'<th>{h}</th>' for h in head)
    tr = ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>' for r in rows)
    return f'<div class="tbl"><table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'


def b_opts(opts):
    out = ''
    for o in opts:
        ini, name, sub = o[0], o[1], o[2]
        sug = o[3] if len(o) > 3 else False
        label = o[4] if len(o) > 4 else None
        badge = '<span class="tag t-work" style="margin-left:6px">SUGGESTED</span>' if sug else ''
        b = f'<a href="#" class="btn b-sec" style="min-height:40px">{label}</a>' if label else ''
        av = (f'<span class="ini" style="background:#fff;box-shadow:inset 0 0 0 1px #D5D9D3">{ic("search", 16)}</span>'
              if ini == '?' else f'<span class="ini">{ini}</span>')
        out += f'<div class="opt">{av}<span><b>{name}</b>{badge}<small>{sub}</small></span>{b}</div>'
    return f'<div class="opts">{out}</div>'


def block(b):
    kind = b[0]
    if kind == 'p':
        return f'<p>{b[1]}</p>'
    if kind == 'steps':
        return '<div class="steps">' + ''.join(step(l, 'done', m) for l, m in b[1]) + '</div>'
    if kind == 'fold':
        return fold(b[1], b[2] if len(b) > 2 else 'Show the steps')
    if kind == 'replies':
        picked = b[2] if len(b) > 2 else None
        return '<div class="replies">' + ''.join(
            f'<a href="#" class="rp{" pick" if i == picked else ""}">{r}</a>' for i, r in enumerate(b[1])) + '</div>'
    if kind == 'card':
        return b_card(b[1])
    if kind == 'box':
        return b_box(b[1])
    if kind == 'table':
        return b_table(b[1], b[2])
    if kind == 'opts':
        return b_opts(b[1])
    if kind == 'done':
        link = b[2] if len(b) > 2 else None
        a = f'<a href="#">{link}{ic("arrow", 16)}</a>' if link else '<span></span>'
        return f'<div class="ok"><span class="tk">{ic("tick", 22, 2.2)}</span><span>{b[1]}</span>{a}</div>'
    if kind == 'note':
        return f'<span class="small-note">{b[1]}</span>'
    if kind == 'wait':
        return f'<div class="waitbar">{ic("bell", 18)}<span>{b[1]}</span></div>'
    if kind == 'stop':
        return f'<div class="stopbar">{ic("lock", 18)}<span>{b[1]}</span></div>'
    raise ValueError(f'unknown block {kind}')


def turn(t):
    if t[0] == 'you':
        return you(t[1], t[2] if len(t) > 2 else ())
    if t[0] == 'ai':
        return ai(''.join(block(b) for b in t[1]))
    if t[0] == 'sys':
        return f'<span class="sys">{t[1]}</span>'
    raise ValueError(f'unknown turn {t[0]}')


JOB_CSS = """
.b-ok{background:#22764A;color:#fff!important}.b-link{color:#2459D6!important;padding:0 6px}
.b-ret{background:#fff;box-shadow:inset 0 0 0 2px #9A2F10;color:#9A2F10!important}
.tbl{border:1px solid #D5D9D3;overflow:hidden}.tbl table{width:100%;border-collapse:collapse;font-size:13.5px}
.tbl th{text-align:left;font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.06em;font-weight:500;color:#4A5357;background:#F7F8F6;padding:9px 12px;border-bottom:1px solid #D5D9D3}
.tbl td{padding:10px 12px;border-bottom:1px solid #D5D9D3;vertical-align:top;line-height:1.45}.tbl tr:last-child td{border-bottom:0}
.small-note{font-size:13px;color:#4A5357;line-height:1.5}
.waitbar,.stopbar{display:grid;grid-template-columns:20px minmax(0,1fr);gap:10px;align-items:start;padding:12px 16px;font-size:14px;line-height:1.5}
.waitbar{background:#FFF1D6;color:#6E4700}.stopbar{background:#FBE3D9;color:#9A2F10}
.ph .tbl{overflow-x:auto}.ph .tbl table{font-size:13px}.ph .tbl th,.ph .tbl td{padding:8px 10px}
"""


def render_job(job, phone):
    user = job['user']
    tg = tag(*job['tag']) if job.get('tag') else ''
    right = (f'<a href="#" class="lnk hide">{job["project"]}</a>' if job.get('project') else '')
    body = ''.join(turn(t) for t in job['turns'])
    main = (bar(job['chat'], tg, right) + f'<div class="thread">{body}</div>'
            + dock(text=job.get('composer', f'Reply to {NAME}, or ask for something else…'),
                   typed=job.get('typed', False)))
    if phone:
        return frame(user, True, None, main)
    return nav_desktop(user) + (f'<div class="shell">{side(user, job["chat"], job.get("project") or "New chat")}'
                                f'<section class="main">{main}</section></div>')
