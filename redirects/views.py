from wagtail.admin.ui.tables import Column, DateColumn, TitleColumn
from wagtail.contrib.redirects.views import (
    CreateView, EditView, IndexView, RedirectTargetColumn,
)

from .clicks import RECENT_DAYS, SHORT_LINK_PREFIXES, with_recent_clicks
from .filters import RedirectFilterSet
from .forms import RedirectForm

CLICKS_LABEL = f'Clicks, last {RECENT_DAYS} days'


def clicks_if_counted(redirect):
    # Only short links are counted, so a 0 would be wrong for anything else
    return redirect.recent_clicks if redirect.old_path.startswith(SHORT_LINK_PREFIXES) else '-'


class RedirectIndexView(IndexView):
    filterset_class = RedirectFilterSet
    # Site and type stay in the filters, the export and the edit page
    columns = [
        TitleColumn(
            'old_path', label='From', url_name='wagtailredirects:edit',
            width='38%', sort_key='old_path',
        ),
        RedirectTargetColumn('redirect_page', label='To', width='35%'),
        Column(
            'recent_clicks', label=CLICKS_LABEL, accessor=clicks_if_counted,
            width='15%', sort_key='recent_clicks',
        ),
        DateColumn('created_at', label='Created', width='12%', sort_key='created_at'),
    ]
    list_export = [*IndexView.list_export, 'recent_clicks', 'created_at']
    export_headings = {
        **IndexView.export_headings,
        'recent_clicks': CLICKS_LABEL,
        'created_at': 'Created',
    }

    def get_base_queryset(self):
        return with_recent_clicks(super().get_base_queryset())

    def to_row_dict(self, item):
        return {**super().to_row_dict(item), 'recent_clicks': clicks_if_counted(item)}


class RedirectCreateView(CreateView):
    form_class = RedirectForm


class RedirectEditView(EditView):
    form_class = RedirectForm
