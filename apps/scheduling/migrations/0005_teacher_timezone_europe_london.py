"""
Teachers' time zone now defaults to UK time.

There has been no way for teachers to set their time zone, so every existing
teacher has the old default, 'UTC'. They all teach in the UK, so move them to
'Europe/London': lesson times are then labelled "UK time" for students, and
reminder emails go out at the right moment during British Summer Time.
"""
from django.db import migrations, models


def utc_to_london(apps, schema_editor):
    Settings = apps.get_model('scheduling', 'TeacherAvailabilitySettings')
    Settings.objects.filter(timezone='UTC').update(timezone='Europe/London')


def london_to_utc(apps, schema_editor):
    Settings = apps.get_model('scheduling', 'TeacherAvailabilitySettings')
    Settings.objects.filter(timezone='Europe/London').update(timezone='UTC')


class Migration(migrations.Migration):

    dependencies = [
        ('scheduling', '0004_backfill_teacher_setup'),
    ]

    operations = [
        migrations.AlterField(
            model_name='teacheravailabilitysettings',
            name='timezone',
            field=models.CharField(default='Europe/London', help_text="Teacher's timezone (e.g., 'America/New_York', 'Europe/London')", max_length=50),
        ),
        migrations.RunPython(utc_to_london, london_to_utc),
    ]
