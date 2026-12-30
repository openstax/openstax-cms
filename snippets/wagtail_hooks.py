"""Admin-menu organization for snippets.

Historically every snippet was registered with a bare ``register_snippet(Model)``
call in ``models.py``. That left 17 unrelated snippets in one flat, alphabetised
"Snippets" list, which is hard to navigate. Here we register each snippet through
a thin ``SnippetViewSet`` and bundle related ones into ``SnippetViewSetGroup``s so
the sidebar reads by topic (Subjects, Resources, Blog, Webinar Content, Reusable
Content). Models are unchanged — this is purely admin/menu wiring, no migrations.
"""
from django.shortcuts import redirect
from django.urls import reverse
from wagtail import hooks
from wagtail.admin import messages
from wagtail.admin.viewsets.pages import PageListingViewSet
from wagtail.snippets.models import register_snippet
from wagtail.snippets.views.snippets import SnippetViewSet, SnippetViewSetGroup

from news.models import NewsArticle
from webinars.wagtail_hooks import WebinarViewSet
from snippets.models import (
    Subject,
    K12Subject,
    SubjectCategory,
    FacultyResource,
    StudentResource,
    BlogCollection,
    BlogContentType,
    NewsSource,
    WebinarCollection,
    NoWebinarMessage,
    SharedContent,
    PromoteSnippet,
    AmazonBookBlurb,
    ContentWarning,
    RequireLoginMessage,
    Role,
    ErrataContent,
)


# --- Subjects --------------------------------------------------------------
class SubjectViewSet(SnippetViewSet):
    model = Subject
    icon = "tag"
    menu_label = "Subjects (HE)"
    list_display = ("name", "subject_color")


class K12SubjectViewSet(SnippetViewSet):
    model = K12Subject
    icon = "tag"
    menu_label = "K12 Subjects"
    list_display = ("name", "subject_category", "subject_color")
    list_filter = ("subject_category",)


@hooks.register("before_delete_snippet")
def block_delete_of_k12_subject_in_use(request, instances):
    in_use = {}
    for subject in instances:
        if isinstance(subject, K12Subject):
            titles = [page.title for page in subject.subject_pages.all()]
            titles += [f"{page.get_admin_display_title()} (draft)" for page in subject.draft_only_pages()]
            if titles:
                in_use[subject] = ", ".join(titles)
    if not in_use:
        return None
    for subject, titles in in_use.items():
        messages.error(
            request,
            f"{subject.name} can't be deleted because these K12 pages use it: {titles}. "
            "Pick a different subject on those pages first.",
        )
    return redirect(reverse(K12Subject.snippet_viewset.get_url_name("list")))


class SubjectCategoryViewSet(SnippetViewSet):
    model = SubjectCategory
    icon = "tag"
    menu_label = "Subject Categories"
    list_display = ("subject", "subject_category")


class SubjectsGroup(SnippetViewSetGroup):
    menu_label = "Subjects"
    menu_icon = "tag"
    menu_order = 200
    items = (SubjectViewSet, K12SubjectViewSet, SubjectCategoryViewSet)


# --- Resources -------------------------------------------------------------
class FacultyResourceViewSet(SnippetViewSet):
    model = FacultyResource
    icon = "download"
    menu_label = "Faculty Resources"
    list_display = ("heading", "unlocked_resource", "resource_category")
    list_filter = ("unlocked_resource",)


class StudentResourceViewSet(SnippetViewSet):
    model = StudentResource
    icon = "download"
    menu_label = "Student Resources"
    list_display = ("heading", "unlocked_resource", "resource_category")
    list_filter = ("unlocked_resource",)


class ResourcesGroup(SnippetViewSetGroup):
    menu_label = "Resources"
    menu_icon = "download"
    menu_order = 210
    items = (FacultyResourceViewSet, StudentResourceViewSet)


# --- Blog ------------------------------------------------------------------
class BlogPostViewSet(PageListingViewSet):
    name = "blog_posts"
    model = NewsArticle
    icon = "edit"
    menu_label = "Blog Posts"
    menu_name = "blog-posts"


class BlogCollectionViewSet(SnippetViewSet):
    model = BlogCollection
    icon = "edit"
    menu_label = "Blog Collections"
    list_display = ("name",)


class BlogContentTypeViewSet(SnippetViewSet):
    model = BlogContentType
    icon = "edit"
    menu_label = "Blog Content Types"
    list_display = ("content_type",)


class NewsSourceViewSet(SnippetViewSet):
    model = NewsSource
    icon = "edit"
    menu_label = "News Sources"
    list_display = ("name",)


class BlogGroup(SnippetViewSetGroup):
    menu_label = "Blog"
    menu_icon = "edit"
    menu_order = 220
    items = (
        BlogPostViewSet,
        BlogCollectionViewSet,
        BlogContentTypeViewSet,
        NewsSourceViewSet,
    )


# --- Webinars ---------------------------------------------------------------
class WebinarCollectionViewSet(SnippetViewSet):
    model = WebinarCollection
    icon = "media"
    menu_label = "Webinar Collections"
    list_display = ("name",)


class NoWebinarMessageViewSet(SnippetViewSet):
    model = NoWebinarMessage
    icon = "media"
    menu_label = "\"No Webinar\" Message"


class WebinarGroup(SnippetViewSetGroup):
    menu_label = "Webinars"
    menu_icon = "media"
    menu_order = 235
    items = (WebinarViewSet, WebinarCollectionViewSet, NoWebinarMessageViewSet)


# --- Reusable site content -------------------------------------------------
class SharedContentViewSet(SnippetViewSet):
    model = SharedContent
    icon = "snippet"
    menu_label = "Shared Content"
    list_display = ("title", "heading")


class PromoteSnippetViewSet(SnippetViewSet):
    model = PromoteSnippet
    icon = "snippet"
    menu_label = "Promotions"
    list_display = ("name",)


class AmazonBookBlurbViewSet(SnippetViewSet):
    model = AmazonBookBlurb
    icon = "snippet"
    menu_label = "Amazon Book Blurb"


class ContentWarningViewSet(SnippetViewSet):
    model = ContentWarning
    icon = "warning"
    menu_label = "Content Warning"


class RequireLoginMessageViewSet(SnippetViewSet):
    model = RequireLoginMessage
    icon = "lock"
    menu_label = "Require-Login Message"


class RoleViewSet(SnippetViewSet):
    model = Role
    icon = "user"
    menu_label = "Roles"
    list_display = ("display_name", "salesforce_name", "level")


class ErrataContentViewSet(SnippetViewSet):
    model = ErrataContent
    icon = "form"
    menu_label = "Errata Content"
    list_display = ("heading", "book_state")
    list_filter = ("book_state",)


class ReusableContentGroup(SnippetViewSetGroup):
    menu_label = "Reusable Content"
    menu_icon = "snippet"
    menu_order = 310
    items = (
        SharedContentViewSet,
        PromoteSnippetViewSet,
        AmazonBookBlurbViewSet,
        ContentWarningViewSet,
        RequireLoginMessageViewSet,
        RoleViewSet,
        ErrataContentViewSet,
    )


register_snippet(SubjectsGroup)
register_snippet(ResourcesGroup)
register_snippet(BlogGroup)
register_snippet(WebinarGroup)
register_snippet(ReusableContentGroup)


@hooks.register("construct_main_menu")
def hide_flat_snippets_menu(request, menu_items):
    # Every snippet now lives in a topical group above, so the catch-all flat
    # "Snippets" menu item just recreates the cluttered list we're replacing.
    # (Snippets remain accessible via their group and at /admin/snippets/.)
    menu_items[:] = [item for item in menu_items if item.name != "snippets"]
