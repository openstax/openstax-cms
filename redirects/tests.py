from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Site

from news.models import NewsArticle, NewsIndex
from pages.models import FlexPage, GeneralPage, RootPage


class RedirectFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('redirectadmin', 'r@openstax.org', 'pw')
        top = Site.objects.get(is_default_site=True).root_page
        cls.home = top.add_child(instance=RootPage(title='Home', slug='openstax-homepage'))
        site = Site.objects.get(is_default_site=True)
        site.root_page = cls.home
        site.save()
        cls.about = cls.home.add_child(instance=GeneralPage(title='About us', slug='about', body=[]))
        cls.draft = cls.home.add_child(
            instance=GeneralPage(title='Draft', slug='draft', body=[], live=False)
        )
        cls.home.add_child(instance=FlexPage(title='Algebra', slug='k12-algebra', layout=[], body=[]))
        blog = cls.home.add_child(instance=NewsIndex(title='Blog', slug='openstax-news'))
        blog.add_child(instance=NewsArticle(
            title='A post', slug='a-post', date='2026-12-01', heading='A post', author='OpenStax', body=[],
        ))

    def setUp(self):
        self.client.force_login(self.admin)

    def submit(self, old_path, redirect=None, **data):
        url = (
            reverse('wagtailredirects:edit', args=[redirect.pk]) if redirect
            else reverse('wagtailredirects:add')
        )
        return self.client.post(url, {
            'old_path': old_path, 'redirect_link': 'https://example.com/', **data,
        })

    def assertRejected(self, response, message):
        self.assertEqual(response.status_code, 200)
        self.assertIn(message, str(response.context['form'].errors))

    def test_both_forms_explain_the_address(self):
        redirect = Redirect.add_redirect('/old', 'https://example.com/')
        for url in (
            reverse('wagtailredirects:add'),
            reverse('wagtailredirects:edit', args=[redirect.pk]),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, 'Only short links have their clicks counted.')
                self.assertContains(response, 'wagtailadmin/js/page-chooser.js')

    def test_unused_addresses_are_accepted(self):
        for path in ('/old-page', '/l/about', '/blog/old-post', '/draft', '/k12/old-subject',
            '/details/books/old-book', '/no-page/below', '/books'):
            with self.subTest(path=path):
                self.assertRedirects(self.submit(path), reverse('wagtailredirects:index'))
                self.assertTrue(Redirect.objects.filter(old_path=path).exists())

    def test_addresses_of_live_pages_are_rejected(self):
        for path in (
            '/', '/about', '/about/', 'https://openstax.org/about', '/about?a=1',
            '/blog', '/blog/a-post', '/k12/algebra',
            # os-webview shows a page below its address and at its plain slug too
            '/about/team', '/k12-algebra', '/k12-algebra/unit-1', '/a-post',
        ):
            with self.subTest(path=path):
                self.assertRejected(self.submit(path), 'see the live page')
        self.assertFalse(Redirect.objects.exists())

    def test_website_pages_outside_the_cms_are_rejected(self):
        for path in (
            '/adoption', '/adoption/old', '/separatemap', '/renewal-form', '/campaign',
            '/confirmation', '/privacy', '/errata/1', '/general/old', '/blog/latest',
            '/blog/explore/subjects/Math', '/details', '/details/old-book', '/books/old-book',
            '/press',
        ):
            with self.subTest(path=path):
                self.assertRejected(self.submit(path), 'already has a page at this address')

    def test_only_the_chosen_site_is_checked(self):
        other_home = self.home.get_parent().add_child(
            instance=RootPage(title='Other', slug='other-home')
        )
        other = Site.objects.create(hostname='other.example.com', root_page=other_home)
        other_home.add_child(instance=GeneralPage(title='Theirs', slug='theirs', body=[]))
        ours = Site.objects.get(is_default_site=True)

        self.assertRejected(self.submit('/about', site=ours.pk), 'see the live page')
        self.assertRejected(self.submit('/theirs', site=other.pk), 'see the live page')
        self.assertRejected(self.submit('/theirs'), 'see the live page')
        self.submit('/about', site=other.pk)
        self.submit('/theirs', site=ours.pk)
        self.assertEqual(
            set(Redirect.objects.values_list('old_path', 'site_id')),
            {('/about', other.pk), ('/theirs', ours.pk)},
        )

    def test_edit_is_checked_too(self):
        redirect = Redirect.add_redirect('/old', 'https://example.com/')
        self.assertRejected(self.submit('/about', redirect), 'see the live page')
        self.assertRedirects(
            self.submit('/older', redirect), reverse('wagtailredirects:index')
        )
        redirect.refresh_from_db()
        self.assertEqual(redirect.old_path, '/older')

    def test_a_destination_is_required(self):
        self.assertRejected(self.submit('/old', redirect_link=''), 'Choose a page or enter a URL')

    def test_a_page_is_a_destination(self):
        self.submit('/old', redirect_link='', redirect_page=self.about.pk)
        self.assertEqual(Redirect.objects.get().redirect_page_id, self.about.pk)

    def test_site_name_is_dropped_from_the_address(self):
        for typed in ('openstax.org/l/one', 'www.openstax.org/l/two', '/openstax.org/l/three'):
            self.submit(typed)
        self.assertEqual(
            set(Redirect.objects.values_list('old_path', flat=True)), {'/l/one', '/l/two', '/l/three'}
        )

    def test_renaming_a_page_still_creates_its_redirect(self):
        Site.clear_site_root_paths_cache()
        with self.captureOnCommitCallbacks(execute=True):
            self.about.slug = 'about-openstax'
            self.about.save_revision().publish()
        self.assertTrue(Redirect.objects.filter(old_path='/about').exists())
