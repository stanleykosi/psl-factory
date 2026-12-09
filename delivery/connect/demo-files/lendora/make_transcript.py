import sys
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
ss=getSampleStyleSheet(); B=ParagraphStyle('B',parent=ss['BodyText'],fontSize=10,leading=14,spaceAfter=4)
H=ParagraphStyle('H',parent=ss['Title'],fontSize=16,alignment=0)
C, O = 'Camala Chelsea (PSL)', 'Ojowa Odunayo (Lendora)'
lines = [
 ('00:00', C, "Morning, Ojowa. Quick check-in on the first week. Three things: the SMS reminders, the bank alert feed, and the plan."),
 ('00:09', O, "Morning. Go ahead."),
 ('00:13', C, "On the SMS reminders, CR-001. Our team has assessed it: about two weeks of work and it moves the pilot by one week. You'll get the written impact to decide on."),
 ('00:29', O, "Send it over. I'll take it to our board on Monday the fourteenth and come back to you that day."),
 ('00:38', C, "Thank you. On the bank alert feed for repayment matching, we still don't have the sandbox from your bank."),
 ('00:47', O, "That's on me. I'll chase the bank and get you the sandbox details by Friday the eighteenth."),
 ('00:56', C, "Great. And the delivery plan with milestone dates goes to you on Saturday the twelfth as agreed."),
 ('01:04', O, "Fine. One decision from our side: we want the staff back office before the borrower app, so our credit team can test early."),
 ('01:15', C, "That works inside the signed scope; it only changes the order. So we agree: back office first, borrower app second."),
 ('01:23', O, "Agreed."),
 ('01:26', C, "I'll update the plan to show that order before I send it on the twelfth."),
 ('01:32', O, "Perfect. Same time next week?"),
 ('01:35', C, "Wednesday the sixteenth at ten. Thanks, Ojowa."),
]
s=[Paragraph('DEMO DOCUMENT - made for the PSL Factory walkthrough, not a real meeting record',B),
   Paragraph('Lendora loan management platform — weekly check-in call transcript',H),
   Paragraph('10 December 2026, 10:00 (video call). Participants: Camala Chelsea, Project Manager, PSL Product Studio; Ojowa Odunayo, client contact, Lendora. Demo values.',B),Spacer(1,8)]
s+= [Paragraph(f'<font color="#777777">[{t}]</font> <b>{who}:</b> {txt}',B) for t,who,txt in lines]
SimpleDocTemplate(sys.argv[1],pagesize=A4,title='Lendora weekly check-in transcript (demo)',leftMargin=18*mm,rightMargin=18*mm).build(s)
