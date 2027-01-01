from dataclasses import dataclass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from wagtail.models import GroupPagePermission, Page, Site, WorkflowPage

from news.models import PressIndex
from pages.models import (
    FAQ, AboutUsPage, Assignable, FlexPage, Folder, GeneralPage, Impact, K12MainPage, K12Subject,
    LearningResearchPage, MapPage, PrintOrder, Supporters, Technology,
)
from pages.page_moves import MoveError, address, move_keeping_addresses


@dataclass(frozen=True)
class Group:
    slug: str
    pages: tuple = ()
    # Also takes every page of these types that isn't in a folder yet
    page_types: tuple = ()
    # Set for a folder, which the command makes if it's missing
    title: str = ''
    under: str = ''


# Rebuilt as flex pages, or no longer on the site
RETIRED_TYPES = (
    AboutUsPage, Assignable, FAQ, Impact, K12MainPage, LearningResearchPage, MapPage, PressIndex,
    PrintOrder, Supporters, Technology,
)

# Follows the website's menu. A page goes in the first group that lists it.
GROUPS = (
    Group('learn-pages', title='Learn', pages=('new-subjects', 'student-hub', 'kinetic')),
    Group('teach-pages', title='Teach', pages=(
        'higher-education', 'k12', 'assignable', 'webinars', 'openstax-news', 'partners',
        'openstax-ally-technology-partner-program', 'institutional-partners', 'institutional-partnership',
        'print', 'bookstores',
    )),
    Group('ai', pages=('edustax',)),
    Group('about-pages', title='About', pages=(
        'about', 'team', 'careers', 'impact', 'news', 'accessibility-hub', 'accessibility-statement',
        'supporters', 'contact', 'faq', 'write-for-us',
    )),
    Group('policy-pages', title='Policies', pages=(
        'license', 'tos', 'privacy-policy', 'openstax-edition-retirement-policy', 'assignable-terms-of-service',
    )),
    Group('campaign-pages', title='Campaign pages', pages=(
        'back-to-school', 'b2s-fall-24', 'nursing-interest', 'tell-me-more',
    )),
    Group('site-setup', title='Site setup', pages=('form-headings', 'ally-logos', 'errata')),
    Group('archive-pages', title='Archive', page_types=RETIRED_TYPES),
    Group('older-pages', title='Older pages', under='archive-pages', pages=(
        'one-summit', 'olc', 'get-back-to-school-with-openstax', 'openstax-tutor-sunset-notice', 'cnx-404',
    )),
    Group('old-k12-subjects', title='Old K12 subjects', under='archive-pages', page_types=(K12Subject,)),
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
)
FOLDERS = {group.slug: group for group in GROUPS if group.title}

# Books, Research and AI
STAY_UNDER_HOME = ('subjects', 'research', 'ai')


class Command(BaseCommand):
    help = (
        'Sorts the pages under Home into groups that follow the website\'s menu, making folders '
        'where needed, and replaces draft pages that were used as folders. Lists the changes; '
        'pass --commit to make them. Safe to run again.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true', help='Make the changes.')

    def handle(self, *args, commit=False, **options):
        self.home = Site.objects.get(is_default_site=True).root_page
        self.parents = {group.slug: self.existing_parent(group) for group in GROUPS}
        plan = self.pages_to_move()
        self.check_moves(plan)
        moving_folders = [group for group in GROUPS if self.belongs_deeper(group)]
        stand_ins = [group for group in GROUPS if self.is_stand_in(group)]

        for group, pages in plan.items():
            parent = self.parents[group.slug]
            if not (pages or group in moving_folders or group in stand_ins):
                continue
            notes = []
            if group in stand_ins:
                notes.append('draft page to replace with a folder')
            elif not parent:
                notes.append('new folder')
            if group in moving_folders or (group.under and not parent):
                notes.append(f'goes in {self.title_of(group.under)}')
            self.stdout.write(f'\n{parent.title if parent else group.title}{f" ({", ".join(notes)})" if notes else ""}')
            for page in pages:
                self.stdout.write(f'  {address(page)}  {page.title}{"" if page.live else " (not live)"}')
        self.list_the_rest(plan)

        total = sum(map(len, plan.values())) + len(moving_folders)
        if not commit:
            self.stdout.write(f'\n{total} to move, {len(stand_ins)} to replace with folders. '
                              'Pass --commit to make the changes.')
            return

        try:
            with transaction.atomic():
                for group, pages in plan.items():
                    if pages or group in moving_folders or group in stand_ins:
                        parent = self.ready_parent(group)
                    for page in pages:
                        move_keeping_addresses(page, parent)
        except MoveError as error:
            raise CommandError(f'Nothing was moved: {error}')
        self.stdout.write(self.style.SUCCESS(f'\nMoved {total}, replaced {len(stand_ins)} with folders.'))

    def existing_parent(self, group):
        model = Page if group.title else FlexPage
        page = model.objects.descendant_of(self.home).filter(slug=group.slug).first()
        return page and page.specific

    def pages_to_move(self):
        """Each group's pages. An environment may not have them all.

        Listed pages only move from directly under Home, so one an editor has put somewhere
        else stays there.
        """
        top = {page.slug: page for page in self.home.get_children().specific()}
        plan = {group: [top[slug] for slug in group.pages if slug in top] for group in GROUPS}
        listed = [page.pk for pages in plan.values() for page in pages]
        for group in GROUPS:
            if group.page_types:
                pages = Page.objects.descendant_of(self.home).type(*group.page_types).exclude(pk__in=listed)
                plan[group] += [page for page in pages.order_by('path').specific()
                                if page.get_parent().specific_class is not Folder]
        return plan

    def belongs_deeper(self, group):
        """Whether a folder that goes in another one is still directly under Home."""
        folder = self.parents[group.slug]
        return bool(group.title and group.under and folder and folder.is_child_of(self.home))

    def title_of(self, slug):
        return FOLDERS[slug].title if slug in FOLDERS else self.folder_parent(slug).title

    def folder_parent(self, slug):
        return FlexPage.objects.descendant_of(self.home).filter(slug=slug).first()

    def ready_parent(self, group):
        """The page or folder the group's pages go in, made, replaced or moved if it needs to be."""
        parent = self.parents[group.slug]
        if parent:
            # An earlier move may have changed its tree path
            parent = self.parents[group.slug] = Page.objects.get(pk=parent.pk).specific
        if not group.title:
            return parent
        if parent and not self.is_stand_in(group) and not self.belongs_deeper(group):
            return parent
        if not group.under:
            above = self.home
        elif group.under in FOLDERS:
            above = self.ready_parent(FOLDERS[group.under])
        else:
            above = self.folder_parent(group.under)
        moves = self.belongs_deeper(group)
        if self.is_stand_in(group):
            parent = self.replace_stand_in(group, parent)
        elif not parent:
            parent = self.make_folder(group, above)
        if moves:
            move_keeping_addresses(parent, above)
        self.parents[group.slug] = Page.objects.get(pk=parent.pk).specific
        return self.parents[group.slug]

    def is_stand_in(self, group):
        """Whether a folder is still the empty draft page an earlier version of this command made."""
        parent = self.parents[group.slug]
        if not group.title or not isinstance(parent, (FlexPage, GeneralPage)):
            return False
        has_content = any(version.body or getattr(version, 'layout', None)
                          for version in (parent, parent.get_latest_revision_as_object()))
        return not (has_content or parent.live or parent.first_published_at or parent.view_restrictions.exists())

    def check_moves(self, plan):
        problems = []
        for group, pages in plan.items():
            parent = self.parents[group.slug]
            stand_in = self.is_stand_in(group)
            if stand_in:
                problems += [f'{page.slug} can\'t go in a folder' for page in parent.get_children().specific()
                             if type(page) not in Folder.allowed_subpage_models()]
            if (pages and not parent) or self.belongs_deeper(group):
                if not group.title:
                    problems.append(f'there is no page with the slug {group.slug}')
                    continue
                if group.under and group.under not in FOLDERS and not self.folder_parent(group.under):
                    problems.append(f'there is no flex page with the slug {group.under}')
            if parent and group.title and not isinstance(parent, Folder) and not stand_in:
                problems.append(f'another kind of page uses the slug {group.slug}')
            if not pages:
                continue
            allowed = (Folder if group.title else type(parent)).allowed_subpage_models()
            taken = set(parent.get_children().values_list('slug', flat=True)) if parent else set()
            for page in pages:
                if type(page) not in allowed:
                    problems.append(f'{page.slug} is a {page.get_verbose_name()}, which can\'t go in this group')
                elif page.slug in taken:
                    problems.append(f'the slug {page.slug} is already used in {group.slug}')
                taken.add(page.slug)
        if problems:
            raise CommandError('Nothing was moved: ' + '; '.join(problems))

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

    def list_the_rest(self, plan):
        moving = [page.pk for pages in plan.values() for page in pages]
        rest = self.home.get_children().exclude(pk__in=moving).exclude(
            slug__in=[*FOLDERS, *STAY_UNDER_HOME]).not_type(Folder)
        if rest:
            self.stdout.write('\nIn no group, so left under Home:')
            for page in rest.specific():
                self.stdout.write(f'  {address(page)}  {page.title}{"" if page.live else " (not live)"}')
