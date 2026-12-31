import os

from django.contrib.staticfiles import finders
from django.shortcuts import redirect
from django.templatetags.static import static
from django.urls import path, reverse
from django.utils.html import format_html
from wagtail import hooks
from wagtail.admin import messages, widgets as wagtailadmin_widgets
from wagtail.models import Page
from wagtail.snippets.models import register_snippet
from wagtail.snippets.views.snippets import SnippetViewSet

from pages.merge_tags import FLEX_PAGE_TAGS, FORM_HEADING_TAGS, unusable_tags
from pages.models import FlexPage, Folder, FormHeadings, PersonTag
from pages.views_promote import promote_to_home_view


def _versioned(path):
    """Return the static URL with an mtime cache-buster so admin asset edits
    are picked up without a manual hard refresh (the admin caches these URLs).
    Falls back to the plain URL if the file can't be located, so a lookup
    problem can never break the editor."""
    url = static(path)
    try:
        abs_path = finders.find(path)
        if abs_path and os.path.exists(abs_path):
            url = '{}?v={}'.format(url, int(os.path.getmtime(abs_path)))
    except (OSError, TypeError, ValueError):
        # Any static lookup/mtime issue should not break the editor; use plain URL.
        return url
    return url


@hooks.register('insert_editor_js')
def conditional_school_field_js():
    """Inject JavaScript to conditionally show school field only for landing pages"""
    return format_html(
        '<script src="{}"></script>',
        _versioned('pages/conditional-school-field.js'),
    )


# The brand-swatch picker's CSS/JS now ship via OpenStaxColorInputWidget.media
# (pages/custom_blocks.py) — the idiomatic Wagtail mechanism, loaded only when a
# colour field is on the page. Note: insert_editor_css is NOT rendered in
# Wagtail, so widget Media (not that hook) is the correct home for this.


class PersonTagViewSet(SnippetViewSet):
    model = PersonTag
    icon = "tag"
    menu_label = "Person Tags"


register_snippet(PersonTagViewSet)


@hooks.register('insert_editor_js')
def merge_tags_js():
    return format_html('<script src="{}"></script>', _versioned('pages/js/merge_tags.js'))


@hooks.register('after_create_page')
@hooks.register('after_edit_page')
def warn_about_merge_tags(request, page):
    if isinstance(page, FlexPage):
        value, tags = page.body.get_prep_value(), FLEX_PAGE_TAGS
    elif isinstance(page, FormHeadings):
        value, tags = [
            page.adoption_intro_heading, page.adoption_intro_description,
            page.adoption_logged_in_intro_heading, page.adoption_logged_in_intro_description,
            page.interest_intro_heading, page.interest_intro_description,
        ], FORM_HEADING_TAGS
    else:
        return
    unusable = unusable_tags(value, tags)
    if request.method == 'POST' and unusable:
        messages.warning(request, 'The site can\'t fill in {}. The tags it knows here are {}. Formatting that '
                                  'covers only part of a tag also breaks it.'.format(
                                      ', '.join(unusable),
                                      ', '.join('{{%s}}' % tag['name'] for tag in tags)))


@hooks.register('register_admin_urls')
def register_promote_to_home_url():
    return [
        path('promote-to-home/<int:page_id>/', promote_to_home_view, name='promote_to_home'),
    ]


def _is_flex_page(page):
    # specific_class (content-type lookup) instead of .specific (extra query per row) —
    # these hooks run once per listing row, so avoid fetching the full instance.
    return page.specific_class is FlexPage


@hooks.register('register_page_listing_more_buttons')
def promote_to_home_listing_button(page, user, next_url=None):
    if _is_flex_page(page):
        yield wagtailadmin_widgets.Button(
            'Promote to home page',
            reverse('promote_to_home', args=[page.id]),
            icon_name='upload',
            priority=70,
        )


@hooks.register('register_page_header_buttons')
def promote_to_home_header_button(page, user, view_name, next_url=None):
    if _is_flex_page(page):
        yield wagtailadmin_widgets.Button(
            'Promote to home page',
            reverse('promote_to_home', args=[page.id]),
            icon_name='upload',
            priority=80,
        )


@hooks.register('construct_page_action_menu')
def folders_cannot_be_published(menu_items, request, context):
    if context['view'] == 'create':
        is_folder = request.resolver_match.kwargs.get('content_type_model_name') == 'folder'
    else:
        is_folder = context['page'].specific_class is Folder
    if is_folder:
        menu_items[:] = [item for item in menu_items if item.name not in ('action-publish', 'action-submit')]


def _refuse_to_delete_full_folders(request, pages):
    for page in pages:
        if page.specific_class is Folder and page.get_children().exists():
            messages.error(request, 'The folder "{}" still has pages in it, and deleting it would delete them '
                                    'too. Move or delete those pages first.'.format(page.title))
            return redirect('wagtailadmin_explore', page.pk)
    return None


@hooks.register('before_delete_page')
def keep_folders_with_pages(request, page):
    return _refuse_to_delete_full_folders(request, [page])


@hooks.register('before_bulk_action')
def keep_folders_with_pages_in_bulk(request, action_type, objects, action):
    if action_type == 'delete' and action.model is Page:
        return _refuse_to_delete_full_folders(request, objects)
    return None
