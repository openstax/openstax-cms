from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError
from wagtail.search import index
from wagtail.admin.panels import FieldPanel, HelpPanel
from wagtail.api import APIField
from wagtail.fields import RichTextField
from wagtail.models import TranslatableMixin, Locale
from openstax.api_fields import ExpandedRichTextField
from openstax.functions import build_image_url
from books.constants import BOOK_STATES, COVER_COLORS, K12_CATEGORIES


class Subject(TranslatableMixin, models.Model):
    name = models.CharField(max_length=255)
    page_content = models.TextField(blank=True, help_text="Content that appears on the subjects page when looking at a subject.")
    seo_title = models.CharField(max_length=255, null=True, blank=True)
    search_description = models.CharField(max_length=255, null=True, blank=True)
    icon = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )
    subject_color = models.CharField(max_length=255, choices=COVER_COLORS, default='blue',
                                   help_text='The color of the vertical stripe on Subject page.')

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(fields=['name', 'locale'], name='unique_subject_name_per_locale'),
        ]

    def get_subject_icon(self):
        return build_image_url(self.icon)

    subject_icon = property(get_subject_icon)

    api_fields = ('name', 'page_content', 'seo_title', 'search_description', 'subject_icon', 'subject_color')

    panels = [
        FieldPanel('name'),
        FieldPanel('page_content'),
        FieldPanel('seo_title'),
        FieldPanel('search_description'),
        FieldPanel('icon'),
        FieldPanel('subject_color'),
    ]

    def __str__(self):
        return self.name


class K12Subject(TranslatableMixin, models.Model):
    name = models.CharField(max_length=255)
    intro_text = RichTextField(blank=True, null=True)
    image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )
    subject_category = models.CharField(max_length=255, choices=K12_CATEGORIES, default='None',
                                   help_text='The category used in the K12 subjects listings')
    subject_color = models.CharField(max_length=255, choices=COVER_COLORS, default='blue',
                                   help_text='The color of the vertical stripe on Subject page.')
    subject_link = models.CharField(max_length=255, null=True, blank=True)

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(fields=['name', 'locale'], name='unique_k12subject_name_per_locale'),
        ]

    def get_subject_image(self):
        return build_image_url(self.image)

    subject_image = property(get_subject_image)

    def draft_only_pages(self):
        """K12 pages whose latest draft picks this subject but whose saved page doesn't."""
        return self.subject_pages.model.objects.filter(
            latest_revision__content__k12_subject=self.pk).exclude(k12_subject=self)

    def listed_books(self):
        """Books shown on this subject's K12 page."""
        # books.models imports this module.
        from books.models import Book
        tagged = Book.objects.filter(k12book_subjects__subject=self).values('pk')
        return Book.objects.filter(pk__in=tagged).exclude(book_state__in=['retired', 'draft']).order_by('path')

    api_fields = ('name', APIField('intro_text', serializer=ExpandedRichTextField()), 'subject_image', 'subject_category' , 'subject_color', 'subject_link')

    panels = [
        HelpPanel(template='snippets/panels/k12_subject_usage.html'),
        FieldPanel('name'),
        FieldPanel('intro_text'),
        FieldPanel('image'),
        FieldPanel('subject_category'),
        FieldPanel('subject_color'),
        FieldPanel('subject_link'),
    ]

    def __str__(self):
        return self.name


class FacultyResource(TranslatableMixin, index.Indexed, models.Model):
    heading = models.CharField(max_length=255)
    description = RichTextField(blank=True, null=True)
    unlocked_resource = models.BooleanField(default=False)
    icon = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        help_text = 'icon used on K12 Subject pages'
    )
    resource_category = models.CharField(max_length=255, blank=True, null=True, help_text="Category for GA4")

    def get_resource_icon(self):
        return build_image_url(self.icon)

    resource_icon = property(get_resource_icon)

    api_fields = ('heading', APIField('description', serializer=ExpandedRichTextField()), 'unlocked_resource', 'resource_icon', 'resource_category')

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(fields=['heading', 'locale'], name='unique_facultyresource_heading_per_locale'),
        ]

    panels = [
        FieldPanel('heading'),
        FieldPanel('description'),
        FieldPanel('unlocked_resource'),
        FieldPanel('icon'),
        FieldPanel('resource_category')
    ]

    search_fields = [
        index.SearchField('heading', boost=10),
        index.AutocompleteField('heading'),
        index.FilterField('heading'),
        index.FilterField('locale_id'),
    ]

    def __str__(self):
        return self.heading


class StudentResource(TranslatableMixin, index.Indexed, models.Model):
    heading = models.CharField(max_length=255)
    description = RichTextField(blank=True, null=True)
    unlocked_resource = models.BooleanField(default=True)
    icon = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        help_text = 'icon used on K12 Subject pages'
    )
    resource_category = models.CharField(max_length=255, blank=True, null=True, help_text="Category for GA4")
    def get_resource_icon(self):
        return build_image_url(self.icon)

    resource_icon = property(get_resource_icon)

    api_fields = ('heading', APIField('description', serializer=ExpandedRichTextField()), 'unlocked_resource', 'resource_icon', 'resource_category')

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(fields=['heading', 'locale'], name='unique_studentresource_heading_per_locale'),
        ]

    panels = [
        FieldPanel('heading'),
        FieldPanel('description'),
        FieldPanel('unlocked_resource'),
        FieldPanel('icon'),
        FieldPanel('resource_category')
    ]

    search_fields = [
        index.SearchField('heading', boost=10),
        index.AutocompleteField('heading'),
        index.FilterField('heading'),
        index.FilterField('locale_id'),
    ]

    def __str__(self):
        return self.heading


class Role(TranslatableMixin, models.Model):
    LEVELS = [
        ('higher_ed', 'Higher education'),
        ('k12', 'K12'),
    ]

    display_name = models.CharField(max_length=255)
    salesforce_name = models.CharField(
        max_length=255,
        help_text='Must exactly match an active value of Position in Salesforce, or the submission may be '
                  'rejected. Current values for leads: Administrator, Adjunct Faculty, Instructional Designer, '
                  'Librarian, Marketer, Department, Student, Grad Student, Home School Teacher, Instructor, '
                  'Other, Faculty, Researcher. "Student" is special: the forms stop there.'
    )
    level = models.CharField(
        max_length=20,
        choices=LEVELS,
        blank=True,
        default='',
        help_text='Used to choose the page after the adoption and interest forms. Leave blank for roles '
                  'that can be either, and the site goes by the school type.'
    )

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(fields=['display_name', 'locale'], name='unique_role_display_name_per_locale'),
        ]

    api_fields = ('display_name',
                  'salesforce_name',
                  'level')

    panels = [
        FieldPanel('display_name'),
        FieldPanel('salesforce_name'),
        FieldPanel('level'),
    ]

    def clean(self):
        super().clean()
        # The admin form leaves out locale, so Django skips the constraint and saving would be a 500
        locale_id = self.locale_id or Locale.get_default().pk
        if Role.objects.filter(display_name=self.display_name, locale_id=locale_id).exclude(pk=self.pk).exists():
            raise ValidationError({'display_name': 'Another role already has this display name.'})

    def __str__(self):
        return self.display_name


class SharedContent(TranslatableMixin, index.Indexed, models.Model):
    title = models.CharField(max_length=255, help_text="Internal name for identification.")
    heading = models.CharField(max_length=255, null=True, blank=True)
    content = models.TextField(null=True, blank=True)
    content_logged_in = models.TextField(null=True, blank=True)
    button_text = models.CharField(max_length=255, null=True, blank=True)
    button_url = models.URLField(null=True, blank=True)

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(fields=['title', 'locale'], name='unique_sharedcontent_title_per_locale'),
        ]

    api_fields = ('heading', 'content', 'content_logged_in', 'button_text', 'button_url' )

    panels = [
        FieldPanel('title'),
        FieldPanel('heading'),
        FieldPanel('content'),
        FieldPanel('content_logged_in'),
        FieldPanel('button_text'),
        FieldPanel('button_url'),
    ]

    search_fields = [
        index.SearchField('title', boost=10),
        index.AutocompleteField('title'),
        index.FilterField('title'),
    ]

    def __str__(self):
        return self.title


class NewsSource(TranslatableMixin, index.Indexed, models.Model):
    name = models.CharField(max_length=255)
    logo = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(fields=['name', 'locale'], name='unique_newssource_name_per_locale'),
        ]

    def get_news_logo(self):
        return build_image_url(self.logo)

    news_logo = property(get_news_logo)

    api_fields = ('name', 'news_logo',)

    panels = [
        FieldPanel('name'),
        FieldPanel('logo'),
    ]

    search_fields = [
        index.SearchField('name', boost=10),
        index.AutocompleteField('name'),
        index.FilterField('name'),
        index.FilterField('locale_id')
    ]

    def __str__(self):
        return self.name


class ErrataContent(TranslatableMixin, index.Indexed, models.Model):
    heading = models.CharField(max_length=255, blank=True, default='')
    book_state = models.CharField(max_length=255, choices=BOOK_STATES, default='live', help_text='The state of the book.')
    content = models.TextField()

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['heading', 'book_state', 'locale'],
                name='unique_erratacontent_per_locale',
            ),
        ]

    panels = [
        FieldPanel('heading'),
        FieldPanel('book_state'),
        FieldPanel('content')
    ]

    api_fields = ('heading', 'book_state', 'content')

    def __str__(self):
        return self.heading


class SubjectCategory(TranslatableMixin, models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, related_name='+')
    subject_category = models.CharField(max_length=255, null=True, blank=True, help_text="category for selected subject.")
    description = models.TextField(default='')

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['subject', 'subject_category', 'locale'],
                name='unique_subjectcategory_per_locale',
                condition=Q(subject__isnull=False, subject_category__isnull=False),
            ),
        ]

    @property
    def subject_name(self):
        return self.subject.name if self.subject else ''

    panels = [
        FieldPanel('subject'),
        FieldPanel('subject_category'),
        FieldPanel('description'),
    ]

    api_fields = ('subject_name', 'subject_category', 'description')

    def __str__(self):
        return self.subject_category + ' - ' + self.subject_name


class BlogContentType(TranslatableMixin, models.Model):
    content_type = models.CharField(max_length=255, null=True, blank=True,help_text="content type for blog posts")

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['content_type', 'locale'],
                name='unique_blogcontenttype_per_locale',
                condition=Q(content_type__isnull=False),
            ),
        ]

    api_fields = ('content_type')

    panels = [
        FieldPanel('content_type'),
    ]

    def __str__(self):
        return self.content_type


class BlogCollection(TranslatableMixin, models.Model):
    name = models.CharField(max_length=255, null=True, blank=True)
    description = models.TextField(default='')
    image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    def get_collection_image(self):
        return build_image_url(self.image)

    collection_image = property(get_collection_image)

    api_fields = ('name',
                  'description',
                  'collection_image')

    panels = [
        FieldPanel('name'),
        FieldPanel('description'),
        FieldPanel('image'),
    ]

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['name', 'locale'],
                name='unique_blogcollection_name_per_locale',
                condition=Q(name__isnull=False),
            ),
        ]

    def __str__(self):
        return self.name


class NoWebinarMessage(TranslatableMixin, models.Model):
    no_webinar_message = models.TextField()

    class Meta(TranslatableMixin.Meta):
        # Singleton per locale: matched across environments by locale alone.
        constraints = [
            models.UniqueConstraint(fields=['locale'], name='unique_nowebinarmessage_per_locale'),
        ]

    api_fields = ('no_webinar_message')

    panels = [
        FieldPanel('no_webinar_message')
    ]

    def __str__(self):
        return 'No Webinar Message'


class WebinarCollection(TranslatableMixin, models.Model):
    name = models.CharField(max_length=255, null=True, blank=True)
    description = models.TextField(default='')
    image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    def get_collection_image(self):
        return build_image_url(self.image)

    collection_image = property(get_collection_image)

    api_fields = ('name',
                  'description',
                  'collection_image')

    panels = [
        FieldPanel('name'),
        FieldPanel('description'),
        FieldPanel('image'),
    ]

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['name', 'locale'],
                name='unique_webinarcollection_name_per_locale',
                condition=Q(name__isnull=False),
            ),
        ]

    def __str__(self):
        return self.name


class PromoteSnippet(TranslatableMixin, models.Model):
    name = models.CharField(max_length=255, blank=True, default='')
    description = models.TextField(default='')
    image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    def get_promote_image(self):
        return build_image_url(self.image)
    promote_image = property(get_promote_image)

    api_fields = ('description',
                  'promote_image')

    panels = [
        FieldPanel('name'),
        FieldPanel('description'),
        FieldPanel('image'),
    ]

    class Meta(TranslatableMixin.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['name', 'locale'],
                name='unique_promotesnippet_name_per_locale',
            ),
        ]

    def __str__(self):
        return self.name


class AmazonBookBlurb(TranslatableMixin, models.Model):
    amazon_book_blurb = models.TextField()

    class Meta(TranslatableMixin.Meta):
        # Singleton per locale: matched across environments by locale alone.
        constraints = [
            models.UniqueConstraint(fields=['locale'], name='unique_amazonbookblurb_per_locale'),
        ]

    api_fields = ('amazon_book_blurb')

    panels = [
        FieldPanel('amazon_book_blurb')
    ]

    def __str__(self):
        return 'Amazon Book Blurb'


class ContentWarning(TranslatableMixin, models.Model):
    content_warning = models.TextField()

    class Meta(TranslatableMixin.Meta):
        # Singleton per locale: matched across environments by locale alone.
        constraints = [
            models.UniqueConstraint(fields=['locale'], name='unique_contentwarning_per_locale'),
        ]

    api_fields = ('content_warning')

    panels = [
        FieldPanel('content_warning')
    ]

    def __str__(self):
        return (self.content_warning[:100] + '...') if len(self.content_warning) > 100 else self.content_warning


class RequireLoginMessage(TranslatableMixin, models.Model):
    require_login_message = models.TextField()

    class Meta(TranslatableMixin.Meta):
        # Singleton per locale: matched across environments by locale alone.
        constraints = [
            models.UniqueConstraint(fields=['locale'], name='unique_requireloginmessage_per_locale'),
        ]

    api_fields = ('require_login_message',)

    panels = [
        FieldPanel('require_login_message')
    ]

    def __str__(self):
        return (self.require_login_message[:100] + '...') if len(self.require_login_message) > 100 else self.require_login_message

