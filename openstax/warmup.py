from django.template.loader import get_template
from django.urls import get_resolver, reverse
from wagtail import hooks

ADMIN_TEMPLATES = (
    'wagtailadmin/generic/index.html',
    'wagtailadmin/pages/edit.html',
)


def warm_up():
    """Load what Django and Wagtail otherwise load on a process's first request.

    uWSGI imports the app once and then forks its workers, so this must not touch
    the database: the workers would share the open connection.
    """
    hooks.search_for_hooks()
    get_resolver().url_patterns
    reverse('wagtailadmin_home')
    for name in ADMIN_TEMPLATES:
        get_template(name)
