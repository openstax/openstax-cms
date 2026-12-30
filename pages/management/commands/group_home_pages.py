from dataclasses import dataclass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from wagtail.models import Page, Site

from pages.models import FlexPage, GeneralPage
from pages.page_moves import MoveError, address, move_keeping_addresses


@dataclass(frozen=True)
class Group:
    slug: str
    pages: tuple
    # Set for a folder: an unpublished page the command makes if it's missing
    title: str = ''
    model: type = FlexPage
    under: str = ''


GROUPS = (
    Group('district-portals', title='District portals', under='k12', pages=(
        'clear-creek-portal', 'pasadena-isd-portal', 'martinsville-isd-portal', 'channelview-isd-portal',
        'crosby-isd-portal', 'elgin-schools-portal', 'township-hsd211-portal',
    )),
    Group('texas-pages', title='Texas', under='k12', pages=(
        'texes-core-english', 'texes-core-math', 'texes-core-science', 'texes-core-social-studies',
        'texas-algebra-curriculum', 'we-teach-texas-oer-library',
    )),
    Group('assignable', pages=(
        'openstax-assignable-create-first-assignment', 'creating-assignments-in-assignable',
        'openstax-assignable-instructor-lms-guides', 'openstax-assignable-subject-resource-guides',
        'openstax-assignable-instructor-first-day-of-class-toolkit',
    )),
    Group('higher-education', pages=('higher-education-old',)),
    Group('student-hub', pages=('student-ai',)),
    Group('campaign-pages', title='Campaign pages', pages=(
        'back-to-school', 'b2s-fall-24', 'nursing-interest', 'tell-me-more',
    )),
    # General pages can't go under a flex page, so this folder is a general page
    Group('older-pages', title='Older pages', model=GeneralPage, pages=(
        'one-summit', 'olc', 'get-back-to-school-with-openstax', 'openstax-tutor-sunset-notice', 'cnx-404',
    )),
)


class Command(BaseCommand):
    help = (
        'Moves pages that sit directly under Home into groups, making unpublished folder pages '
        'where needed. Lists the moves; pass --commit to make them. Safe to run again.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true', help='Make the moves.')

    def handle(self, *args, commit=False, **options):
        self.home = Site.objects.get(is_default_site=True).root_page
        plan = [(group, self.existing_parent(group), self.pages_to_move(group)) for group in GROUPS]
        self.check_moves(plan)

        for group, parent, pages in plan:
            if not pages:
                continue
            state = '' if parent else ' (new folder)'
            self.stdout.write(f'\n{parent.title if parent else group.title}{state}')
            for page in pages:
                self.stdout.write(f'  {address(page)}  {page.title}{"" if page.live else " (not live)"}')
        self.list_other_drafts()

        total = sum(len(pages) for _, _, pages in plan)
        if not commit:
            self.stdout.write(f'\n{total} to move. Pass --commit to move them.')
            return

        try:
            with transaction.atomic():
                for group, parent, pages in plan:
                    if pages:
                        parent = parent or self.make_folder(group)
                    for page in pages:
                        move_keeping_addresses(page, parent)
        except MoveError as error:
            raise CommandError(f'Nothing was moved: {error}')
        self.stdout.write(self.style.SUCCESS(f'\nMoved {total}.'))

    def existing_parent(self, group):
        return group.model.objects.descendant_of(self.home).filter(slug=group.slug).first()

    def pages_to_move(self, group):
        """The group's pages still directly under Home. An environment may not have them all."""
        found = {page.slug: page for page in self.home.get_children().filter(slug__in=group.pages).specific()}
        return [found[slug] for slug in group.pages if slug in found]

    def check_moves(self, plan):
        problems = []
        for group, parent, pages in plan:
            if not pages:
                continue
            if not parent:
                if not group.title:
                    problems.append(f'there is no page with the slug {group.slug}')
                elif Page.objects.descendant_of(self.home).filter(slug=group.slug).exists():
                    problems.append(f'another kind of page uses the slug {group.slug}')
                elif group.under and not self.folder_parent(group):
                    problems.append(f'there is no flex page with the slug {group.under}')
            taken = set(parent.get_children().values_list('slug', flat=True)) if parent else set()
            for page in pages:
                if not isinstance(page, group.model):
                    problems.append(f'{page.slug} is a {page.get_verbose_name()}, which can\'t go in this group')
                elif page.slug in taken:
                    problems.append(f'the slug {page.slug} is already used under "{parent.title}"')
        if problems:
            raise CommandError('Nothing was moved: ' + '; '.join(problems))

    def folder_parent(self, group):
        if not group.under:
            return self.home
        return FlexPage.objects.descendant_of(self.home).filter(slug=group.under).first()

    def make_folder(self, group):
        parent = Page.objects.get(pk=self.folder_parent(group).pk)
        folder = parent.add_child(instance=group.model(
            title=group.title, slug=group.slug, body=[], live=False, has_unpublished_changes=True,
            locale=parent.locale))
        folder.save_revision()
        return folder

    def list_other_drafts(self):
        grouped = [slug for group in GROUPS for slug in (group.slug, *group.pages)]
        drafts = self.home.get_children().not_live().exclude(slug__in=grouped)
        if drafts:
            self.stdout.write('\nNot live and in no group, so left under Home:')
            for page in drafts.specific():
                self.stdout.write(f'  {address(page)}  {page.title}')
