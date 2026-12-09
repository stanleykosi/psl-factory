"""Kickvale developer brief in the client's own plain words. Usage: make_brief.py OUTFILE"""
import sys
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
ss=getSampleStyleSheet()
H1=ParagraphStyle('H1',parent=ss['Title'],fontSize=18,alignment=0); H2=ParagraphStyle('H2',parent=ss['Heading2'],fontSize=12,spaceBefore=10)
B=ParagraphStyle('B',parent=ss['BodyText'],fontSize=10.5,leading=15)
P=lambda t,s=B:Paragraph(t,s); L=lambda items:[P('-&nbsp;&nbsp;'+i) for i in items]
s=[P('Kickvale — Betting Website: What We Need',H1), P('9 December 2026 · Adaeze Okonkwo'), Spacer(1,8),
 P('About us',H2),
 P('Kickvale is a sports betting company in Lagos. We are licensed. Right now most of our customers bet in our shops through our agents, '
   'and we also have a small website that another company runs for us. It is slow, it goes down when big matches are on, and we cannot change anything on it ourselves. '
   'We want our own website that we control, that works well on a phone, and that our staff can manage.'),
 P('What we want',H2),
 P('Basically three things:'),
 *L(['A website people can visit to see who we are, our promotions and how to bet with us.',
     'A place where customers open an account, put money in, bet on football matches, and take their winnings out to their bank.',
     'A side for our staff, so we can see all the bets, approve payouts, help customers and see how much money is coming in and going out.']),
 P('What customers should be able to do',H2),
 *L(['Open an account quickly with their phone number. We must check they are over 18 and they are who they say they are before they can take money out.',
     'Put money in with their bank card, by bank transfer or by dialling a code on their phone.',
     'See today’s matches and the odds, and bet on one match or join many matches together in one ticket.',
     'Bet while a match is going on, not only before it starts.',
     'Share their ticket with friends on WhatsApp.',
     'Take their money out of a bet early if they want (cash out).',
     'Withdraw their winnings to their own bank account.',
     'See all their bets and money history.',
     'Set limits on how much they spend, or block themselves for a while if they feel they are betting too much. The law asks us to offer this.']),
 P('What our staff should be able to do',H2),
 *L(['See every match, the odds and how much we stand to lose on each one, and stop betting on a match if something looks wrong.',
     'Settle bets when matches end. This should happen by itself from the results, but our senior staff should be able to correct it, with a second person agreeing.',
     'Check and approve withdrawals. Big withdrawals need a manager.',
     'Help customers who call or message us, without being able to touch their money.',
     'See daily reports: money in, money out, how much was bet, how much we won, and how many customers are active.',
     'Our compliance staff need to see who has been checked, who has blocked themselves, and anything that looks like fraud.',
     'Every action staff take should be recorded so we can see who did what.']),
 P('Other things to know',H2),
 *L(['Most of our customers use cheap phones and slow internet, so it must be fast and simple.',
     'Saturdays and Champions League nights are very busy. It must not go down then.',
     'We will give you our logo and colours.',
     'We already have accounts with a company that gives us the odds and results, and with a payment company. You will need to connect to them.',
     'We must follow the rules of our gaming licence and the Nigerian data protection law. We will give you what the regulator asks us to report.',
     'We do not need a phone app for now, but we may want one later.',
     'We do not need casino games or virtual games for now.']),
 P('When and how much',H2),
 P('We would like the first version ready before the new football season next year: accounts, putting money in and taking it out, football betting before and during matches, '
   'cash out, and the main staff screens. Basketball and tennis can come after. Please tell us how long it will take and how much it will cost.'),
 Spacer(1,14), P('Adaeze Okonkwo<br/>Head of Product, Kickvale Gaming Ltd')]
SimpleDocTemplate(sys.argv[1],pagesize=A4,title='Kickvale — Betting Website: What We Need',author='Kickvale Gaming Ltd',leftMargin=20*mm,rightMargin=20*mm).build(s)
