from django.db import models


class ShortLinkClicks(models.Model):
    """How many times people followed a /l/ or /r/ link on one day."""

    redirect = models.ForeignKey(
        'wagtailredirects.Redirect', on_delete=models.CASCADE, related_name='click_counts'
    )
    date = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['redirect', 'date'], name='one_click_count_per_day'),
        ]
