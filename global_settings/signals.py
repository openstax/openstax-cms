from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from wagtail.models import PageViewRestriction
from wagtail.signals import page_published, post_page_move

from .functions import invalidate_cloudfront_caches, request_page_invalidation
from .models import EmergencyMessaging, Footer, GiveToday


def clear_cloudfront_on_page_publish(sender, **kwargs):
    request_page_invalidation()


page_published.connect(clear_cloudfront_on_page_publish)


# Without this, a page that was public stays readable from the cache after it is locked.
# On commit, so a request can't cache the old answer again in between.
@receiver([post_save, post_delete], sender=PageViewRestriction)
def clear_cloudfront_on_page_lock_change(sender, **kwargs):
    transaction.on_commit(request_page_invalidation)


# A page takes on the locks of the section it is moved into.
@receiver(post_page_move)
def clear_cloudfront_on_page_move(sender, parent_page_before, parent_page_after, **kwargs):
    if parent_page_before.pk != parent_page_after.pk:
        transaction.on_commit(request_page_invalidation)


# These functions clear caches on non-page models that drive content on the website
@receiver(post_save, sender=EmergencyMessaging)
def clear_cloudfront_on_emergency_save(sender, **kwargs):
    invalidate_cloudfront_caches('emergency')


@receiver(post_save, sender=Footer)
def clear_cloudfront_on_footer_save(sender, **kwargs):
    invalidate_cloudfront_caches('footer')


@receiver(post_save, sender=GiveToday)
def clear_cloudfront_on_give_save(sender, **kwargs):
    invalidate_cloudfront_caches('give-today')
