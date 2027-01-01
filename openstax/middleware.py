import re

from django.http import HttpResponsePermanentRedirect, HttpResponse
from django.core.handlers.base import BaseHandler
from django.middleware.common import CommonMiddleware
from django.utils.html import escape, strip_tags
from django.utils.http import escape_leading_slashes
from django.utils.text import Truncator
from django.conf import settings

from bs4 import BeautifulSoup, NavigableString
from ua_parser import user_agent_parser
from html import unescape
from urllib.parse import unquote, urlsplit, urlunsplit
from wagtail.models import Locale, Page, Site
from wagtail.rich_text import expand_db_html

from api.models import FeatureFlag
from books.models import Book, BookIndex
from openstax.frontend_routes import (
    FORM_PAGE_ROUTES, SLUG_MISMATCHES, STATIC_PAGES, form_headings,
    form_route_heading,
)
from openstax.functions import build_image_url
from news.models import NewsArticle, NewsIndex, PressRelease
from pages.models import (
    Supporters, PrivacyPolicy, K12Subject, Subject, Subjects, RootPage, FlexPage,
)


class CommonMiddlewareAppendSlashWithoutRedirect(CommonMiddleware):
    """ This class converts HttpResponsePermanentRedirect to the common response
        of Django view, without redirect. This is necessary to match status_codes
        for urls like /url?q=1 and /url/?q=1. If you don't use it, you will have 302
        code always on pages without slash.
    """
    response_redirect_class = HttpResponsePermanentRedirect

    def __init__(self, *args, **kwargs):
        # create django request resolver
        self.handler = BaseHandler()

        # prevent recursive includes
        old = settings.MIDDLEWARE
        name = self.__module__ + '.' + self.__class__.__name__
        settings.MIDDLEWARE = [i for i in settings.MIDDLEWARE if i != name]

        self.handler.load_middleware()

        settings.MIDDLEWARE = old
        super().__init__(*args, **kwargs)

    def get_full_path_with_slash(self, request):
        """ Return the full path of the request with a trailing slash appended
            without Exception in Debug mode
        """
        # Prevent construction of scheme relative urls.
        new_path = request.get_full_path(force_append_slash=True)
        new_path = escape_leading_slashes(new_path)
        return new_path

    def process_response(self, request, response):
        response = super().process_response(request, response)

        if isinstance(response, HttpResponsePermanentRedirect):
            # Append the trailing slash and re-dispatch internally instead of
            # redirecting. Django's URL resolver matches on request.path_info,
            # so it must get the slash too: updating only request.path leaves the
            # re-dispatch resolving the original slash-less path, which 404s.
            # (The query string stays in request.GET, so path_info needs none.)
            if not request.path.endswith('/'):
                request.path = request.path + '/'
            if not request.path_info.endswith('/'):
                request.path_info = request.path_info + '/'
            response = self.handler.get_response(request)

        return response


class CommonMiddlewareOpenGraphRedirect(CommonMiddleware):
    OG_USER_AGENTS = {
        'baiduspider', 'bingbot', 'embedly', 'facebookbot', 'facebookexternalhit/1.1',
        'facebookexternalhit', 'facebot', 'google.*snippet', 'googlebot', 'linkedinbot',
        'metadatascraper', 'outbrain', 'pinterest', 'pinterestbot', 'quora', 'quora link preview',
        'rogerbot', 'showyoubot', 'slackbot', 'slackbot-linkexpanding', 'twitterbot', 'vkshare',
        'w3c_validator', 'whatsapp', 'yandex', 'yahoo',
        'gptbot', 'perplexitybot', 'applebot',
        'oai-searchbot', 'claudebot', 'claude-searchbot',
    }

    # ua_parser doesn't resolve these AI crawlers to a stable family
    # (e.g. ChatGPT-User parses as family "com/bot"), so they're matched
    # as raw substrings, mirroring the nginx user-agent map.
    AI_CRAWLER_USER_AGENT_SUBSTRINGS = (
        'chatgpt-user', 'google-extended', 'anthropic-ai', 'claude-web',
        'claude-user', 'perplexity-user',
    )

    # Merge tags in FormHeadings and flex page copy, eg {{first_name|there}},
    # which only the frontend fills in (from the signed-in user's profile).
    PLACEHOLDER_TAG = re.compile(r'\{\{\s*\w+\s*(?:\|([^{}]*))?\}\}')

    # Text inside these isn't prose, and the frontend leaves it alone
    RAW_TEXT_TAGS = ['script', 'style', 'noscript', 'iframe', 'xmp', 'noembed', 'noframes', 'plaintext']

    # Rich-text tags that end a run of prose. Only block-level ones and <br>:
    # substituting every tag would put a space before the '.' after a link.
    BLOCK_BOUNDARY = re.compile(
        r'</(?:p|div|li|ul|ol|h[1-6]|blockquote|figure|figcaption|table|tr|td|th)>'
        r'|<(?:br|hr)\s*/?>',
        re.IGNORECASE,
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request, *args, **kwargs):
        if 'HTTP_USER_AGENT' in request.META:
            raw_user_agent = request.META['HTTP_USER_AGENT']
            user_agent = user_agent_parser.ParseUserAgent(raw_user_agent)
            is_og_user_agent = user_agent['family'].lower() in self.OG_USER_AGENTS or any(
                substring in raw_user_agent.lower() for substring in self.AI_CRAWLER_USER_AGENT_SUBSTRINGS
            )
            if is_og_user_agent:
                url_path = unquote(request.path_info.rstrip('/'))
                full_url = unquote(request.build_absolute_uri())
                page_slug = "home" if url_path == '' else url_path.rsplit('/', 1)[-1]

                if self.redirect_path_found(url_path):
                    route = url_path.lstrip('/')

                    # Routes osweb serves from the SPA with no CMS page of
                    # their own -- see openstax.frontend_routes.
                    response = self.frontend_only_response(route, full_url)
                    if response:
                        return response

                    # A top-level osweb URL can differ from the slug of the CMS
                    # page it renders. Only remap a whole path: a blog post
                    # slugged 'press' must not resolve to the press page.
                    was_remapped = False
                    if route == page_slug and page_slug in SLUG_MISMATCHES:
                        page_slug = SLUG_MISMATCHES[page_slug]
                        was_remapped = True

                    page = self.get_page(url_path, page_slug, was_remapped)
                    if page:
                        instance = page[0]
                        # answer-engine crawlers don't execute JS and can only cite
                        # what's in the raw HTML, so FlexPages serve their full
                        # content-bearing template
                        if isinstance(instance, FlexPage):
                            return instance.serve(request).render()
                        template = self.build_template(
                            instance, full_url, was_remapped, request)
                        return HttpResponse(template)

                    page = self.page_below_a_section(route)
                    if page:
                        return page.serve(request).render()
        return self.get_response(request)

    def get_page(self, url_path, page_slug, was_remapped=False):
        # Whatever this returns is rendered straight to the crawler, so every
        # branch goes through live_public(). Only the lookups added for the
        # mismatch map and the blog index are also pinned to the default
        # locale; doing that to the older routes would change which page a
        # crawler gets today, which is a separate decision from keeping
        # drafts and restricted pages out.
        if '/details/books/' in url_path:
            return self.live_public(Book.objects).filter(slug=page_slug)
        elif url_path == '/blog':
            # The blog index, not a post. url_path has already had its trailing
            # slash stripped, so the '/blog/' test below can never match it --
            # which left the index 404ing even though sitemap.xml advertises it.
            #
            # Narrowed rather than .all(): the caller serves whatever comes back
            # first, so an unpublished index or the es one could be served in
            # place of the live English page this route is for.
            return self.live_public(NewsIndex.objects).filter(
                locale=Locale.get_default()
            )
        elif '/blog/' in url_path:
            return self.live_public(NewsArticle.objects).filter(slug=page_slug)
        elif url_path.startswith('/press/'):
            return self.live_public(PressRelease.objects).filter(slug=page_slug)
        elif '/privacy' in url_path:
            return self.live_public(PrivacyPolicy.objects).filter(
                slug='privacy-policy')
        elif '/k12' in url_path:
            slug = 'k12-' + page_slug
            return (self.live_public(K12Subject.objects).filter(slug=slug)
                    or self.live_public(FlexPage.objects).filter(slug=slug))
        elif '/subjects' in url_path:
            flag = FeatureFlag.objects.filter(name='new_subjects')
            if flag[0].feature_active:
                if page_slug == 'subjects':
                    page_slug = 'new-subjects'
                    return self.live_public(Subjects.objects).filter(
                        slug=page_slug)
                else:
                    return self.live_public(Subject.objects).filter(
                        slug=page_slug + '-books')
            else:
                return self.live_public(BookIndex.objects).filter(
                    slug='subjects')
        else:
            return self.page_by_slug(page_slug, was_remapped)

    def page_below_a_section(self, route):
        """ The page whose address is /<slug> though it sits deeper in the tree.

            Wagtail finds pages by their place in the tree, so it would 404.
            Pages directly under the home page are left to Wagtail.
        """
        site = Site.objects.filter(is_default_site=True).select_related('root_page').first()
        if not site or not route or '/' in route:
            return None
        pages = self.live_public(Page.objects).filter(
            slug=route, locale=Locale.get_default(), depth__gt=site.root_page.depth + 1,
        ).descendant_of(site.root_page)
        for page in pages.specific():
            url_parts = page.get_url_parts()
            if url_parts and url_parts[2].rstrip('/') == f'/{route}':
                return page
        return None

    def frontend_only_response(self, route, full_url):
        """ Crawler snapshot for a route osweb serves from the SPA with no CMS
            page of its own. Returns None if `route` isn't one of them, so the
            caller falls through to the normal page lookup.
        """
        if route in FORM_PAGE_ROUTES:
            headings = form_headings()
            heading = form_route_heading(headings, route)
            # No copy to build a snapshot from, so fall through rather than
            # serve empty tags. sitemap_routes() applies the same test, so a
            # route in this state isn't advertised either.
            if not heading:
                return None
            return HttpResponse(
                self.build_form_page_template(headings, heading, route, full_url))

        if route in STATIC_PAGES:
            snapshot = STATIC_PAGES[route]
            # Title and description only: see STATIC_PAGES for why none of
            # these routes carries a body.
            return HttpResponse(self.build_snapshot(
                snapshot['title'], snapshot['description'], full_url))

        return None

    def build_form_page_template(self, headings, heading, route, full_url):
        # `heading` comes from form_route_heading(), i.e. always the logged-out
        # field -- a crawler is never signed in, and the logged-in variants are
        # the ones that carry {{first_name}} tags.
        heading = self.strip_placeholders(heading)
        description_html = self.strip_rich_text_placeholders(expand_db_html(
            getattr(headings, '{}_intro_description'.format(route), '') or ''
        ))

        return self.build_snapshot(
            heading,
            self.meta_description(description_html),
            full_url,
            # emitted as markup, not text, so answer engines get real prose and
            # the internal /adoption <-> /interest links survive as anchors
            body=description_html,
            image_url=self.image_url(headings.promote_image),
        )

    @classmethod
    def strip_placeholders(cls, text):
        """ Replace each {{tag|fallback}} with its fallback, or with nothing.
            Nothing fills tags in here, so one left in place would be published
            verbatim to a crawler.
        """
        return cls.PLACEHOLDER_TAG.sub(lambda tag: (tag.group(1) or '').strip(), text)

    @classmethod
    def strip_rich_text_placeholders(cls, html):
        """ strip_placeholders() for markup: only text is rewritten, so tags in
            attributes and link targets stay as written.
        """
        if not cls.PLACEHOLDER_TAG.search(html):
            return html
        soup = BeautifulSoup(html, 'html.parser')
        changed = False
        for node in soup.find_all(string=cls.PLACEHOLDER_TAG):
            # exact type: comments and script or style bodies are subclasses
            if type(node) is NavigableString and not node.find_parent(cls.RAW_TEXT_TAGS):
                node.replace_with(cls.strip_placeholders(node))
                changed = True
        return str(soup) if changed else html

    @classmethod
    def meta_description(cls, rich_text, limit=155):
        """ Flatten rich text into a meta description.

            Block boundaries become spaces first: strip_tags() just deletes the
            tags, so two paragraphs would run together as
            "...adopted!Not using OpenStax yet?" -- a coined word in the one
            sentence search results actually show.

            strip_tags leaves entities alone (&#x27;), so they're unescaped here
            to stop build_snapshot's escape() double-encoding them into
            &amp;#x27;. Plain CharField copy must not go through this.
        """
        spaced = cls.BLOCK_BOUNDARY.sub(' ', rich_text)
        text = ' '.join(unescape(strip_tags(spaced)).split())
        return Truncator(text).chars(limit)

    def build_snapshot(self, title, description, full_url, body='', image_url=''):
        """ Snapshot for a route with no CMS page to hand to build_template.

            Everything landing in an attribute is escaped. `body` is trusted
            CMS rich text and is emitted as markup on purpose.
        """
        # canonical and og:url point at the clean URL so query-string
        # variants consolidate their signal onto one page
        page_url = escape(full_url.split('?', 1)[0].rstrip('/'))
        title = escape(title)
        description = escape(description)
        image_url = escape(image_url)
        return f'''<!DOCTYPE html>
            <html>
            <head>
                <meta charset="utf-8">
                <title>{title}</title>
                <meta name="description" content="{description}">
                <link rel="canonical" href="{page_url}">
                <meta property="og:url" content="{page_url}">
                <meta property="og:type" content="website">
                <meta property="og:site_name" content="OpenStax">
                <meta property="og:title" content="{title}">
                <meta property="og:description" content="{description}">
                <meta property="og:image" content="{image_url}">
                <meta property="og:image:alt" content="OpenStax: {title}">
                <meta name="twitter:card" content="summary_large_image">
                <meta name="twitter:site" content="@OpenStax">
                <meta name="twitter:title" content="{title}">
                <meta name="twitter:description" content="{description}">
                <meta name="twitter:image" content="{image_url}">
                <meta name="twitter:image:alt" content="OpenStax">
            </head>
            <body>{body}</body>
            </html>'''

    def build_template(self, page, page_url, was_remapped=False, request=None):
        # canonical and og:url point at the clean URL so query-string
        # variants consolidate their signal onto one page
        page_url = page_url.split('?', 1)[0].rstrip('/')
        if was_remapped:
            # The request arrived on an osweb alias, and the alias is not
            # always the canonical URL: /openstax-ally-technology-partner-
            # program serves that page too, and is the one to keep. Point the
            # alias at the page's own URL so the two consolidate instead of
            # competing for the same content. Where the page reports the alias
            # itself -- institutional-partnership does, via
            # PAGE_ROUTES_BY_SLUG -- this changes nothing.
            #
            # Only the path is taken from the page. The host stays the one the
            # request came in on, so a non-production site can't emit a
            # canonical pointing at the default site's hostname.
            url_parts = page.get_url_parts(request)
            if url_parts:
                requested = urlsplit(page_url)
                page_url = urlunsplit((
                    requested.scheme, requested.netloc,
                    url_parts[2].rstrip('/'), '', '',
                ))
        # promote_image is a RootPage field, and SLUG_MISMATCHES can land on a
        # plain Page (institutional-partnership is a pages.InstitutionalPartnership)
        image_url = self.image_url(getattr(page, 'promote_image', None))
        # Use seo_title if available, otherwise fall back to title. The <title>
        # uses it too: pages/templates/page.html has always rendered
        # seo_title|default:page.title, so a crawler served this snapshot
        # instead of that template was the only visitor losing the editor's
        # chosen title.
        display_title = self.strip_placeholders(page.seo_title if page.seo_title else page.title)
        # Escaped for the same reason build_snapshot escapes: these are CMS
        # strings going into attributes, and a quote in one would end the
        # attribute early.
        display_title = escape(display_title)
        description = escape(self.strip_placeholders(page.search_description))
        page_url = escape(page_url)
        image_url = escape(image_url)
        return f'''<!DOCTYPE html>
            <html>
            <head>
                <meta charset="utf-8">
                <title>{display_title}</title>
                <meta name="description" content="{description}">
                <link rel="canonical" href="{page_url}">
                <meta property="og:url" content="{page_url}">
                <meta property="og:type" content="article">
                <meta property="og:title" content="{display_title}">
                <meta property="og:description" content="{description}">
                <meta property="og:image" content="{image_url}">
                <meta property="og:image:alt" content="OpenStax: {display_title}">
                <meta name="twitter:card" content="summary_large_image">
                <meta name="twitter:site" content="@OpenStax">
                <meta name="twitter:title" content="{display_title}">
                <meta name="twitter:description" content="{description}">
                <meta name="twitter:image" content="{image_url}">
                <meta name="twitter:image:alt" content="OpenStax">
            </head>
            <body></body>
            </html>'''

    def redirect_path_found(self, url_path):
        return any(substring in url_path for substring in ['/blog/', '/details/books/', '/foundation', '/privacy', '/subjects', '']) or '/k12' in url_path

    def image_url(self, image):
        return build_image_url(image) or ''

    @staticmethod
    def live_public(manager):
        """ Published pages a signed-out visitor may read.

            Anything this middleware selects is rendered straight to the
            crawler, bypassing the routing and restriction checks Wagtail would
            normally apply -- so the queryset has to do that job itself. live()
            drops drafts and unpublished pages; public() drops pages behind a
            view restriction.
        """
        return manager.live().public()

    def page_by_slug(self, page_slug, was_remapped=False):
        if page_slug == 'supporters':
            # Reached as /supporters and, through SLUG_MISMATCHES, as
            # /foundation. Either way the result is served directly, so it has
            # to be filtered like the other lookups here: .all() would hand a
            # crawler a draft, a view-restricted page, or the es copy.
            return self.live_public(Supporters.objects).filter(
                locale=Locale.get_default()
            )
        if page_slug == 'home':
            return self.live_public(RootPage.objects).filter(locale=1)
        # Only for a path SLUG_MISMATCHES actually remapped, where the osweb URL
        # differs from where the page sits in the tree -- so Wagtail's own
        # routing can't serve it and falling through would 404. Every other
        # path keeps falling through to Wagtail, which serves the page's full
        # template rather than a bare meta snapshot.
        #
        # Testing the slug alone wasn't enough: /news and /institutional-
        # partnership match it when requested directly, and both are 301s in
        # production (to /blog and /higher-education). Answering them here
        # short-circuits RedirectMiddleware, so a crawler got a 200 snapshot of
        # a page that had deliberately been moved -- competing with the URL it
        # was moved to.
        if was_remapped:
            # live() alone isn't enough: this result is served directly, so it
            # never reaches Wagtail's view-restriction check. public() is what
            # keeps a restricted page from becoming crawler-readable here.
            return self.live_public(Page.objects).filter(
                slug=page_slug, locale=Locale.get_default()
            ).specific()
        return None
