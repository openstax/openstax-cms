from django.urls import path
from wagtail import hooks
from wagtail.contrib.redirects import utils

from .import_storage import ConfirmFormStorage
from .views import RedirectCreateView, RedirectEditView, RedirectIndexView

# WAGTAIL_REDIRECTS_FILE_STORAGE only accepts 'tmp_file' or 'cache', and neither is
# shared between our workers. This replaces what 'cache' stands for.
utils.RedirectsCacheStorage = ConfirmFormStorage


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
