"""
Tell admins when a teacher's profile starts waiting for approval: the moment it
is both a teacher profile and completed, but not yet approved. Covers every way
a profile gets there (profile setup, the teacher completion form, or a student
with a completed profile being approved as a teacher).
"""
from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from apps.accounts.models import UserProfile


def _awaiting_approval(profile):
    return profile.is_teacher and profile.profile_completed and profile.profile_approved_at is None


@receiver(pre_save, sender=UserProfile)
def remember_previous_state(sender, instance, **kwargs):
    if instance._state.adding:
        instance._was_awaiting_approval = False
        return
    previous = UserProfile.objects.filter(pk=instance.pk).values(
        'is_teacher', 'profile_completed', 'profile_approved_at'
    ).first()
    instance._was_awaiting_approval = bool(
        previous and previous['is_teacher'] and previous['profile_completed']
        and previous['profile_approved_at'] is None
    )


@receiver(post_save, sender=UserProfile)
def alert_admins_when_awaiting_approval(sender, instance, **kwargs):
    if _awaiting_approval(instance) and not getattr(instance, '_was_awaiting_approval', False):
        from .notifications import send_profile_ready_for_review_alert
        user = instance.user
        transaction.on_commit(lambda: send_profile_ready_for_review_alert(user))
