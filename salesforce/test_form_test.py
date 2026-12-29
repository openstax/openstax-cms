from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from api.models import WebviewSettings
from salesforce import form_test
from salesforce.models import FormTestSubmission, SalesforceForms

LIVE = 'https://www2.openstax.org/l/218812/2022-06-14/live'
FORMS_API = '/apps/cms/api/salesforce/forms/?format=json'
SETTINGS_API = '/apps/cms/api/webview-settings/'
RENEWAL = '/apps/cms/api/salesforce/form-test/renewal/'


class FormAddressTests(TestCase):
    def setUp(self):
        SalesforceForms.objects.create(
            oid='oid', posting_url='https://test.salesforce.com/lead', adoption_form_posting_url=LIVE,
            interest_form_posting_url=LIVE, tech_scout_form_posting_url=LIVE,
        )
        WebviewSettings.objects.create(name='renewalEndpoint', value=LIVE)
        WebviewSettings.objects.create(name='gatedContentEndpoint', value=LIVE)
        WebviewSettings.objects.create(name='mapboxPK', value='pk')

    def _addresses(self):
        saved = {item['name']: item['value'] for item in self.client.get(SETTINGS_API).json()['settings']}
        return self.client.get(FORMS_API).json()[0], saved

    @override_settings(FORM_TEST_RECEIVER=True, HOST_LINK='https://dev.openstax.org')
    def test_live_addresses_are_never_published_where_the_receiver_is_on(self):
        forms, saved = self._addresses()
        self.assertNotIn(LIVE, [*forms.values(), *saved.values()])
        self.assertEqual(saved['renewalEndpoint'], f'https://dev.openstax.org{RENEWAL}')
        self.assertEqual(forms['posting_url'], 'https://test.salesforce.com/lead')
        self.assertEqual(saved['mapboxPK'], 'pk')

    @override_settings(FORM_TEST_RECEIVER=True, HOST_LINK='')
    def test_each_published_address_accepts_a_post(self):
        forms, saved = self._addresses()
        for key, form in {**form_test.WEBVIEW_SETTINGS, **form_test.SALESFORCE_FORMS}.items():
            url = {**forms, **saved}[key]
            self.assertEqual(self.client.post(url, {'email': 'a@example.com'}).status_code, 200)
            self.assertEqual(FormTestSubmission.objects.first().form, form)

    @override_settings(FORM_TEST_RECEIVER=False)
    def test_saved_addresses_are_published_where_it_is_off(self):
        forms, saved = self._addresses()
        self.assertEqual(forms['adoption_form_posting_url'], LIVE)
        self.assertEqual(saved['renewalEndpoint'], LIVE)
        self.assertNotIn('contactEndpoint', saved)


@override_settings(FORM_TEST_RECEIVER=True)
class ReceiverTests(TestCase):
    def test_records_the_post_and_shows_it_escaped(self):
        response = self.client.post(RENEWAL, {'email': '<b>a</b>', 'subject_interest': ['Biology', 'Physics']})

        self.assertContains(response, '&lt;b&gt;a&lt;/b&gt;')
        self.assertNotIn('X-Frame-Options', response)
        self.assertEqual(FormTestSubmission.objects.get().fields,
                         {'email': '<b>a</b>', 'subject_interest': ['Biology', 'Physics']})

    def test_returns_the_visitor_to_our_own_sites_only(self):
        for url in ('https://openstax.org/x', 'https://dev.openstax.org/x', 'http://localhost:3000/x'):
            response = self.client.post(RENEWAL, {'success_location': url})
            self.assertRedirects(response, url, fetch_redirect_response=False)
        for url in ('https://evil.com', 'https://evilopenstax.org', 'https://openstax.org@evil.com',
                    '//evil.com', 'javascript:alert(1)', 'http://[bad',
                    'https://evil.com\\@openstax.org', 'http://openstax.org'):
            self.assertEqual(self.client.post(RENEWAL, {'success_location': url}).status_code, 200, url)

    def test_limits_what_is_kept(self):
        with self.subTest('long values and NULs'):
            self.client.post(RENEWAL, {'email': 'a\x00' + 'b' * 9000})
            self.assertEqual(len(FormTestSubmission.objects.get().fields['email']), form_test.MAX_LENGTH)
        first = FormTestSubmission.objects.get()
        FormTestSubmission.objects.bulk_create(
            FormTestSubmission(form='renewal', fields={}) for _ in range(form_test.MAX_SUBMISSIONS)
        )
        self.client.post(RENEWAL, {})
        self.assertEqual(FormTestSubmission.objects.count(), form_test.MAX_SUBMISSIONS)
        self.assertFalse(FormTestSubmission.objects.filter(pk=first.pk).exists())

    def test_a_deleted_submission_does_not_push_out_an_older_one(self):
        submissions = FormTestSubmission.objects.bulk_create(
            FormTestSubmission(form='renewal', fields={}) for _ in range(form_test.MAX_SUBMISSIONS)
        )
        submissions[200].delete()
        self.client.post(RENEWAL, {})
        self.assertEqual(FormTestSubmission.objects.count(), form_test.MAX_SUBMISSIONS)

    def test_records_a_form_that_submits_with_get(self):
        response = self.client.get(RENEWAL.replace('renewal', 'gated-content'), {'email': 'a@example.com'})

        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(FormTestSubmission.objects.get().fields, {'email': 'a@example.com'})

    def test_records_a_multipart_form(self):
        self.client.post(RENEWAL.replace('renewal', 'contact'), {'subject': 'General'})
        self.assertEqual(FormTestSubmission.objects.get().fields, {'subject': 'General'})

    def test_refuses_unknown_forms(self):
        self.assertEqual(self.client.post(RENEWAL.replace('renewal', 'other')).status_code, 404)

    def test_works_without_a_csrf_token(self):
        client = self.client_class(enforce_csrf_checks=True)
        self.assertEqual(client.post(RENEWAL, {}).status_code, 200)

    @override_settings(FORM_TEST_RECEIVER=False)
    def test_is_missing_where_it_is_off(self):
        self.assertEqual(self.client.post(RENEWAL, {'email': 'a'}).status_code, 404)
        self.assertFalse(FormTestSubmission.objects.exists())

    def test_staff_can_read_submissions(self):
        self.client.force_login(get_user_model().objects.create_superuser('admin', 'a@example.com', 'x'))
        self.client.post(RENEWAL, {'email': 'tester@example.com'})
        page = '/django-admin/salesforce/formtestsubmission/'
        self.assertContains(self.client.get(page), 'tester@example.com')
        self.assertContains(self.client.get(f'{page}{FormTestSubmission.objects.get().pk}/change/'), 'tester@example.com')
