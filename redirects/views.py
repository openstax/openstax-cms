from wagtail.admin.ui.tables import DateColumn
from wagtail.contrib.redirects.views import IndexView

from .filters import RedirectFilterSet


class RedirectIndexView(IndexView):
    filterset_class = RedirectFilterSet
    columns = [
        *IndexView.columns,
        DateColumn('created_at', label='Created', width='12%', sort_key='created_at'),
    ]
    list_export = [*IndexView.list_export, 'created_at']
    export_headings = {**IndexView.export_headings, 'created_at': 'Created'}
