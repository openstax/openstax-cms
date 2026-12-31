from django.db import transaction
from wagtail.models import Page


class MoveError(Exception):
    pass


def address(page):
    url_parts = page.specific.get_url_parts()
    return url_parts and url_parts[2]


def addresses(page):
    """Each page's site and path, so a move to another site counts as a change."""
    return {p.pk: ''.join((p.get_url_parts() or ('', '', ''))[1:])
            for p in page.get_descendants(inclusive=True).specific()}


def restrictions(page):
    """The view restrictions on a page, including ones it inherits from the pages above it."""
    return set(page.get_view_restrictions().values_list('pk', flat=True))


@transaction.atomic
def move_keeping_addresses(page, parent):
    """Move a page to the end of a parent, or raise MoveError if that would change any address
    or who can view the page.

    Each move changes tree paths, so both pages are read again first.
    """
    page = Page.objects.get(pk=page.pk)
    before = addresses(page)
    restricted_by = restrictions(page)
    page.move(Page.objects.get(pk=parent.pk), pos='last-child')
    page = Page.objects.get(pk=page.pk)
    if restrictions(page) != restricted_by:
        raise MoveError(f'moving "{page.title}" would change who can view it')
    after = addresses(page)
    for pk, old in before.items():
        if after[pk] != old:
            raise MoveError(f'"{page.title}" would change the address {old} to {after[pk]}')
