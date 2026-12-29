import logging
import re

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

SENSITIVE_KEY = re.compile(
    r"authoriz|cookie|token|secret|passw|pwd|key|jwt|bearer|sso|csrf|credential|session", re.IGNORECASE
)
MASK = "[Filtered]"


def _mask(value, sso_cookie):
    if isinstance(value, dict):
        return {
            key: MASK if SENSITIVE_KEY.search(str(key)) else _mask(item, sso_cookie)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_mask(item, sso_cookie) for item in value]
    if isinstance(value, str):
        return sso_cookie.sub(rf"\1{MASK}", value)
    return value


def build_event_mask(sso_cookie_name):
    """Mask what the SDK leaves alone: form fields, and values nested inside stack variables."""
    sso_cookie = re.compile(rf"(\b{re.escape(sso_cookie_name)}=)[^;\s'\"]+")

    def mask_event(event, hint):
        request = event.get("request") or {}
        if "data" in request:
            request["data"] = _mask(request["data"], sso_cookie)
        for exception in (event.get("exception") or {}).get("values") or []:
            for frame in (exception.get("stacktrace") or {}).get("frames") or []:
                if "vars" in frame:
                    frame["vars"] = _mask(frame["vars"], sso_cookie)
        return event

    return mask_event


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
            "stack_frame_variables": {
                "mode": "denylist", "terms": ["cookie", sso_cookie_name],
            },
        },
        before_send=build_event_mask(sso_cookie_name),
        **overrides,
    )
