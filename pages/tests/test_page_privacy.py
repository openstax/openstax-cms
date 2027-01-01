from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from wagtail.models import Collection, Page, PageViewRestriction, Site

from pages.models import GeneralPage

INVALIDATE = 'global_settings.signals.request_page_invalidation'
DIALOG_WARNING = 'hides this page from everyone on openstax.org'
PANEL_WARNING = 'Hidden from everyone on openstax.org'


class PagePrivacyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.home = Site.objects.get(is_default_site=True).root_page
        cls.page = cls.home.add_child(instance=GeneralPage(title='Plans', slug='plans', body=[]))
        cls.section = cls.home.add_child(instance=GeneralPage(title='Section', slug='section', body=[]))
        cls.admin = User.objects.create_superuser('admin', password='test')

    def setUp(self):
        self.client.force_login(self.admin)

    def set_privacy(self, **data):
        with patch(INVALIDATE) as invalidate, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse('wagtailadmin_pages:set_privacy', args=[self.page.pk]), data)
        self.assertEqual(response.json()['step'], 'set_privacy_done')
        return invalidate

    def move(self, target, pos):
        with patch(INVALIDATE) as invalidate, self.captureOnCommitCallbacks(execute=True):
            Page.objects.get(pk=self.page.pk).move(target, pos=pos)
        return invalidate

    def test_locking_and_unlocking_clear_the_cache(self):
        self.set_privacy(restriction_type='login').assert_called_once()
        self.assertTrue(PageViewRestriction.objects.filter(page=self.page).exists())
        self.set_privacy(restriction_type='none').assert_called_once()
        self.assertFalse(PageViewRestriction.objects.filter(page=self.page).exists())

    def test_moving_to_another_section_clears_the_cache(self):
        self.move(Page.objects.get(pk=self.section.pk), 'last-child').assert_called_once()

    def test_reordering_does_not_clear_the_cache(self):
        self.move(Page.objects.get(pk=self.section.pk), 'right').assert_not_called()

    def test_locked_page_is_hidden_even_from_a_logged_in_user(self):
        url = f'/apps/cms/api/v2/pages/{self.page.slug}/'
        self.assertEqual(self.client.get(url).status_code, 200)
        PageViewRestriction.objects.create(page=self.page, restriction_type='login')
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_privacy_dialog_warns_for_pages_only(self):
        page = self.client.get(reverse('wagtailadmin_pages:set_privacy', args=[self.page.pk]))
        self.assertIn(DIALOG_WARNING, page.json()['html'])
        self.assertIn('restriction_type', page.json()['html'])
        collection = Collection.get_first_root_node().add_child(name='Files')
        files = self.client.get(reverse('wagtailadmin_collections:set_privacy', args=[collection.pk]))
        self.assertNotIn(DIALOG_WARNING, files.json()['html'])

    def test_editor_shows_the_note_on_a_locked_page(self):
        url = reverse('wagtailadmin_pages:edit', args=[self.page.pk])
        hidden_note = (
            '<div class="w-hidden" data-controller="w-zone" '
            'data-action="w-privacy:changed@document->w-zone#switch" '
            'data-w-zone-inactive-class="w-hidden" data-w-zone-switch-key-value="!isPublic">'
            '<div class="w-help-text">Hidden from everyone on openstax.org, even people who are logged in.</div></div>'
        )
        self.assertContains(self.client.get(url), hidden_note, html=True)
        PageViewRestriction.objects.create(page=self.page, restriction_type='login')
        response = self.client.get(url)
        self.assertContains(response, PANEL_WARNING)
        self.assertNotContains(response, hidden_note, html=True)
