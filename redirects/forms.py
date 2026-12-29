import re

from django import forms
from django.db.models import Max, Q
from wagtail.contrib.redirects.forms import RedirectForm as WagtailRedirectForm
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Page, Site

from openstax.frontend_routes import FORM_PAGE_ROUTES, SLUG_MISMATCHES, STATIC_PAGES

SITE_TYPED_INTO_PATH = re.compile(r'^/?(www\.)?openstax\.org(?=/)', re.IGNORECASE)

# The website serves these addresses without a CMS page of the same slug
WEBSITE_ROUTES = {f'/{route}' for route in (*FORM_PAGE_ROUTES, *SLUG_MISMATCHES, *STATIC_PAGES)}


def live_page_at(path):
    """The live page visitors see at this path, if there is one.

    Many page types override get_url_parts, so the tree path can't be used.
    Their addresses end in the slug or part of it (/k12/algebra is k12-algebra),
    except for the section pages just below the home page.
    """
    home_depth = Site.objects.aggregate(depth=Max('root_page__depth'))['depth'] or 1
    candidates = Q(depth__lte=home_depth + 1)
    last_part = path.rsplit('/', 1)[-1]
    if last_part:
        candidates |= Q(slug__icontains=last_part)

    pages = Page.objects.live().filter(candidates, depth__gte=2)
    for page in pages.defer_streamfields().specific():
        url_parts = page.get_url_parts()
        if url_parts and Redirect.normalise_path(url_parts[2]) == path:
            return page
    return None


class RedirectForm(WagtailRedirectForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_path'].help_text = (
            'The old address, such as /old-page. For a short link, start with /l/ or /r/ '
            '(/l/new-link). Only short links have their clicks counted.'
        )

    def clean_old_path(self):
        path = Redirect.normalise_path(
            SITE_TYPED_INTO_PATH.sub('', self.cleaned_data['old_path'].strip())
        )
        # A redirect is only followed when there is nothing at the address,
        # with or without a query string
        address = path.split('?')[0]
        page = live_page_at(address)
        if page:
            raise forms.ValidationError(
                f'The page "{page.title}" is live at this address, so visitors would see it '
                'and never be redirected. Unpublish the page or change its slug first.'
            )
        if address in WEBSITE_ROUTES:
            raise forms.ValidationError(
                'The website already has a page at this address, so visitors would never be '
                'redirected.'
            )
        return path

    def clean(self):
        super().clean()
        if not self.errors and not (
            self.cleaned_data.get('redirect_page') or self.cleaned_data.get('redirect_link')
        ):
            raise forms.ValidationError('Choose a page or enter a URL to redirect to.')
