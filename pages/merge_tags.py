"""Merge tags editors can put in page text. os-webview fills them in (helpers/merge-tags.ts)."""
import json
import re
from html import unescape

FIRST_NAME = {'name': 'first_name', 'label': 'First name', 'fallback': 'there'}
LAST_NAME = {'name': 'last_name', 'label': 'Last name', 'fallback': ''}
SCHOOL = {'name': 'school', 'label': 'School', 'fallback': 'your school'}
BOOKS = {'name': 'books', 'label': 'Books', 'fallback': 'OpenStax'}

FORM_HEADING_TAGS = [FIRST_NAME, LAST_NAME, SCHOOL]
FLEX_PAGE_TAGS = FORM_HEADING_TAGS + [BOOKS]

ANY_TAG = re.compile(r'\{\{.*?\}\}', re.DOTALL)
WELL_FORMED = re.compile(r'\{\{\s*(\w+)\s*(?:\|[^{}]*)?\}\}')
# Markup inside a tag splits it, and the site then shows it as typed. A bare or escaped < is only text.
MARKUP = re.compile(r'</?[a-zA-Z][^>]*>')


def panel_attrs(tags):
    """Marks a panel so merge_tags.js offers these tags in the rich text editors inside it."""
    return {'data-merge-tags': json.dumps(tags)}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        # Raw HTML blocks can hold {{ }} of their own, and the site leaves them alone
        if value.get('type') != 'html':
            for item in value.values():
                yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def unusable_tags(value, tags):
    """The {{ }} in a string or raw StreamField value that the site won't fill in, in order."""
    names = {tag['name'] for tag in tags}
    found = {}
    for text in _strings(value):
        for match in ANY_TAG.findall(text):
            tag = WELL_FORMED.fullmatch(unescape(match))
            if tag is None or tag[1] not in names or MARKUP.search(match):
                found[unescape(MARKUP.sub('', match))] = True
    return list(found)
