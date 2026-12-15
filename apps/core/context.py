"""Template helpers for the independent recovery application."""

from django import template

register = template.Library()


def recovery_templates(directory):
    """Use only the explicitly supplied recovery directory and form helpers."""
    return [{
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [directory],
        'APP_DIRS': False,
        'OPTIONS': {
            'context_processors': [
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
            'libraries': {'recovery_forms': __name__},
        },
    }]


@register.filter
def recovery_fields(form, action):
    """Separate label targets across commands without prefixing POST field names."""
    form.auto_id = f'recovery-{action}-%s'
    return form.as_p()
