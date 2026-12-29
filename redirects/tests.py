from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class AddRedirectViewTests(TestCase):
    def test_add_page_renders_with_the_path_format_reminder(self):
        self.client.force_login(
            User.objects.create_superuser("redirectadmin", "r@openstax.org", "pw")
        )

        response = self.client.get(reverse("wagtailredirects:add"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You need to format Redirect From with /l/")
        self.assertContains(response, "wagtailadmin/js/page-chooser.js")
