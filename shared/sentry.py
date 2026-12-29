import logging
import re

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

SENSITIVE_KEY = re.compile(
    r"authoriz|token|secret|passw|pwd|key|jwt|bearer|sso|csrf|credential|session", re.IGNORECASE
)
MASK = "[Filtered]"


def _mask(value):
    if isinstance(value, dict):
        return {
            key: MASK if SENSITIVE_KEY.search(str(key)) else _mask(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_mask(item) for item in value]
    return value


def mask_request_body(event, hint):
    """The SDK masks cookies, headers and query strings, but not form fields."""
    request = event.get("request") or {}
    if "data" in request:
        request["data"] = _mask(request["data"])
    return event


def init_sentry(dsn, environment, sso_cookie_name, **overrides):
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        traces_sample_rate=0.4,
        integrations=[
            DjangoIntegration(),
            # Off unless listed. Without event_level, logger.exception() calls never reach Sentry.
            LoggingIntegration(level=None, event_level=logging.ERROR),
        ],
        data_collection={
            "cookies": {"mode": "denylist", "terms": [sso_cookie_name]},
            "stack_frame_variables": {"mode": "denylist"},
        },
        before_send=mask_request_body,
        **overrides,
    )
