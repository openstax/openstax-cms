import django_filters
from django import forms
from django.db.models import Count, Q
from django.db.models.functions import Lower

from wagtail.admin.filters import DateRangePickerWidget
from wagtail.contrib.redirects.filters import RedirectsReportFilterSet
from wagtail.contrib.redirects.models import Redirect

SHORT_LINK_PREFIXES = ('/l/', '/r/')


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

    def filter_prefix(self, queryset, name, value):
        if value == 'other':
            short_links = Q()
            for prefix in SHORT_LINK_PREFIXES:
                short_links |= Q(old_path__startswith=prefix)
            return queryset.exclude(short_links)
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
        fields = ['prefix', 'is_permanent', 'created_at', 'case_variants', 'site']
