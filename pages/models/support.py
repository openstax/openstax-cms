from django.db import models
from django.forms.utils import ErrorList
from wagtail import blocks
from wagtail.admin.panels import FieldPanel, HelpPanel, MultiFieldPanel, PageChooserPanel, TitleFieldPanel
from wagtail.admin.widgets.slug import SlugInput
from wagtail.fields import RichTextField, StreamField
from wagtail.models import Page, Site
from rest_framework import serializers
from wagtail.api import APIField
from wagtail.blocks.struct_block import StructBlockValidationError

from openstax.api_fields import ExpandedRichTextField
from openstax.frontend_routes import NEXT_PAGE_TYPES, slug_osweb_loads
from openstax.preview import FrontendPreviewMixin
from pages.addresses import FlatAddressMixin


from pages.merge_tags import FORM_HEADING_TAGS, panel_attrs
from pages.custom_blocks import FAQBlock, \
    BookProviderBlock
from pages.audiences import ACCOUNT_AUDIENCE_CHOICES, LEVEL_CHOICES
from pages.shared_blocks import ASSIGNABLE_BOOK_CONDITION, RenderingConditionBlock




class ContactUs(FrontendPreviewMixin, FlatAddressMixin, Page):
    tagline = models.CharField(max_length=255)
    mailing_header = models.CharField(max_length=255)
    mailing_address = RichTextField()
    customer_service = RichTextField()
    promote_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    content_panels = [
        TitleFieldPanel('title', classname="full title"),
        FieldPanel('tagline'),
        FieldPanel('mailing_header'),
        FieldPanel('mailing_address'),
        FieldPanel('customer_service'),
    ]

    promote_panels = [
        FieldPanel('slug', widget=SlugInput),
        FieldPanel('seo_title'),
        FieldPanel('search_description'),
        FieldPanel('promote_image')

    ]

    api_fields = [
        APIField('title'),
        APIField('tagline'),
        APIField('mailing_header'),
        APIField('mailing_address', serializer=ExpandedRichTextField()),
        APIField('customer_service', serializer=ExpandedRichTextField()),
        APIField('slug'),
        APIField('seo_title'),
        APIField('search_description'),
        APIField('promote_image')
    ]

    template = 'page.html'

    parent_page_types = ['pages.RootPage', 'pages.Folder']
    max_count = 1


class FAQ(FrontendPreviewMixin, FlatAddressMixin, Page):
    intro_heading = models.CharField(max_length=255)
    intro_description = RichTextField()
    promote_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    questions = StreamField([
        ('question', FAQBlock()),
    ], use_json_field=True)

    api_fields = [
        APIField('intro_heading'),
        APIField('intro_description', serializer=ExpandedRichTextField()),
        APIField('questions'),
        APIField('seo_title'),
        APIField('search_description'),
        APIField('promote_image')
    ]

    content_panels = [
        TitleFieldPanel('title', classname="full title"),
        FieldPanel('intro_heading'),
        FieldPanel('intro_description'),
        FieldPanel('questions'),
    ]

    promote_panels = [
        FieldPanel('slug', widget=SlugInput),
        FieldPanel('seo_title'),
        FieldPanel('search_description'),
        FieldPanel('promote_image')
    ]

    template = 'page.html'

    parent_page_types = ['pages.RootPage', 'pages.Folder']


class ErrataList(FrontendPreviewMixin, FlatAddressMixin, Page):
    correction_schedule = RichTextField()
    deprecated_errata_message = RichTextField(
        help_text="Errata message for deprecated books, controlled via the book state field.")
    new_edition_errata_message = RichTextField(
        help_text="Errata message for books with new editions, controlled via the book state field.")
    about_header = models.CharField(max_length=255, help_text="About our correction schedule")
    about_text = RichTextField(help_text="Errata received from March through...\" the stuff that will show on the page")
    about_popup = RichTextField(help_text="Instructor and student resources...\" the stuff that will be in the popup")

    promote_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    api_fields = [
        APIField('correction_schedule', serializer=ExpandedRichTextField()),
        APIField('deprecated_errata_message', serializer=ExpandedRichTextField()),
        APIField('new_edition_errata_message', serializer=ExpandedRichTextField()),
        APIField('seo_title'),
        APIField('search_description'),
        APIField('promote_image'),
        APIField('about_header'),
        APIField('about_text', serializer=ExpandedRichTextField()),
        APIField('about_popup', serializer=ExpandedRichTextField())
    ]

    content_panels = [
        TitleFieldPanel('title', classname="full title"),
        FieldPanel('correction_schedule'),
        FieldPanel('deprecated_errata_message'),
        FieldPanel('new_edition_errata_message'),
        FieldPanel('about_header'),
        FieldPanel('about_text'),
        FieldPanel('about_popup')
    ]

    promote_panels = [
        FieldPanel('slug', widget=SlugInput),
        FieldPanel('seo_title'),
        FieldPanel('search_description'),
        FieldPanel('promote_image')
    ]

    template = 'page.html'
    parent_page_types = ['pages.RootPage', 'pages.Folder']
    max_count = 1

    def get_sitemap_urls(self, request=None):
        return []


class PrintOrder(FrontendPreviewMixin, FlatAddressMixin, Page):
    intro_heading = models.CharField(max_length=255)
    intro_description = models.TextField()
    featured_provider_intro_blurb = models.TextField()
    featured_providers = StreamField([
        ('provider', BookProviderBlock(icon='document')),
    ], null=True, use_json_field=True)
    other_providers_intro_blurb = models.TextField()
    providers = StreamField([
        ('provider', BookProviderBlock(icon='document')),
    ], use_json_field=True)

    promote_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    api_fields = [
        APIField('title'),
        APIField('intro_heading'),
        APIField('intro_description'),
        APIField('featured_provider_intro_blurb'),
        APIField('featured_providers'),
        APIField('other_providers_intro_blurb'),
        APIField('providers'),
        APIField('slug'),
        APIField('seo_title'),
        APIField('search_description'),
        APIField('promote_image')
    ]

    content_panels = [
        TitleFieldPanel('title', classname='full title'),
        FieldPanel('intro_heading'),
        FieldPanel('intro_description'),
        FieldPanel('featured_provider_intro_blurb'),
        FieldPanel('featured_providers'),
        FieldPanel('other_providers_intro_blurb'),
        FieldPanel('providers'),
    ]

    promote_panels = [
        FieldPanel('slug', widget=SlugInput),
        FieldPanel('seo_title'),
        FieldPanel('search_description'),
        FieldPanel('promote_image')
    ]

    template = 'page.html'

    parent_page_types = ['pages.RootPage', 'pages.Folder']
    max_count = 1


NEXT_PAGE_HELP = 'Where people go after they submit this form. Leave blank to send them to the partners page.'

AUDIENCE_SIZES_HELP = (
    '<p>Before you build a page or a rule for one group, check how many people are in it: '
    '<a href="https://us.posthog.com/project/105101/dashboard/2579524" target="_blank" rel="noopener">'
    'Form audience sizes in PostHog</a> (needs a PostHog login).</p>'
)

NEXT_PAGE_RULES_HELP = (
    'Send some people somewhere else. A rule matches when everything you fill in matches. '
    'Rules are checked from top to bottom and the first match wins. Signed-out visitors can match '
    'Level and Assignable book, but the only audience they match is "Role \u2014 Signed out". '
    'If no rule matches, the default page is used.'
)


def rule_conditions(value):
    """Groups that must all match. A comma inside a group means any of them."""
    groups = [
        ','.join(value.get('audience') or []),
        value.get('level'),
        ASSIGNABLE_BOOK_CONDITION if value.get('assignable_book') else '',
    ]
    return [group for group in groups if group]


class NextPageRuleBlock(blocks.StructBlock):
    audience = RenderingConditionBlock(
        choices=ACCOUNT_AUDIENCE_CHOICES,
        help_text='From their account. Selecting several matches any of them.')
    level = blocks.ChoiceBlock(
        choices=LEVEL_CHOICES,
        required=False,
        help_text='From the role or school type they gave on the form. Without that, from the school '
                  'of a signed-in person who is not a student.')
    assignable_book = blocks.BooleanBlock(
        required=False,
        label='Only if they picked at least one book available in Assignable')
    page = blocks.PageChooserBlock(page_type=NEXT_PAGE_TYPES, required=True)

    def clean(self, value):
        value = super().clean(value)
        if not rule_conditions(value):
            raise StructBlockValidationError(non_block_errors=ErrorList([
                'Choose an audience or a level, or tick the Assignable book box. '
                'To send everyone to one page, use the default page instead.'
            ]))
        return value


def next_page_field():
    return models.ForeignKey(
        'wagtailcore.Page',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        help_text=NEXT_PAGE_HELP,
    )


def next_page_rules_field():
    return StreamField([
        ('rule', NextPageRuleBlock()),
    ], blank=True, use_json_field=True, default=[], help_text=NEXT_PAGE_RULES_HELP)


def public_path(page, request=None):
    """Path where osweb shows this page to anyone on the request's site, otherwise None."""
    if page is None or not page.live or page.get_view_restrictions().exists():
        return None
    page = page.specific
    if page._meta.label not in NEXT_PAGE_TYPES:
        return None
    # Wagtail only picks the request's site when given Django's request, not DRF's
    request = getattr(request, '_request', request)
    url_parts = page.get_url_parts(request)
    if url_parts is None or url_parts[2] is None:
        return None
    if request and url_parts[0] != getattr(Site.find_for_request(request), 'pk', None):
        return None
    # RootPage reports its address as '', and tree paths end in a slash
    path = url_parts[2].rstrip('/') or '/'
    if path == '/':
        return path if page._meta.label == 'pages.RootPage' else None
    # osweb's partners component is found by the route's name
    if page._meta.label == 'pages.PartnersPage' and page.slug != 'partners':
        return None
    return path if slug_osweb_loads(path) == page.slug else None


def next_page_config(default_page, rules, request=None):
    config = {'default': public_path(default_page, request), 'rules': []}
    for rule in rules:
        conditions = rule_conditions(rule.value)
        url = public_path(rule.value['page'], request)
        if conditions and url:
            config['rules'].append({'conditions': conditions, 'url': url})
    return config


class NextPageField(serializers.Field):
    """Reads <field name>_page and <field name>_page_rules, resolved for the request."""

    def __init__(self):
        super().__init__(source='*', read_only=True)

    def to_representation(self, headings):
        return next_page_config(
            getattr(headings, '{}_page'.format(self.field_name)),
            getattr(headings, '{}_page_rules'.format(self.field_name)),
            self.context.get('request'),
        )


class FormHeadings(FrontendPreviewMixin, FlatAddressMixin, Page):
    LOGGED_IN_HELP = (
        'Optional. Shown to logged-in users instead of the default. '
        'Supports tags: {{first_name}}, {{last_name}}, {{school}}.'
    )

    adoption_intro_heading = models.CharField(max_length=255)
    adoption_intro_description = RichTextField()
    adoption_logged_in_intro_heading = models.CharField(
        max_length=255, blank=True, default='', help_text=LOGGED_IN_HELP
    )
    adoption_logged_in_intro_description = RichTextField(
        blank=True, default='', help_text=LOGGED_IN_HELP
    )
    interest_intro_heading = models.CharField(max_length=255)
    interest_intro_description = RichTextField()
    adoption_next_page = next_page_field()
    adoption_next_page_rules = next_page_rules_field()
    interest_next_page = next_page_field()
    interest_next_page_rules = next_page_rules_field()
    promote_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    api_fields = [
        APIField('adoption_next', serializer=NextPageField()),
        APIField('interest_next', serializer=NextPageField()),
        APIField('adoption_intro_heading'),
        APIField('adoption_intro_description', serializer=ExpandedRichTextField()),
        APIField('adoption_logged_in_intro_heading'),
        APIField('adoption_logged_in_intro_description', serializer=ExpandedRichTextField()),
        APIField('interest_intro_heading'),
        APIField('interest_intro_description', serializer=ExpandedRichTextField()),
        APIField('seo_title'),
        APIField('search_description'),
        APIField('promote_image')
    ]

    content_panels = [
        TitleFieldPanel('title'),
        FieldPanel('adoption_intro_heading'),
        FieldPanel('adoption_intro_description', attrs=panel_attrs(FORM_HEADING_TAGS)),
        FieldPanel('adoption_logged_in_intro_heading'),
        FieldPanel('adoption_logged_in_intro_description', attrs=panel_attrs(FORM_HEADING_TAGS)),
        MultiFieldPanel([
            HelpPanel(AUDIENCE_SIZES_HELP),
            PageChooserPanel('adoption_next_page', page_type=NEXT_PAGE_TYPES),
            FieldPanel('adoption_next_page_rules'),
        ], heading='After the adoption form'),
        FieldPanel('interest_intro_heading'),
        FieldPanel('interest_intro_description', attrs=panel_attrs(FORM_HEADING_TAGS)),
        MultiFieldPanel([
            HelpPanel(AUDIENCE_SIZES_HELP),
            PageChooserPanel('interest_next_page', page_type=NEXT_PAGE_TYPES),
            FieldPanel('interest_next_page_rules'),
        ], heading='After the interest form',
            help_text='The K12 pages embed the interest form, so these settings apply there too.'),
    ]

    promote_panels = [
        FieldPanel('slug', widget=SlugInput),
        FieldPanel('seo_title'),
        FieldPanel('search_description'),
        FieldPanel('promote_image')
    ]

    template = 'page.html'
    parent_page_types = ['pages.RootPage', 'pages.Folder']
    max_count = 1


