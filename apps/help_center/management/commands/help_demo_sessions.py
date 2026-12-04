"""
Print short-lived login sessions for the help-centre demo accounts, and ids the
screenshot URLs need, as JSON. STAGING ONLY.

    {"sessions": {"teacher": "<sessionid>", "pupil": "...", "parent": "..."},
     "placeholders": {"memory_assignment": "<uuid>"}}

Used by scripts/help_screenshots.py, so the demo accounts never need a
password. Sessions expire after two hours.
"""
import json

from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.core.management.base import BaseCommand, CommandError
from django.test import Client

from .seed_help_demo import DEMO_USERS, refuse_unless_safe

LIFETIME_SECONDS = 2 * 60 * 60


class Command(BaseCommand):
    help = 'Print two-hour login sessions for the help-centre demo accounts (staging only).'

    def handle(self, *args, **options):
        refuse_unless_safe()
        sessions = {}
        for role, (username, _, _) in DEMO_USERS.items():
            user = get_user_model().objects.filter(username=username).first()
            if user is None:
                raise CommandError(f'No {username}: run seed_help_demo first.')
            client = Client()
            client.force_login(user)
            key = client.cookies['sessionid'].value
            store = SessionStore(session_key=key)
            store.set_expiry(LIFETIME_SECONDS)
            store.save()
            sessions[role] = key
        self.stdout.write(json.dumps({'sessions': sessions, 'placeholders': self.placeholders()}))

    def placeholders(self):
        from apps.memory_trainer.models import MemoryAssignment
        values = {}
        assignment = MemoryAssignment.objects.filter(student__username=DEMO_USERS['pupil'][0]).first()
        if assignment:
            values['memory_assignment'] = str(assignment.pk)
            values['memory_piece'] = str(assignment.piece_id)
        pupil = get_user_model().objects.filter(username=DEMO_USERS['pupil'][0]).first()
        if pupil:
            values['demo_pupil'] = str(pupil.pk)
        teacher = get_user_model().objects.filter(username=DEMO_USERS['teacher'][0]).first()
        if teacher:
            values['demo_teacher'] = str(teacher.pk)
        from django.utils import timezone
        from lessons.models import Lesson
        lesson = (Lesson.objects.filter(student__username=DEMO_USERS['pupil'][0], payment_status='completed',
                                        lesson_date__gt=timezone.localdate())
                  .order_by('lesson_date').first())
        if lesson:
            values['pupil_next_lesson'] = str(lesson.pk)
        notes = (Lesson.objects.filter(student__username=DEMO_USERS['pupil'][0], status=Lesson.Status.ASSIGNED)
                 .order_by('-lesson_date').first())
        if notes:
            values['pupil_lesson_notes'] = str(notes.pk)
        from apps.workshops.models import WorkshopRegistration
        booking = (WorkshopRegistration.objects.filter(student__username=DEMO_USERS['pupil'][0], status='registered')
                   .order_by('session__start_datetime').first())
        if booking:
            values['pupil_workshop_session'] = str(booking.session_id)
        return values
