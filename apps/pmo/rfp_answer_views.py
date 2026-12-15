from django import forms


class AnswerForm(forms.Form):
    suggestion = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    predecessor = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    verdict = forms.ChoiceField(choices=[('accept', 'Accept Tola’s answer'), ('edit', 'Edit and accept'),
                                       ('replace', 'Write my own')])
    answer = forms.CharField(required=False, label='Your answer', max_length=4000,
                             widget=forms.Textarea(attrs={'rows': 6}))
    disposition = forms.ChoiceField(label='Coverage', choices=[('addressed', 'Addressed'),
        ('clarification', 'Needs clarification'), ('out_of_scope', 'Outside scope')])
    note = forms.CharField(required=False, label='Internal reason', max_length=2000,
        help_text='This reason stays in the review history.', widget=forms.Textarea(attrs={'rows': 2}))

    def clean(self):
        values = super().clean()
        if values.get('verdict') in {'edit', 'replace'} and not values.get('answer'):
            self.add_error('answer', 'Write the answer to save for this requirement.')
        return values
