from django import template
from django.conf import settings

register = template.Library()


@register.simple_tag
def sso_login_enabled():
    return settings.ACCOUNTS_SSO_LOGIN


@register.simple_tag
def sso_help_url():
    return settings.ACCOUNTS_SSO_HELP_URL
