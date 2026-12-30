from django.urls import path
from wagtail import hooks

from .views import RedirectCreateView, RedirectEditView, RedirectIndexView


# Wagtail reverses its wagtailredirects names to these same URLs. The negative order
# puts them ahead of its own patterns, so ours are the ones that resolve.
@hooks.register('register_admin_urls', order=-1)
def register_redirect_urls():
    return [
        path('redirects/', RedirectIndexView.as_view()),
        path('redirects/results/', RedirectIndexView.as_view(results_only=True)),
        path('redirects/add/', RedirectCreateView.as_view()),
        path('redirects/<int:redirect_id>/', RedirectEditView.as_view()),
    ]
