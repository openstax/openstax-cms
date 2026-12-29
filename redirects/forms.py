import re

from django import forms
from django.db.models import Max, Q
from wagtail.contrib.redirects.forms import RedirectForm as WagtailRedirectForm
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Page, Site

from openstax.frontend_routes import SLUG_MISMATCHES
from pages.models import FlexPage

SITE_TYPED_INTO_PATH = re.compile(r'^/?(www\.)?openstax\.org(?=/)', re.IGNORECASE)

# Addresses os-webview answers without a CMS page of that name, from its
# page-routes.tsx. Nothing links the two repos, so keep them in sync by hand.
#
# These answer everything below them too
WEBSITE_SECTIONS = {
    'adopters', 'adoption', 'campaign', 'confirmation', 'errata', 'general', 'home',
    'institutional-partnership-application', 'interest', 'renewal-form', 'separatemap',
}
WEBSITE_PAGES = {
    'accessibility-statement', 'careers', 'license', 'privacy', 'privacy-policy', 'tos',
    *SLUG_MISMATCHES,
}


def is_website_route(path):
    first, *rest = path.strip('/').split('/')
    if first in WEBSITE_SECTIONS or (first in WEBSITE_PAGES and not rest):
        return True
    if first == 'blog':
        # Below the blog, only a missing post looks for a redirect
        return len(rest) != 1 or rest == ['latest']
    if first == 'details':
        return len(rest) != 2 or rest[0] != 'books'
    # /books/x goes to /details/books/x
    return first in ('books', 'textbooks') and bool(rest)


def live_pages(site):
    pages = Page.objects.live().filter(depth__gte=2).defer_streamfields()
    return pages.descendant_of(site.root_page, inclusive=True) if site else pages


def live_page_at(path, site=None):
    """The live page with this address, on the given site or on any site.

    Many page types override get_url_parts, so the tree path can't be used.
    Their addresses end in the slug or part of it (/k12/algebra is k12-algebra),
    except for the section pages just below the home page.
    """
    home_depth = Site.objects.aggregate(depth=Max('root_page__depth'))['depth'] or 1
    candidates = Q(depth__lte=home_depth + 1)
    last_part = path.rsplit('/', 1)[-1]
    if last_part:
        candidates |= Q(slug__icontains=last_part)

    for page in live_pages(site).filter(candidates).specific():
        url_parts = page.get_url_parts()
        if url_parts and Redirect.normalise_path(url_parts[2]) == path:
            return page
    return None


def live_page_answering(path, site=None):
    """The live page os-webview shows at this path, if there is one.

    It picks the page by the first part of the path and shows it for everything
    below, except that /k12/x is the page k12-x. It also shows any flex page, or
    page with a body field, at its plain slug, wherever it is in the tree.
    """
    page = live_page_at(path, site)
    first, *rest = path.strip('/').split('/')
    if page or not first or (first in ('k12', 'blog', 'details') and rest):
        return page

    slug = SLUG_MISMATCHES.get(first, first)
    for page in live_pages(site).filter(slug=slug).specific():
        if isinstance(page, FlexPage) or hasattr(page, 'body'):
            return page
    return live_page_at(f'/{first}', site) if rest else None


class RedirectForm(WagtailRedirectForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_path'].help_text = (
            'The old address, such as /old-page. For a short link, start with /l/ or /r/ '
            '(/l/new-link). Only short links have their clicks counted.'
        )

    def clean_old_path(self):
        return Redirect.normalise_path(
            SITE_TYPED_INTO_PATH.sub('', self.cleaned_data['old_path'].strip())
        )

    def clean(self):
        super().clean()
        old_path = self.cleaned_data.get('old_path')
        if old_path and 'site' in self.cleaned_data:
            self.check_nothing_is_at(old_path.split('?')[0], self.cleaned_data['site'])
        if not self.errors and not (
            self.cleaned_data.get('redirect_page') or self.cleaned_data.get('redirect_link')
        ):
            raise forms.ValidationError('Choose a page or enter a URL to redirect to.')

    def check_nothing_is_at(self, path, site):
        """A redirect is only followed when there is nothing at its address."""
        page = live_page_answering(path, site)
        if page:
            self.add_error('old_path', (
                f'Visitors to this address see the live page "{page.title}", so they would '
                'never be redirected. Unpublish that page or change its slug first.'
            ))
        elif is_website_route(path):
            self.add_error('old_path', (
                'The website already has a page at this address, so visitors would never be '
                'redirected.'
            ))
