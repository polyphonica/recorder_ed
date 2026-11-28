"""
Teacher profiles now need admin approval before they are listed publicly.
Teachers already listed (completed profiles) are approved as of this migration,
so nobody disappears from the site when it ships.
"""
from django.db import migrations
from django.utils import timezone


def approve_existing(apps, schema_editor):
    UserProfile = apps.get_model('accounts', 'UserProfile')
    UserProfile.objects.filter(
        is_teacher=True, profile_completed=True, profile_approved_at__isnull=True
    ).update(profile_approved_at=timezone.now())


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0019_userprofile_featured_order_and_more'),
    ]

    operations = [
        migrations.RunPython(approve_existing, migrations.RunPython.noop),
    ]
