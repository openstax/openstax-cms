import io
import json
import logging
from wsgiref.util import setup_testing_defaults

import sentry_sdk
from django.core.wsgi import get_wsgi_application
from django.http import HttpResponse
from django.test import SimpleTestCase, override_settings
from django.urls import path
from sentry_sdk.transport import Transport

from shared.sentry import init_sentry


def crash(request):
    password = "".join(["local", "-secret"])  # noqa: F841
    raise ValueError("boom")


def log_error(request):
    try:
        raise ValueError("handled")
    except ValueError:
        logging.getLogger("shared.test_sentry").exception("logged failure")
    return HttpResponse("ok")


urlpatterns = [path("crash/", crash), path("log/", log_error)]


class RecordingTransport(Transport):
    events = []

    def capture_envelope(self, envelope):
        self.events.extend(
            item.payload.json for item in envelope.items if item.type == "event"
        )


@override_settings(ROOT_URLCONF="shared.test_sentry", MIDDLEWARE=[])
class SentryTests(SimpleTestCase):
    def setUp(self):
        RecordingTransport.events = []
        init_sentry(
            "https://key@sentry.invalid/1", "test", "oxa", transport=RecordingTransport
        )
        self.addCleanup(sentry_sdk.get_global_scope().set_client, None)

    def request(self, url, body=b"", query=""):
        environ = {}
        setup_testing_defaults(environ)
        environ.update({
            "REQUEST_METHOD": "POST",
            "PATH_INFO": url,
            "QUERY_STRING": query,
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(body)),
            "HTTP_COOKIE": "oxa=cookie-secret; theme=dark",
            "wsgi.input": io.BytesIO(body),
        })
        # The WSGI entry point, because the test client skips the layer where
        # Sentry attaches cookies and headers.
        response = get_wsgi_application()(environ, lambda *args, **kwargs: None)
        list(response)
        response.close()
        [event] = RecordingTransport.events
        return event

    def test_secrets_are_masked_and_other_values_kept(self):
        body = json.dumps({"email": "a@example.org", "nested": [{"password": "body-secret"}]})

        event = self.request("/crash/", body.encode(), "token=query-secret&page=2")

        self.assertNotIn("-secret", json.dumps(event["request"]))
        self.assertEqual(event["request"]["data"]["email"], "a@example.org")
        self.assertEqual(event["request"]["cookies"]["theme"], "dark")
        frame = event["exception"]["values"][-1]["stacktrace"]["frames"][-1]
        self.assertIn("Filtered", frame["vars"]["password"])

    def test_logged_exceptions_are_reported(self):
        event = self.request("/log/")

        self.assertEqual(event["logentry"]["message"], "logged failure")
