from wagtail.models import Locale, Page, Site


class FlatAddressMixin:
    """For page types the website serves at /<slug>, wherever the page is in the tree.

    Mix in before wagtail.models.Page.
    """

    def get_url_parts(self, *args, **kwargs):
        url_parts = super().get_url_parts(*args, **kwargs)
        if url_parts is None:
            return None
        site_id, site_root_url, _ = url_parts
        return site_id, site_root_url, f'/{self.slug}/'


def page_below_a_section(route, site=None):
    """The live, public page whose address is /<route> though it sits deeper in the tree.

    Wagtail finds pages by their place in the tree, so it would 404.
    Pages directly under the home page are left to Wagtail. Searches the default site
    unless given another.
    """
    site = site or Site.objects.filter(is_default_site=True).select_related('root_page').first()
    if not site or not route or '/' in route:
        return None
    pages = Page.objects.live().public().filter(
        slug=route, locale=Locale.get_default(), depth__gt=site.root_page.depth + 1,
    ).descendant_of(site.root_page)
    for page in pages.specific():
        url_parts = page.get_url_parts()
        if url_parts and url_parts[2].rstrip('/') == f'/{route}':
            return page
    return None
