from django.db import migrations, models
from django.db.models import Count


def rename_duplicate_display_names(apps, schema_editor):
    """Keep the oldest role of each name in a locale and rename the others, as 0046 does,
    so the constraint below can't fail a deploy. Each rename prints to the deploy log.
    """
    Role = apps.get_model("snippets", "Role")
    max_length = Role._meta.get_field("display_name").max_length
    duplicated = Role.objects.values("display_name", "locale").annotate(n=Count("pk")).filter(n__gt=1)
    for group in list(duplicated):
        roles = Role.objects.filter(display_name=group["display_name"], locale=group["locale"]).order_by("pk")
        for role in list(roles)[1:]:
            suffix = " (dup %d)" % role.pk
            role.display_name = role.display_name[:max_length - len(suffix)] + suffix
            role.save(update_fields=["display_name"])
            print("[0052 dedupe] renamed snippets.role pk=%s to %r" % (role.pk, role.display_name))


class Migration(migrations.Migration):
    # Non-atomic for the same reason as 0046: PostgreSQL won't add a constraint while
    # triggers from the RunPython step are pending in the transaction.
    atomic = False

    dependencies = [
        ("snippets", "0051_remove_role_unique_role_salesforce_name_per_locale_and_more"),
    ]

    operations = [
        migrations.RunPython(rename_duplicate_display_names, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="role",
            constraint=models.UniqueConstraint(
                fields=("display_name", "locale"), name="unique_role_display_name_per_locale"
            ),
        ),
    ]
