"""
Teachers already on the platform shouldn't be asked to set up from scratch by
the new setup checklist:
- lesson_formats is filled from their most recent teacher application
- teachers who already have lessons are marked as having chosen how students
  book (calendar or requests), whatever they use today
"""
from django.db import migrations

FORMATS = {
    frozenset({'online'}): 'online',
    frozenset({'in_person'}): 'in_person',
    frozenset({'online', 'in_person'}): 'both',
}


def backfill(apps, schema_editor):
    UserProfile = apps.get_model('accounts', 'UserProfile')
    TeacherApplication = apps.get_model('teacher_applications', 'TeacherApplication')
    Settings = apps.get_model('scheduling', 'TeacherAvailabilitySettings')
    Lesson = apps.get_model('lessons', 'Lesson')

    for profile in UserProfile.objects.filter(is_teacher=True, lesson_formats=''):
        application = (
            TeacherApplication.objects.filter(user_id=profile.user_id, status='approved')
            .order_by('-created_at').first()
        )
        if application and application.teaching_formats:
            chosen = frozenset(f.strip() for f in application.teaching_formats.split(',') if f.strip())
            if chosen in FORMATS:
                profile.lesson_formats = FORMATS[chosen]
                profile.save(update_fields=['lesson_formats'])

    teacher_ids = (
        Lesson.objects.filter(teacher__profile__is_teacher=True).values_list('teacher_id', flat=True).distinct()
    )
    for teacher_id in teacher_ids:
        settings, _ = Settings.objects.get_or_create(teacher_id=teacher_id)
        if not settings.booking_method_confirmed:
            settings.booking_method_confirmed = True
            settings.save(update_fields=['booking_method_confirmed'])


class Migration(migrations.Migration):

    dependencies = [
        ('scheduling', '0003_teacheravailabilitysettings_booking_method_confirmed'),
        ('accounts', '0021_userprofile_lesson_formats_and_more'),
        ('teacher_applications', '0003_suspensionrefund_teacherstandingchange'),
        ('lessons', '0019_standalonedocument_child_profile_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
