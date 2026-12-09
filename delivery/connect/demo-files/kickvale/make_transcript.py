import sys
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
ss=getSampleStyleSheet(); B=ParagraphStyle('B',parent=ss['BodyText'],fontSize=10,leading=14,spaceAfter=4)
H=ParagraphStyle('H',parent=ss['Title'],fontSize=16,alignment=0)
C, A = 'Camala Chelsea (PSL)', 'Adaeze Okonkwo (Kickvale)'
lines = [
 ('00:00', C, "Good morning, Adaeze. Thanks for making time. The plan today is to walk through the signed scope, agree how we work week to week, and pick up anything open."),
 ('00:12', A, "Morning. Yes, happy to. We're keen to get moving before the new season."),
 ('00:20', C, "So, scope as signed: the public website, the customer app with sign-up, identity checks, wallet, sportsbook, bet slip and cash out, the back office, and the integrations. Football first, basketball and tennis after the first release. Does that still match what you expect?"),
 ('00:41', A, "It does. One thing though. Our marketing team keeps asking about virtual football. Customers bet on it between real matches. Can we add it?"),
 ('00:55', C, "Virtual football isn't in the signed scope, so I don't want to promise it here. I'll log it as a change request today, our teams will assess the impact on cost and timeline, and you'll get a decision."),
 ('01:12', A, "That's fair. Let's do it that way."),
 ('01:18', C, "So the decision for now: we start from the signed SOW, and virtual football waits for the change decision. Agreed?"),
 ('01:25', A, "Agreed."),
 ('01:30', C, "To build the integrations we need sandbox access to your odds feed provider and your payment provider, and the regulator's reporting template. Could you send those?"),
 ('01:44', A, "Yes. I'll get the sandbox accounts and the reporting template over to you by the sixteenth."),
 ('01:52', C, "Perfect. From our side, I'll share the delivery plan and milestone dates by Saturday the twelfth."),
 ('02:03', A, "And reporting? How will we know where things are?"),
 ('02:08', C, "A weekly status report every Friday by email, to you. The first one goes out this Friday, the eleventh."),
 ('02:16', A, "Great. Send it to me and I'll forward it internally."),
 ('02:21', C, "Last thing: shall we keep this slot weekly? Same time next Wednesday, the sixteenth?"),
 ('02:27', A, "Ten o'clock on the sixteenth works."),
 ('02:31', C, "Lovely. Thanks, Adaeze. Talk next week."),
]
s=[Paragraph('Kickvale Sports Betting Platform — kick-off call transcript',H),
   Paragraph('9 December 2026, 10:00 (video call). Participants: Camala Chelsea, Project Manager, PSL Product Studio; Adaeze Okonkwo, Head of Product, Kickvale Gaming Ltd.',B),Spacer(1,8)]
s+= [Paragraph(f'<font color="#777777">[{t}]</font> <b>{who}:</b> {txt}',B) for t,who,txt in lines]
SimpleDocTemplate(sys.argv[1],pagesize=A4,title='Kickvale kick-off call transcript',leftMargin=18*mm,rightMargin=18*mm).build(s)
