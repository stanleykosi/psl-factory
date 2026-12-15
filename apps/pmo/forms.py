from django import forms

from .clocks import aware


class OffsetTimestamp(forms.CharField):
    def clean(self, value):
        value = super().clean(value)
        return aware(value) if value else None
