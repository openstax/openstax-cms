from django.urls import path
from wagtail import hooks

from .views import RedirectIndexView


# Wagtail reverses wagtailredirects:index to these same URLs. The negative order
# puts them ahead of its own patterns, so ours are the ones that resolve.
@hooks.register('register_admin_urls', order=-1)
def register_redirect_list_urls():
    return [
        path('redirects/', RedirectIndexView.as_view()),
        path('redirects/results/', RedirectIndexView.as_view(results_only=True)),
    ]
