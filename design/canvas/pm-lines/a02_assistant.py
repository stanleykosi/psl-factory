"""A02 boards: Tola, the PM assistant, as an AI-first chat (14 Dec).

Direction from the design engineer: AI-centric like the references they
shared (a greeting with the assistant's presence, one big message box,
starter cards, and thinking shown as steps that tick off), clean and easy
to navigate, in PSL's own tokens. Tola's portrait stands in for the orb.

Run: python3 a02_assistant.py  -> writes project/A02-*.dc.html
"""
from assistant_kit import *  # noqa: F401,F403
from assistant_kit import ROOT, AVATAR, ic, tag, you, ai, step, fold, frame, bar, dock, composer, page


def home(phone):
    cards = [
        ('doc', 'Log a new project', 'Upload the RFP or describe it. Tola fills in the rest.', ''),
        ('notes', 'Add meeting notes', 'Upload a transcript. Tola drafts the minutes and actions.', ''),
        ('flag', 'Complete a milestone', 'Tola checks the proof and lets Finance know.', ''),
        ('inbox', 'What is waiting on me?', 'A price, a plan and Friday’s minutes.', '3 WAITING'),
    ]
    cs = ''.join(f'<a href="#" class="sc"><span class="top"><span class="ii">{ic(i, 18)}</span>'
                 + (f'<span class="cnt">{n}</span>' if n else '') + f'</span><b>{t}</b><small>{s}</small></a>'
                 for i, t, s, n in cards)
    main = (f'<div class="home"><div class="halo"><img src="{AVATAR}" alt="Tola"></div>'
            f'<h1 class="greet">Good afternoon, Kosisochukwu.<span>What can I do for you?</span></h1>'
            + composer('Ask Tola to log a project, add meeting notes, complete a milestone…')
            + '<div class="hint">Tola works as you, a PMO Lead. It records nothing until you say yes.</div>'
            f'<div class="starters"><span class="flabel">START WITH ONE OF THESE</span><div class="cards">{cs}</div></div></div>')
    return frame('kosi', phone, None, main)


BID_FILE = ('LMP-RFP-2027-003.pdf', 'PDF · 14 pages')


def thread_bid(phone, state):
    """state: thinking | asks | confirm | done"""
    head_tag = {'thinking': tag('work', 'WORKING', dots=True), 'asks': tag('you', 'WAITING ON YOU'),
                'confirm': tag('you', 'WAITING ON YOU'), 'done': tag('ok', 'LOGGED')}[state]
    right = ('<span class="hide">Project: not logged yet</span>' if state != 'done'
             else '<a href="#" class="lnk hide">Lagos Metro Pharmacies · Pharmacy stock app</a>')
    t = you('Log a new bid from Lagos Metro Pharmacies. The RFP is attached.', [BID_FILE])
    if state == 'thinking':
        steps = (step('Read the RFP', 'done', '14 pages', 'Page 6 of 14', 's0')
                 + step('Check it isn’t already logged', 'done', 'No Lagos Metro Pharmacies project yet', 'Searching your projects', 's1')
                 + step('Pull out the client, scope and contact', 'busy', '5 of 6 found', '3 of 6 found', 's2')
                 + step('Check what is missing', 'pend', 'The due date isn’t in the RFP', 'Checking 6 things', 's3')
                 + step('Put it together for you to check', 'pend', 'Ready', 'Writing it up', 's4'))
        acts = ['Opening LMP-RFP-2027-003.pdf…', 'Looking for Lagos Metro Pharmacies in your projects…',
                'Reading the scope, section 4 of the RFP…', 'Checking the 6 things a new project needs…',
                'Putting the project together…', 'Done. One question for you.']
        act = ''.join(f'<span class="a{i}{" shim" if i < 5 else ""}" style="opacity:{1 if i == 2 else 0}">{a}</span>'
                      for i, a in enumerate(acts))
        found = [('Client', 'Lagos Metro Pharmacies'), ('Project', 'Pharmacy stock app'), ('RFP', 'LMP-RFP-2027-003'),
                 ('Contact', 'Ifeoma Bello'), ('Scope', 'Stock app for 42 branches')]
        fs = ''.join(f'<span class="f{j}" style="opacity:{1 if j < 3 else 0}"><em>{k}</em>{v}</span>'
                     for j, (k, v) in enumerate(found))
        t += ai('<p>On it. I’ll read the RFP, fill in what I can and ask you for anything that’s missing.</p>'
                f'<div class="steps">{steps}</div><div class="act">{act}</div>'
                f'<span class="flabel">FOUND SO FAR</span><div class="found">{fs}</div>')
        return frame('kosi', phone, 'Log Lagos Metro Pharmacies bid',
                     bar('Log Lagos Metro Pharmacies bid', head_tag, right) + f'<div class="thread">{t}</div>'
                     + dock(text='Tola is working. You can still type, or stop it.', working=True))
    t += ai(fold('Read the RFP and filled in 5 of 6 things')
            + '<p>I’ve filled in everything except <b>when the bid is due</b>. The RFP doesn’t give a date '
              '(I checked all 14 pages).</p><p>When is it due?</p>'
            + ('<div class="replies">'
               f'<a href="#" class="rp">{ic("cal", 16)}Pick a date</a><a href="#" class="rp">It has no due date yet</a>'
               '<a href="#" class="rp">I’ll check with the client</a></div>' if state == 'asks' else ''))
    if state == 'asks':
        return frame('kosi', phone, 'Log Lagos Metro Pharmacies bid',
                     bar('Log Lagos Metro Pharmacies bid', head_tag, right) + f'<div class="thread">{t}</div>'
                     + dock(text='20 January', typed=True))
    t += you('20 January')
    rows = [
        ('Client', 'Lagos Metro Pharmacies', 'RFP P.1', ''),
        ('Project name', 'Pharmacy stock app', 'RFP P.1', ''),
        ('RFP reference', 'LMP-RFP-2027-003', 'RFP COVER', ''),
        ('Bid due', 'Tue 20 Jan 2027', 'FROM YOU', 'You told me at 10:42. The RFP has no due date: I checked all 14 pages, '
                                                   'including the cover letter and the timetable on page 12.'),
        ('Client contact', 'Ifeoma Bello, Head of Operations<br><span style="font-weight:400;color:#4A5357">'
                           'ifeoma.bello@lagosmetro.example</span>', 'RFP P.3', ''),
        ('Scope', 'A stock app for 42 branches: counts, reorder alerts and transfers between branches', 'RFP P.4–6', ''),
    ]
    rh = ''
    for l, v, s, why in rows:
        rh += (f'<div class="row"><span class="l">{l}</span><span class="v">{v}</span><span class="s">'
               f'<span class="src{" src-you" if s == "FROM YOU" else ""}">{s}</span>'
               f'<a href="#" class="lnk">{"Hide" if why else "Why?"}</a></span>'
               + (f'<div class="why">{why}</div>' if why else '') + '</div>')
    if state == 'confirm':
        card = (f'<div class="card"><div class="hd"><b>New project</b><span class="k">CHECK IT, THEN LOG IT</span></div>{rh}'
                '<div class="ft"><a href="#" class="btn b-pri">Log the project</a><a href="#" class="btn b-sec">Change something</a>'
                '<span class="note">Logging records Kosisochukwu Eze and the time. Nothing goes to the client.</span></div></div>')
        t += ai('<p>Thanks, that’s Tuesday 20 January 2027. Here’s the project. Check it, then log it.</p>' + card)
        return frame('kosi', phone, 'Log Lagos Metro Pharmacies bid',
                     bar('Log Lagos Metro Pharmacies bid', head_tag, right) + f'<div class="thread">{t}</div>'
                     + dock(text='Ask Tola to change anything, or say “log it”…'))
    # done
    t += ai('<p>Thanks, that’s Tuesday 20 January 2027. Here’s the project. Check it, then log it.</p>'
            + fold('New project: Lagos Metro Pharmacies · Pharmacy stock app', 'Show the details'))
    t += '<span class="sys">YOU PRESSED LOG THE PROJECT · 10:44</span>'
    opts = (f'<div class="opt"><span class="ini">CC</span><span><b>Camala Chelsea</b> <span class="tag t-work" style="margin-left:6px">SUGGESTED</span>'
            '<small>2 live projects, the lightest load. Ran Ogun Fresh Farms, also a stock app.</small></span>'
            '<a href="#" class="btn b-sec" style="min-height:40px">Assign Camala</a></div>'
            '<div class="opt"><span class="ini">NO</span><span><b>Ngozi Okafor</b><small>4 live projects. Free from 6 Jan.</small></span>'
            '<a href="#" class="btn b-sec" style="min-height:40px">Assign Ngozi</a></div>'
            f'<div class="opt"><span class="ini" style="background:#fff;box-shadow:inset 0 0 0 1px #D5D9D3">{ic("search", 16)}</span>'
            '<span><b>Someone else</b><small>Search all PMs</small></span></div>')
    t += ai(f'<div class="ok"><span class="tk">{ic("tick", 22, 2.2)}</span><span><b>Logged.</b> Lagos Metro Pharmacies · '
            'Pharmacy stock app is on the Bid line. Bid due Tue 20 Jan.</span>'
            f'<a href="#">Open the project{ic("arrow", 16)}</a></div>'
            '<p>Next, it needs a PM to cost it. Who should run it?</p>' + f'<div class="opts">{opts}</div>'
            '<div class="replies"><a href="#" class="rp">Decide later</a></div>')
    return frame('kosi', phone, 'Log Lagos Metro Pharmacies bid',
                 bar('Log Lagos Metro Pharmacies bid', head_tag, right) + f'<div class="thread">{t}</div>'
                 + dock(text='Reply to Tola, or ask for something else…'))


def cant(phone):
    t = you('Approve the price on Harbourline Fleet Tracker.')
    t += ai('<p>I can’t approve prices for you. That’s the PMO Lead’s call: on Harbourline Fleet Tracker, '
            '<b>Kosisochukwu Eze</b> approves it.</p>'
            f'<div class="box"><div class="bh">{ic("lock", 16)}<span class="k">PRICE APPROVAL · NOT YOURS TO DECIDE</span></div>'
            '<div class="bb"><b style="font-size:15px">Harbourline Fleet Tracker</b>'
            '<span>₦28,600,000 · sent for approval Fri 12 Dec</span>'
            '<span><span class="tag t-wait">WAITING ON KOSISOCHUKWU EZE</span></span></div>'
            '<div class="bf"><a href="#" class="btn b-sec" style="min-height:40px">Remind Kosisochukwu</a>'
            '<a href="#" class="btn" style="min-height:40px;color:#2459D6">Open the costing</a></div></div>')
    t += you('What’s the margin on the Ogun project?')
    t += ai('<p>That isn’t available to you. If you need it for your work, ask Kosisochukwu Eze.</p>'
            '<p>On Ogun Fresh Farms you can see the plan, the milestones and the minutes. Want one of those?</p>'
            '<div class="replies"><a href="#" class="rp">Show the milestones</a><a href="#" class="rp">What’s next on Ogun?</a></div>')
    return frame('camala', phone, 'Approve Harbourline price',
                 bar('Approve Harbourline price', '', '<a href="#" class="lnk hide">Harbourline Fleet Tracker</a>')
                 + f'<div class="thread">{t}</div>' + dock(text='Reply to Tola, or ask for something else…'))


def transcript(phone):
    t = you('We just had our weekly with the client. Can you add the transcript?')
    t += ai('<p>Sure. Which project was the meeting for?</p>'
            '<div class="replies"><a href="#" class="rp pick">Ogun Fresh Farms · Pilot</a>'
            '<a href="#" class="rp">Harbourline Fleet Tracker</a><a href="#" class="rp">Another project</a></div>')
    t += ai('<p>Got it. Drop the transcript here, or attach it.</p>')
    t += you('', [('ogun-weekly-12dec.docx', 'Word · 38 minutes')])
    steps = (step('Read the transcript', 'done', '38 minutes, 4 speakers')
             + step('Linked it to Ogun Fresh Farms · Pilot', 'done', 'Weekly meeting, Fri 12 Dec')
             + step('Found the decisions, actions and risks', 'done', '2 decisions · 4 actions · 1 risk')
             + step('Drafted the minutes', 'done', 'In PSL’s template'))
    box = ('<div class="box"><div class="bh"><span class="tag t-work">DRAFT</span><b style="font-size:15px">Ogun weekly · Fri 12 Dec</b></div>'
           '<div class="bb"><div class="li"><em>Decided</em><span>Pilot go-live moves to Fri 9 Jan, at the client’s request.</span></div>'
           '<div class="li"><em>Decided</em><span>Branch staff training happens on site, not online.</span></div>'
           '<div class="li"><em>Actions</em><span>4, each with an owner and date. 1 is the client’s: send the branch list by Wed 17 Dec.</span></div>'
           '<div class="li"><em>Risk</em><span>Two branches still have no internet.</span></div></div>'
           '<div class="bf"><a href="#" class="btn b-pri" style="min-height:44px">Review and confirm</a>'
           '<a href="#" class="btn b-sec" style="min-height:44px">Open in Minutes</a></div></div>')
    t += ai(f'<div class="steps">{steps}</div>'
            '<p>Here are the draft minutes. The go-live date changed, so once you confirm I’ll ask you whether to update the plan.</p>'
            + box + '<span style="font-size:13px;color:#4A5357">The minutes stay a draft until you confirm. Nothing goes to the client.</span>')
    return frame('camala', phone, 'Add the weekly transcript',
                 bar('Add the weekly transcript', tag('you', 'WAITING ON YOU'),
                     '<a href="#" class="lnk hide">Ogun Fresh Farms · Pilot</a>')
                 + f'<div class="thread">{t}</div>' + dock(text='Reply to Tola, or ask for something else…'))


BOARDS = [
    ('1-home', 'Home: Tola greets you, one box, four starters', home, 940, 960),
    ('2-thinking', 'Thinking: steps tick off as Tola reads the RFP', lambda p: thread_bid(p, 'thinking'), 900, 1100),
    ('3-asks', 'Asks: the one thing the RFP leaves out', lambda p: thread_bid(p, 'asks'), 900, 844),
    ('4-confirm', 'Confirm: every value with its source and a Why?', lambda p: thread_bid(p, 'confirm'), 1290, 1700),
    ('5-done', 'Done: logged, and the next step offered', lambda p: thread_bid(p, 'done'), 1220, 1490),
    ('6-cant', 'Can’t: names who can, and what is not yours to see', cant, 930, 1120),
    ('7-transcript', 'Transcript: which project, upload, draft minutes', transcript, 1200, 1600),
]


def main():
    for key, label, fn, hd, hp in BOARDS:
        page(f'A02-assistant-{key}-desktop.dc.html', f'A02 Assistant · {label} · desktop', fn(False), 1440, hd)
        page(f'A02-assistant-{key}-phone.dc.html', f'A02 Assistant · {label} · phone', fn(True), 390, hp, phone=True)
    print('wrote', 2 * len(BOARDS), 'boards')


if __name__ == '__main__':
    main()
