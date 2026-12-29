from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from wagtail.contrib.redirects.models import Redirect
from wagtail.signals import page_unpublished

from global_settings.functions import request_page_invalidation


# On commit, so a lookup can't cache the old answer again in between.
@receiver([post_save, post_delete], sender=Redirect)
@receiver(page_unpublished)
def clear_cloudfront_on_redirect_change(sender, **kwargs):
    transaction.on_commit(request_page_invalidation)
