from django.db import migrations
from django.db.models import Q


def mark_results_received(apps, schema_editor):
    # The results form used to leave an existing exam's status unchanged, so
    # results could be saved while the exam still said Registered/Submitted.
    ExamRegistration = apps.get_model('exams', 'ExamRegistration')
    ExamRegistration.objects.filter(
        Q(mark_achieved__isnull=False) | ~Q(grade_achieved='')
    ).exclude(status='results_received').update(status='results_received')


class Migration(migrations.Migration):

    dependencies = [
        ('exams', '0006_certificate_file'),
    ]

    operations = [
        migrations.RunPython(mark_results_received, migrations.RunPython.noop),
    ]
