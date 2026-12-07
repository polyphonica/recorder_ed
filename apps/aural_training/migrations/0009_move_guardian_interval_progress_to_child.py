"""
Until December 2026 the Intervals page never said which child was practising,
so a guardian's children saved their interval progress under the guardian.

For guardians with exactly one child, move that progress (and the session
history) to the child, who is almost certainly the one who practised.
Guardians with several children are left alone: we can't tell whose it is.
"""
from django.db import migrations


def move_to_only_child(apps, schema_editor):
    ChildProfile = apps.get_model('accounts', 'ChildProfile')
    StudentIntervalProgress = apps.get_model('aural_training', 'StudentIntervalProgress')
    AuralTrainingSession = apps.get_model('aural_training', 'AuralTrainingSession')

    guardian_ids = (
        StudentIntervalProgress.objects
        .filter(child_profile__isnull=True, student__profile__is_guardian=True)
        .values_list('student_id', flat=True).distinct()
    )
    for guardian_id in list(guardian_ids):
        children = list(ChildProfile.objects.filter(guardian_id=guardian_id)[:2])
        if len(children) != 1:
            continue
        child = children[0]
        for progress in StudentIntervalProgress.objects.filter(student_id=guardian_id, child_profile__isnull=True):
            # Skip an interval the child already has a record for.
            if StudentIntervalProgress.objects.filter(
                student_id=guardian_id, child_profile=child, interval=progress.interval,
            ).exists():
                continue
            progress.child_profile = child
            progress.save(update_fields=['child_profile'])
        AuralTrainingSession.objects.filter(
            student_id=guardian_id, child_profile__isnull=True,
        ).update(child_profile=child)


class Migration(migrations.Migration):

    dependencies = [
        ('aural_training', '0008_cadence_skills'),
        ('accounts', '0021_userprofile_lesson_formats_and_more'),
    ]

    operations = [
        migrations.RunPython(move_to_only_child, migrations.RunPython.noop),
    ]
