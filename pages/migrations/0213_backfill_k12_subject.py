from django.db import migrations


def link_pages_to_subjects(apps, schema_editor):
    """Link each K12 page to the snippet it used to find by title.

    Saved revisions need the link too: the editor opens the latest revision, and
    one without it would show an empty subject. Titles with no matching snippet
    are left blank for an editor to fill in.
    """
    K12SubjectPage = apps.get_model('pages', 'K12Subject')
    K12SubjectSnippet = apps.get_model('snippets', 'K12Subject')
    Revision = apps.get_model('wagtailcore', 'Revision')

    subject_ids = {
        (locale_id, name): pk
        for pk, locale_id, name in K12SubjectSnippet.objects.values_list('pk', 'locale_id', 'name')
    }
    for page in K12SubjectPage.objects.all():
        page_subject_id = subject_ids.get((page.locale_id, page.title))
        if page_subject_id:
            K12SubjectPage.objects.filter(pk=page.pk).update(k12_subject_id=page_subject_id)

        revisions = Revision.objects.filter(
            object_id=str(page.pk),
            base_content_type__app_label='wagtailcore',
            base_content_type__model='page',
        )
        for revision in revisions:
            subject_id = subject_ids.get((page.locale_id, revision.content.get('title')), page_subject_id)
            if subject_id and not revision.content.get('k12_subject'):
                revision.content['k12_subject'] = subject_id
                revision.save(update_fields=['content'])


class Migration(migrations.Migration):

    dependencies = [
        ('pages', '0212_k12subject_k12_subject'),
    ]

    operations = [
        migrations.RunPython(link_pages_to_subjects, migrations.RunPython.noop),
    ]
