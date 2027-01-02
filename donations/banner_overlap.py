import re

from django.db.models import Q
from django.utils import timezone


def _matches(pattern, address):
    # The same test as os-webview's `bannerMatchesPath`. With `a|b`, the ^ binds only to
    # the first choice and the $ only to the last, so re.fullmatch would differ.
    try:
        return re.search(f'^{pattern}$', address) is not None
    except re.error:
        return False


def _addresses(pattern):
    """The pattern's choices read as plain addresses. Some may not be real ones."""
    return [
        re.sub(r'\\(\W)', r'\1', choice.removeprefix('^').removesuffix('$'))
        for choice in pattern.split('|')
    ]


def _share_a_page(banner, other):
    if banner.context_filter != 'url_pattern':
        return True
    first, second = banner.url_pattern, other.url_pattern
    if not first or not second:
        return False
    return first == second or any(
        _matches(first, address) and _matches(second, address)
        for address in _addresses(first) + _addresses(second)
    )


def ab_test_rivals(banner):
    """Banners the site picks between at random with this one.

    Follows `useFilteredBanners` in os-webview's layouts/default/shared.tsx. Two wildcard
    patterns that overlap only in part are missed.
    """
    now = timezone.now()
    if not banner.is_active or (banner.end_date and banner.end_date < now):
        return []

    others = type(banner).objects.exclude(pk=banner.pk).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=max(now, banner.start_date or now)),
        is_active=True,
        context_filter=banner.context_filter,
        audience=banner.audience,
    )
    if banner.end_date:
        others = others.filter(Q(start_date__isnull=True) | Q(start_date__lte=banner.end_date))
    return [other for other in others.order_by('name') if _share_a_page(banner, other)]
