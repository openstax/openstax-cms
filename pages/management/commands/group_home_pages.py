from dataclasses import dataclass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from wagtail.models import GroupPagePermission, Page, Site, WorkflowPage

from pages.models import FlexPage, Folder, GeneralPage
from pages.page_moves import MoveError, address, move_keeping_addresses


@dataclass(frozen=True)
class Group:
    slug: str
    pages: tuple
    # Set for a folder, which the command makes if it's missing
    title: str = ''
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
    Group('older-pages', title='Older pages', pages=(
        'one-summit', 'olc', 'get-back-to-school-with-openstax', 'openstax-tutor-sunset-notice', 'cnx-404',
    )),
)


class Command(BaseCommand):
    help = (
        'Moves pages that sit directly under Home into groups, making folders where needed, and '
        'replaces draft pages that were used as folders. Lists the changes; pass --commit '
        'to make them. Safe to run again.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true', help='Make the moves.')

    def handle(self, *args, commit=False, **options):
        self.home = Site.objects.get(is_default_site=True).root_page
        plan = [(group, self.existing_parent(group), self.pages_to_move(group)) for group in GROUPS]
        self.check_moves(plan)

        for group, parent, pages in plan:
            if self.is_stand_in(group, parent):
                state = ' (draft page to replace with a folder)'
            elif not pages:
                continue
            else:
                state = '' if parent else ' (new folder)'
            self.stdout.write(f'\n{parent.title if parent else group.title}{state}')
            for page in pages:
                self.stdout.write(f'  {address(page)}  {page.title}{"" if page.live else " (not live)"}')
        self.list_other_drafts()

        total = sum(len(pages) for _, _, pages in plan)
        stand_ins = sum(self.is_stand_in(group, parent) for group, parent, _ in plan)
        if not commit:
            self.stdout.write(f'\n{total} to move, {stand_ins} to replace with folders. Pass --commit to make the changes.')
            return

        try:
            with transaction.atomic():
                for group, parent, pages in plan:
                    if self.is_stand_in(group, parent):
                        parent = self.replace_stand_in(group, parent)
                    elif pages:
                        parent = parent or self.make_folder(group, self.folder_parent(group))
                    for page in pages:
                        move_keeping_addresses(page, parent)
        except MoveError as error:
            raise CommandError(f'Nothing was moved: {error}')
        self.stdout.write(self.style.SUCCESS(f'\nMoved {total}, replaced {stand_ins} with folders.'))

    def existing_parent(self, group):
        model = Page if group.title else FlexPage
        page = model.objects.descendant_of(self.home).filter(slug=group.slug).first()
        return page and page.specific

    def is_stand_in(self, group, parent):
        """Whether a folder is still the empty draft page an earlier version of this command made."""
        if not group.title or not isinstance(parent, (FlexPage, GeneralPage)):
            return False
        has_content = any(version.body or getattr(version, 'layout', None)
                          for version in (parent, parent.get_latest_revision_as_object()))
        return not (has_content or parent.live or parent.first_published_at or parent.view_restrictions.exists())

    def pages_to_move(self, group):
        """The group's pages still directly under Home. An environment may not have them all."""
        found = {page.slug: page for page in self.home.get_children().filter(slug__in=group.pages).specific()}
        return [found[slug] for slug in group.pages if slug in found]

    def check_moves(self, plan):
        problems = []
        for group, parent, pages in plan:
            if self.is_stand_in(group, parent):
                problems += [f'{page.slug} can\'t go in a folder' for page in parent.get_children().specific()
                             if type(page) not in Folder.allowed_subpage_models()]
            if not pages:
                continue
            if not parent:
                if not group.title:
                    problems.append(f'there is no page with the slug {group.slug}')
                    continue
                if group.under and not self.folder_parent(group):
                    problems.append(f'there is no flex page with the slug {group.under}')
            elif group.title and not isinstance(parent, Folder) and not self.is_stand_in(group, parent):
                problems.append(f'another kind of page uses the slug {group.slug}')
            allowed = (Folder if group.title else type(parent)).allowed_subpage_models()
            taken = set(parent.get_children().values_list('slug', flat=True)) if parent else set()
            for page in pages:
                if type(page) not in allowed:
                    problems.append(f'{page.slug} is a {page.get_verbose_name()}, which can\'t go in this group')
                elif page.slug in taken:
                    problems.append(f'the slug {page.slug} is already used under "{parent.title}"')
        if problems:
            raise CommandError('Nothing was moved: ' + '; '.join(problems))

    def folder_parent(self, group):
        if not group.under:
            return self.home
        return FlexPage.objects.descendant_of(self.home).filter(slug=group.under).first()

    def make_folder(self, group, parent):
        parent = Page.objects.get(pk=parent.pk)
        folder = parent.add_child(instance=Folder(
            title=group.title, slug=group.slug, live=False, has_unpublished_changes=True, locale=parent.locale))
        folder.save_revision()
        return folder

    def replace_stand_in(self, group, stand_in):
        # Pages with the same parent can't share a slug, even for a moment
        Page.objects.filter(pk=stand_in.pk).update(slug=f'{group.slug}-replaced')
        folder = self.make_folder(group, stand_in.get_parent())
        for page in stand_in.get_children().specific():
            move_keeping_addresses(page, folder)
        stand_in = Page.objects.get(pk=stand_in.pk)
        if stand_in.get_children().exists():
            raise MoveError(f'"{stand_in.title}" still has pages in it')
        for model in (GroupPagePermission, WorkflowPage):
            model.objects.filter(page=stand_in.pk).update(page=folder.pk)
        stand_in.delete()
        return folder

    def list_other_drafts(self):
        grouped = [slug for group in GROUPS for slug in (group.slug, *group.pages)]
        drafts = self.home.get_children().not_live().not_type(Folder).exclude(slug__in=grouped)
        if drafts:
            self.stdout.write('\nNot live and in no group, so left under Home:')
            for page in drafts.specific():
                self.stdout.write(f'  {address(page)}  {page.title}')
