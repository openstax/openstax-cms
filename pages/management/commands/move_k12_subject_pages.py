from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from wagtail.models import Page

from pages.models import FlexPage, K12Subject


def address(page):
    url_parts = page.get_url_parts()
    return url_parts and url_parts[2]


class Command(BaseCommand):
    help = (
        'Moves every K12 subject page under the current K12 page (the flex page with the slug '
        '"k12"). Lists the moves; pass --commit to make them. Safe to run again.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true', help='Make the moves.')

    def handle(self, *args, commit=False, **options):
        try:
            k12 = FlexPage.objects.get(slug='k12')
        except (FlexPage.DoesNotExist, FlexPage.MultipleObjectsReturned) as error:
            raise CommandError(f'Expected one flex page with the slug "k12": {error}')

        pages = list(K12Subject.objects.not_child_of(k12).order_by('path'))
        self.check_moves(pages, k12)

        for page in pages:
            state = '' if page.live else ' (not live)'
            self.stdout.write(f'{address(page)}  {page.title}{state}, now under "{page.get_parent().title}"')

        if not commit:
            self.stdout.write(f'{len(pages)} to move under "{k12.title}". Pass --commit to move them.')
            return

        with transaction.atomic():
            for page in pages:
                # Each move changes tree paths, so start from fresh copies
                Page.objects.get(pk=page.pk).move(Page.objects.get(pk=k12.pk), pos='last-child')
                moved = K12Subject.objects.get(pk=page.pk)
                if address(moved) != address(page):
                    raise CommandError(
                        f'"{page.title}" would go from {address(page)} to {address(moved)}. Nothing was moved.'
                    )
        self.stdout.write(self.style.SUCCESS(f'Moved {len(pages)} under "{k12.title}".'))

    def check_moves(self, pages, k12):
        taken = set(k12.get_children().values_list('slug', flat=True))
        problems = []
        for page in pages:
            if not page.can_move_to(k12):
                problems.append(f'"{page.title}" can\'t go under this page (check its language)')
            elif page.slug in taken:
                problems.append(f'the slug {page.slug} is already used there')
            taken.add(page.slug)
        if problems:
            raise CommandError('Nothing was moved: ' + '; '.join(problems))
