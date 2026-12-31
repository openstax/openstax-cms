import django_filters
from django import forms
from django.db.models import Count, Exists, Q
from django.db.models.functions import Lower

from wagtail.admin.filters import DateRangePickerWidget
from wagtail.contrib.redirects.filters import RedirectsReportFilterSet
from wagtail.contrib.redirects.models import Redirect

from .clicks import RECENT_DAYS, SHORT_LINK_PREFIXES, recent_clicks

SHORT_LINKS = Q(*[('old_path__startswith', p) for p in SHORT_LINK_PREFIXES], _connector=Q.OR)


class RedirectFilterSet(RedirectsReportFilterSet):
    prefix = django_filters.ChoiceFilter(
        label='Link type',
        method='filter_prefix',
        choices=[(p, p) for p in SHORT_LINK_PREFIXES] + [('other', 'Other')],
        empty_label='All',
        widget=forms.RadioSelect,
    )
    created_at = django_filters.DateFromToRangeFilter(
        label='Created',
        widget=DateRangePickerWidget,
    )
    case_variants = django_filters.ChoiceFilter(
        label='Near-duplicates',
        method='filter_case_variants',
        choices=[('yes', 'Paths that differ only by upper/lower case')],
        empty_label='All',
        widget=forms.RadioSelect,
    )

    clicks = django_filters.ChoiceFilter(
        label='Clicks',
        method='filter_clicks',
        choices=[('none', f'Short links with no clicks in {RECENT_DAYS} days')],
        empty_label='All',
        widget=forms.RadioSelect,
    )

    def filter_clicks(self, queryset, name, value):
        return queryset.filter(SHORT_LINKS).exclude(Exists(recent_clicks()))

    def filter_prefix(self, queryset, name, value):
        if value == 'other':
            return queryset.exclude(SHORT_LINKS)
        return queryset.filter(old_path__startswith=value)

    def filter_case_variants(self, queryset, name, value):
        # Distinct paths, so one path set up on two sites isn't a variant.
        variants = (
            Redirect.objects.annotate(path_lower=Lower('old_path'))
            .values('path_lower')
            .annotate(spellings=Count('old_path', distinct=True))
            .filter(spellings__gt=1)
            .values('path_lower')
        )
        return queryset.annotate(path_lower=Lower('old_path')).filter(path_lower__in=variants)

    class Meta(RedirectsReportFilterSet.Meta):
        fields = ['prefix', 'is_permanent', 'created_at', 'clicks', 'case_variants', 'site']
