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
