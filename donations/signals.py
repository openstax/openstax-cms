from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from global_settings.functions import invalidate_cloudfront_caches
from .models import DonationPopup, DonationLink, Fundraiser, SiteBanner


@receiver(post_save, sender=DonationPopup)
def clear_cloudfront_on_donation_popup_save(sender, **kwargs):
    invalidate_cloudfront_caches('donations/donation-popup')


@receiver(post_save, sender=DonationLink)
@receiver(post_delete, sender=DonationLink)
def clear_cloudfront_on_donation_link_change(sender, **kwargs):
    # Deletes change the list endpoint just as much as saves do, and the cached
    # response would otherwise keep serving a URL that no longer exists.
    invalidate_cloudfront_caches('donations/donation-links')


@receiver(post_save, sender=Fundraiser)
def clear_cloudfront_on_fundraiser_save(sender, **kwargs):
    invalidate_cloudfront_caches('donations/fundraiser')


@receiver(post_save, sender=SiteBanner)
def clear_cloudfront_on_site_banner_save(sender, **kwargs):
    invalidate_cloudfront_caches('donations/sitebanner')
