from django import template
from wagtail import blocks
from wagtail.fields import StreamField, RichTextField
from wagtail.rich_text import RichText
from django.db.models import CharField, TextField, URLField

from openstax.middleware import CommonMiddlewareOpenGraphRedirect
from pages.models import Folder

register = template.Library()

# CharBlocks that are link targets rather than prose
ANCHOR_BLOCKS = ('id', 'anchor')


@register.filter
def strip_merge_tags(value):
    return CommonMiddlewareOpenGraphRedirect.strip_placeholders(str(value or ''))


def is_hidden_from_crawlers(value):
    """ Whether a block's rendering_condition rules out a signed-out visitor who
        hasn't sent a form, which is what a crawler is.
    """
    config = value.get('config') if isinstance(value, blocks.StructValue) else None
    for child in config or []:
        if getattr(child, 'block_type', None) == 'rendering_condition' and child.value:
            # pages saved before the multi-select hold a comma-separated string
            conditions = child.value.split(',') if isinstance(child.value, str) else child.value
            return 'role:anonymous' not in [condition.strip() for condition in conditions]
    return False


def extract_content(value, block=None):
    """
    Recursively extract text content from various Wagtail/Django field values.

    This helper is used to normalize content from complex structures such as
    StreamField and StructBlock values into a plain text string.

    Args:
        block:
            The StreamField block ``value`` belongs to, when known. It decides
            where merge tags get their fallback: rich text and plain text do,
            raw HTML and link fields don't.
        value:
            The value to extract text from. This can be:
            - Primitive types such as ``str``, ``int``, or ``float``.
            - Wagtail ``RichText`` objects (from ``wagtail.rich_text``).
            - Iterable values representing StreamField data (e.g. ``StreamValue``,
              ``ListValue`` or plain lists/tuples). Items that look like
              StreamField children (having ``value`` and ``block_type`` attributes)
              are unwrapped via their ``.value`` attribute.
            - Struct-like values (e.g. Wagtail's ``StructValue``) or plain Python
              ``dict`` objects, which are processed by extracting their values
              via the ``.values()`` method and recursively extracting content
              from each value.
            - ``None``, which is treated as empty content.

    Returns:
        str: A string containing the concatenated text content extracted from
        ``value`` and any nested structures. Returns an empty string if no
        textual content is found.

    Example:
        >>> extract_content("Title")
        'Title'
        >>> extract_content(None)
        ''
        >>> extract_content([{"foo": "bar"}, "baz"])
        'bar\nbaz'

    Edge cases:
        - Empty iterables or structures yield an empty string.
        - Unknown object types are converted to text with ``str(value)``.
    """
    if value is None or getattr(block, 'name', None) == 'rendering_condition' or is_hidden_from_crawlers(value):
        return ""

    if isinstance(value, (str, int, float)):
        if isinstance(block, (blocks.CharBlock, blocks.TextBlock)) and block.name not in ANCHOR_BLOCKS:
            return strip_merge_tags(value)
        return str(value)

    # RichText objects
    if isinstance(value, RichText):
        return CommonMiddlewareOpenGraphRedirect.strip_rich_text_placeholders(value.source)

    # Handle StructValue and plain dicts before checking for general iterables.
    # This ensures dict-like objects are processed via their values() method
    # rather than being treated as iterable key sequences.
    # Note: Both Wagtail's StructValue and Python's dict have a values() method.
    if isinstance(value, dict) or (hasattr(value, 'values') and callable(getattr(value, 'values', None))):
        child_blocks = getattr(getattr(value, 'block', None), 'child_blocks', None)
        if child_blocks:
            pairs = [(v, child_blocks.get(name)) for name, v in value.items()]
        else:
            pairs = [(v, None) for v in value.values()]
        parts = []
        for v, child_block in pairs:
            parts.append(extract_content(v, child_block))
        return "\n".join(filter(None, parts))

    # Handle StreamValue / ListValue (lists, tuples, and other iterables)
    # We've already handled dicts above, and we exclude str/bytes here.
    if hasattr(value, '__iter__') and not isinstance(value, (str, bytes)):
        list_child = getattr(getattr(value, 'list_block', None), 'child_block', None)
        parts = []
        for item in value:
            # If it's a StreamChild (has 'value' and 'block_type'), use .value
            if hasattr(item, 'value') and hasattr(item, 'block_type'):
                parts.append(extract_content(item.value, getattr(item, 'block', None)))
            else:
                parts.append(extract_content(item, list_child))
        return "\n".join(filter(None, parts))

    return str(value)

@register.simple_tag(takes_context=True)
def get_page_content(context, page):
    """
    Returns a list of renderable content chunks from the page's fields.
    Checks for StreamField, RichTextField, CharField, and TextField.
    """
    if not page:
        return []

    # Access the specific subclass instance to get all defined fields
    specific_page = page.specific
    content_items = []

    # Get all fields from the model
    fields = specific_page._meta.get_fields()

    for field in fields:
        # Skip internal/relation fields usually not content (simple heuristic)
        if field.name in ['id', 'path', 'depth', 'numchild', 'live', 'has_unpublished_changes',
                          'first_published_at', 'last_published_at', 'go_live_at', 'expire_at',
                          'content_type', 'owner', 'seo_title', 'search_description', 'slug', 'title',
                          'locked', 'locked_at', 'locked_by', 'latest_revision_created_at',
                          'live_revision', 'url_path', 'content_type_id', 'owner_id',
                          'locked_by_id', 'live_revision_id', 'generic_comments', 'wagtail_admin_comments',
                          # form routing settings, which can name unpublished pages
                          'adoption_next_page_rules', 'interest_next_page_rules']:
            continue
        
        # Check field types we want to render
        is_content_field = isinstance(field, (StreamField, RichTextField, CharField, TextField))
        
        if is_content_field:
            try:
                value = getattr(specific_page, field.name)
                if value:
                    try:
                        # Extract text content recursively
                        extracted_text = extract_content(value)
                        if isinstance(field, RichTextField):
                            extracted_text = CommonMiddlewareOpenGraphRedirect.strip_rich_text_placeholders(
                                extracted_text)
                        elif isinstance(field, (CharField, TextField)) and not isinstance(field, URLField):
                            extracted_text = strip_merge_tags(extracted_text)
                        
                        # Determine type for template rendering
                        # Treat StreamField as RichTextField because extract_content returns raw HTML for RichBlocks
                        if isinstance(field, (RichTextField, StreamField)):
                            item_type = 'RichTextField'
                        else:
                            item_type = 'Text'

                        if extracted_text.strip():
                            content_items.append({
                                'name': field.name,
                                'value': extracted_text,
                                'type': item_type
                            })
                    except (TypeError, ValueError) as e:
                        print(f"Error extracting content from field {field.name}: {e}")
            except AttributeError:
                pass

    return content_items


@register.filter
def is_folder(page):
    return page.specific_class is Folder


@register.simple_tag(takes_context=True)
def page_address(context, page):
    """The path visitors use for this page, which often differs from its place in the tree."""
    url_parts = page.specific_deferred.get_url_parts(context.get('request'))
    if not url_parts or url_parts[2] is None:
        return ''
    return url_parts[2].rstrip('/') or '/'
