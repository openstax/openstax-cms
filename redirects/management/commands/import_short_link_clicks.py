"""
Import past short link clicks from a CSV with the columns path, date and clicks.
The CMS has counted clicks itself since ShortLinkClicks was added.

DRY RUN BY DEFAULT: pass --commit to write. A day that already has a count for a
link is left alone, so it is safe to run again.
"""
import csv
from collections import Counter
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from wagtail.contrib.redirects.models import Redirect

from redirects.clicks import SHORT_LINK_PREFIXES
from redirects.models import ShortLinkClicks


class Command(BaseCommand):
    help = 'Import past /l/ and /r/ clicks from a CSV (path, date, clicks)'

    def add_arguments(self, parser):
        parser.add_argument('csv_path')
        parser.add_argument('--commit', action='store_true', help='Write the counts')

    def handle(self, *args, csv_path, commit, **options):
        redirects = {
            old_path: pk
            for old_path, pk in Redirect.objects.values_list('old_path', 'pk')
            if old_path.startswith(SHORT_LINK_PREFIXES)
        }
        counts, unknown = Counter(), Counter()
        with open(csv_path, newline='', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            if not {'path', 'date', 'clicks'} <= set(reader.fieldnames or []):
                raise CommandError('The CSV needs the columns path, date and clicks')
            for row in reader:
                path = Redirect.normalise_path(row['path'])
                if path in redirects:
                    counts[redirects[path], date.fromisoformat(row['date'])] += int(row['clicks'])
                else:
                    unknown[path] += int(row['clicks'])

        self.stdout.write(
            f'{sum(counts.values())} clicks on {len({pk for pk, _ in counts})} links, '
            f'{len(counts)} rows. Skipped {sum(unknown.values())} clicks on '
            f'{len(unknown)} addresses with no redirect.'
        )
        if not commit:
            self.stdout.write('Dry run: nothing written. Pass --commit to write.')
            return

        before = ShortLinkClicks.objects.count()
        ShortLinkClicks.objects.bulk_create(
            [ShortLinkClicks(redirect_id=pk, date=day, count=n) for (pk, day), n in counts.items()],
            ignore_conflicts=True, batch_size=5000,
        )
        added = ShortLinkClicks.objects.count() - before
        self.stdout.write(f'Added {added} rows. {len(counts) - added} days already had a count.')
