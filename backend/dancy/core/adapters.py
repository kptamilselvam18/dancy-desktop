"""allauth adapters: make Google sign-up a one-click experience.

A Google account gives us a verified email but no username, and the project
signs users up with a username. Fill one in from the email (deduplicated) so
allauth's SOCIALACCOUNT_AUTO_SIGNUP can finish without an extra form.
"""
import re

from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib.auth import get_user_model


def _unique_username(base):
    User = get_user_model()
    base = re.sub(r'[^\w.@+-]', '', (base or '').strip()) or 'investor'
    base = base[:140]
    candidate, n = base, 1
    while User.objects.filter(username__iexact=candidate).exists():
        n += 1
        candidate = f'{base}{n}'
    return candidate


class AccountAdapter(DefaultAccountAdapter):
    """Email-first local accounts keep working unchanged."""

    def populate_username(self, request, user):
        if not user.username:
            email = getattr(user, 'email', '') or ''
            user.username = _unique_username(email.split('@')[0])
        return user.username


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    def populate_user(self, request, sociallogin, data):
        user = super().populate_user(request, sociallogin, data)
        if not user.username:
            email = data.get('email') or ''
            user.username = _unique_username(email.split('@')[0] or 'investor')
        user.is_active = True
        return user

    def is_auto_signup_allowed(self, request, sociallogin):
        # Username and email are both derived from Google, so no form needed.
        return True
