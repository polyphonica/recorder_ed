"""
Demo accounts and sample data for help-centre screenshots. STAGING ONLY.

    python manage.py seed_help_demo            create or refresh the demo data
    python manage.py seed_help_demo --remove   delete the demo accounts and everything they own

Three fictional accounts, none with a usable password (screenshots log in with
sessions from `help_demo_sessions`):

    help-demo-teacher   Clara Hartley, a recorder teacher
    help-demo-pupil     Sam Taylor, an adult pupil
    help-demo-parent    Alex Morgan, a parent, with child Poppy Morgan

The data is relative to today (an upcoming lesson is always next week), and
running the command again replaces it, so screenshots stay consistent.
"""
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

User = get_user_model()

DEMO_USERS = {
    'teacher': ('help-demo-teacher', 'Clara', 'Hartley'),
    'pupil': ('help-demo-pupil', 'Sam', 'Taylor'),
    'parent': ('help-demo-parent', 'Alex', 'Morgan'),
}
EMAIL_DOMAIN = 'example.com'  # reserved: never delivered


def refuse_unless_safe():
    module = getattr(settings, 'SETTINGS_MODULE', '') or ''
    if module.endswith('settings_staging') or settings.DEBUG:
        return
    raise CommandError('Demo data is only for staging (or a local DEBUG site). Refusing to run here.')


class Command(BaseCommand):
    help = 'Create (or remove) demo accounts and sample data for help-centre screenshots. Staging only.'

    def add_arguments(self, parser):
        parser.add_argument('--remove', action='store_true', help='Delete the demo accounts and their data')

    def handle(self, *args, remove=False, **options):
        refuse_unless_safe()
        with transaction.atomic():
            self.remove()
            if not remove:
                self.create()
        self.stdout.write(self.style.SUCCESS('Demo data removed.' if remove else 'Demo data ready.'))

    # ------------------------------------------------------------------
    def remove(self):
        """Everything hangs off the demo users (CASCADE), so deleting them clears it."""
        from apps.memory_trainer.models import MemoryPiece
        usernames = [u for u, _, _ in DEMO_USERS.values()]
        MemoryPiece.objects.filter(teacher__username__in=usernames).delete()
        User.objects.filter(username__in=usernames).delete()

    def user(self, role, **profile):
        username, first, last = DEMO_USERS[role]
        user = User.objects.create_user(username=username, email=f'{username}@{EMAIL_DOMAIN}',
                                        first_name=first, last_name=last)
        user.set_unusable_password()
        user.save()
        p = user.profile
        p.profile_completed = True
        p.email_verified = True
        for key, value in profile.items():
            setattr(p, key, value)
        p.save()
        return user

    def create(self):
        from apps.accounts.models import ChildProfile
        from apps.private_teaching.models import LessonRequest, Subject, TeacherStudentApplication

        today = timezone.localdate()
        teacher = self.user('teacher', is_teacher=True, is_student=False, teacher_status='active',
                            profile_approved_at=timezone.now(), accepting_new_private_students=True,
                            instruments_taught='Descant recorder: beginner to Grade 8\nTreble recorder: all levels',
                            bio='Recorder teacher and Baroque specialist, teaching pupils of all ages online.')
        pupil = self.user('pupil', is_student=True)
        parent = self.user('parent', is_student=True, is_guardian=True)
        child = ChildProfile.objects.create(guardian=parent, first_name='Poppy', last_name='Morgan',
                                            date_of_birth=date(today.year - 10, 5, 14))
        subject = Subject.objects.create(teacher=teacher, subject='Recorder', base_price_60min=45,
                                         description='Recorder lessons for all ages and levels')

        for applicant, kid in ((pupil, None), (parent, child)):
            TeacherStudentApplication.objects.create(applicant=applicant, teacher=teacher, child_profile=kid,
                                                     status='accepted')

        self.lessons(teacher, pupil, None, subject, today)
        self.lessons(teacher, parent, child, subject, today)
        self.practice(teacher, pupil, None, today)
        self.practice(teacher, parent, child, today)
        self.assignment(teacher, pupil, today)
        self.quiz(teacher, pupil)
        self.exam(teacher, pupil, subject, today)
        self.messages(teacher, pupil)
        self.workshop(teacher, pupil, parent, child, today)
        self.course(teacher, pupil)
        self.memory_trainer(teacher, pupil)
        self.aural(pupil)

    # ------------------------------------------------------------------
    def lessons(self, teacher, student, child, subject, today):
        from apps.private_teaching.models import LessonRequest
        from lessons.models import Lesson

        def make(days, paid, notes=False):
            request = LessonRequest.objects.create(student=student, child_profile=child)
            lesson = Lesson.objects.create(
                lesson_request=request, subject=subject, student=student, teacher=teacher,
                lesson_date=today + timedelta(days=days), lesson_time=time(16, 30), duration_in_minutes='30',
                fee=22.50, location='Online', approved_status=Lesson.ApprovalStatus.ACCEPTED,
                payment_status='completed' if paid else 'pending')
            if notes:
                lesson.lesson_content = '<p>Scales: F major, two octaves. Started the Telemann Allegro, bars 1–16.</p>'
                lesson.homework = '<p>Practise the Allegro slowly with the metronome at 72. Memorise the opening phrase.</p>'
                lesson.status = Lesson.Status.ASSIGNED
                lesson.save()
            return lesson

        make(-14, paid=True, notes=True)
        make(-7, paid=True, notes=True)
        make(7, paid=True)
        make(14, paid=False)

    def practice(self, teacher, student, child, today):
        from apps.practice.models import PracticeEntry
        entries = [
            (1, 25, 'Telemann Allegro', 'Scales in F major', 'Fast semiquavers in bar 12', 'Opening from memory', 4),
            (3, 20, 'Telemann Allegro', 'Long notes', 'Breathing in the long phrase', 'Steadier tone', 3),
            (4, 30, 'Greensleeves', 'Tonguing exercises', '', 'Played it all the way through', 5),
        ]
        for days, minutes, pieces, exercises, struggles, achievements, enjoyment in entries:
            PracticeEntry.objects.create(
                student=student, child_profile=child, teacher=teacher, practice_date=today - timedelta(days=days),
                duration_minutes=minutes, pieces_practiced=pieces, exercises_practiced=exercises,
                struggles=struggles, achievements=achievements, enjoyment_rating=enjoyment,
                teacher_comment='Lovely progress. Keep the tempo steady.' if days == 3 else '')

    def assignment(self, teacher, pupil, today):
        from assignments.models import Assignment
        from lessons.models import LessonAssignment
        a = Assignment.objects.create(
            title='Ornaments in the Telemann',
            instructions='Listen to the recording and mark where the trills are played. '
                         'Upload a photo of your marked copy.',
            created_by=teacher, difficulty='intermediate')
        LessonAssignment.objects.create(assignment=a, student=pupil, teacher=teacher)

    def quiz(self, teacher, pupil):
        from apps.quizzes.models import Quiz, QuizAssignment
        quiz = Quiz.objects.create(title='Note names on the stave', description='Ten quick questions on note names.',
                                   created_by=teacher, status='published', syllabus='custom')
        QuizAssignment.objects.create(quiz=quiz, teacher=teacher, student=pupil, status='assigned')

    def exam(self, teacher, pupil, subject, today):
        from apps.exams.models import ExamBoard, ExamRegistration
        board, _ = ExamBoard.objects.get_or_create(name='ABRSM')
        ExamRegistration.objects.create(student=pupil, teacher=teacher, subject=subject, exam_board=board,
                                        grade_type='practical', grade_level=3, status='registered',
                                        exam_date=today + timedelta(days=60))

    def messages(self, teacher, pupil):
        from apps.messaging.models import Conversation, Message
        conversation = Conversation.objects.create(domain='private_teaching', participant_1=teacher, participant_2=pupil)
        Message.objects.create(conversation=conversation, sender=teacher,
                               content='Hi Sam, I have added the notes from today\'s lesson. Enjoy the Allegro!')
        Message.objects.create(conversation=conversation, sender=pupil,
                               content='Thank you! Should I use the metronome for the whole piece?')

    def workshop(self, teacher, pupil, parent, child, today):
        from apps.workshops.models import Workshop, WorkshopRegistration, WorkshopSession
        workshop = Workshop.objects.create(
            title='Baroque Ornamentation for Recorder', slug='help-demo-baroque-ornamentation',
            short_description='Trills, mordents and graces in Baroque recorder music.',
            description='<p>An online workshop on adding ornaments with taste and confidence.</p>',
            learning_objectives='Recognise common ornaments\nPlay trills evenly\nAdd your own graces',
            instructor=teacher, delivery_method='online', status='published', price=25, is_free=False,
            difficulty_level='intermediate', duration_value=90, duration_unit='minutes',
            published_at=timezone.now())
        start = timezone.make_aware(datetime.combine(today + timedelta(days=21), time(10, 0)))
        session = WorkshopSession.objects.create(workshop=workshop, start_datetime=start,
                                                 end_datetime=start + timedelta(minutes=90), max_participants=12,
                                                 timezone_name='Europe/London')
        WorkshopRegistration.objects.create(session=session, student=pupil, email=pupil.email,
                                            status='registered', payment_status='completed', payment_amount=25)
        WorkshopRegistration.objects.create(session=session, student=parent, child_profile=child, email=parent.email,
                                            status='registered', payment_status='completed', payment_amount=25)
        session.current_registrations = 2
        session.meeting_url = 'https://meet.example.com/help-demo'
        session.save(update_fields=['current_registrations', 'meeting_url'])
        from apps.workshops.models import WorkshopMaterial
        WorkshopMaterial.objects.create(
            workshop=workshop, session=session, title='Ornament table (warm-up sheet)', material_type='link',
            external_url='https://example.com/ornament-table', access_timing='always',
            description='Have this open or printed for the session.')

        # One the pupil hasn't booked, to show booking
        other = Workshop.objects.create(
            title='Consort Playing for Beginners', slug='help-demo-consort-beginners',
            short_description='Play in a recorder consort for the first time.',
            description='<p>A friendly online session on playing in parts with other recorder players.</p>',
            learning_objectives='Keep your place in a part\nListen across the group\nStart and finish together',
            instructor=teacher, delivery_method='online', status='published', price=18, is_free=False,
            difficulty_level='beginner', duration_value=60, duration_unit='minutes', published_at=timezone.now())
        for weeks in (4, 6):
            start = timezone.make_aware(datetime.combine(today + timedelta(weeks=weeks), time(18, 30)))
            WorkshopSession.objects.create(workshop=other, start_datetime=start,
                                           end_datetime=start + timedelta(minutes=60), max_participants=10,
                                           timezone_name='Europe/London')

    def course(self, teacher, pupil):
        from apps.courses.models import Course, CourseEnrollment
        course = Course.objects.create(
            slug='help-demo-recorder-foundations', title='Recorder Foundations',
            description='<p>A step-by-step course for new descant recorder players.</p>',
            cost=39, instructor=teacher, status='published', published_at=timezone.now())
        enrollment = CourseEnrollment.objects.create(course=course, student=pupil, payment_status='completed',
                                                     paid_at=timezone.now())
        from apps.courses.models import Lesson as CourseLesson, LessonProgress, Topic
        topic = Topic.objects.create(course=course, topic_number=1, topic_title='First notes')
        titles = ['Holding the recorder', 'Your first note: B', 'A and G: three-note tunes']
        for number, title in enumerate(titles, start=1):
            lesson = CourseLesson.objects.create(
                topic=topic, slug=f'help-demo-foundations-{number}', lesson_number=number, lesson_title=title,
                content=f'<p>{title}.</p>', status='published', is_preview=(number == 1))
            if number == 1:
                LessonProgress.objects.create(enrollment=enrollment, lesson=lesson, is_completed=True,
                                              completed_at=timezone.now())

    def memory_trainer(self, teacher, pupil):
        """Copy a ready piece already on this site (files are shared, not duplicated)."""
        from apps.memory_trainer.models import MemoryAssignment, MemoryPiece
        source = MemoryPiece.objects.exclude(teacher=teacher).filter(status='ready').order_by('-updated_at').first()
        if source is None:
            self.stdout.write(self.style.WARNING('  ! No ready Memory Trainer piece to copy: skipped.'))
            return
        parts = list(source.parts.all())
        piece = MemoryPiece.objects.get(pk=source.pk)
        piece.pk = None
        piece._state.adding = True
        piece.teacher = teacher
        piece.save()
        for part in parts:
            part.pk = None
            part._state.adding = True
            part.piece = piece
            part.save()
        MemoryAssignment.objects.create(piece=piece, teacher=teacher, student=pupil, stage=4,
                                        notes='Start with the B section this week.')

    def aural(self, pupil):
        """Some progress in each part of the aural trainer, for the teacher's progress page."""
        from datetime import timedelta
        from apps.aural_training.models import (
            AuralPracticeDay, AuralTrainingSession, SkillProgress, StudentIntervalProgress, VoiceSettings,
        )
        now = timezone.now()
        for days in (1, 3, 6, 9):
            AuralPracticeDay.objects.create(student=pupil, date=timezone.localdate() - timedelta(days=days))
        VoiceSettings.objects.create(student=pupil, voice_type='higher', tonic_midi=62)
        for skill, best, max_score, passed, tries in (
            ('scale.listen', 1, 1, True, 1), ('scale.up', 7, 8, True, 3), ('scale.down', 5, 8, False, 2),
            ('cadence.level1', 9, 10, True, 2), ('cadence.level2', 6, 10, False, 1),
        ):
            SkillProgress.objects.create(student=pupil, skill=skill, best_score=best, last_score=best,
                                         max_score=max_score, passed=passed, attempts=tries,
                                         last_practised_at=now - timedelta(days=1))
        for interval, attempts, correct in (('P5', 14, 13), ('P8', 12, 12), ('P4', 9, 7), ('M3', 6, 3)):
            StudentIntervalProgress.objects.create(student=pupil, interval=interval, attempts=attempts,
                                                   correct=correct, unlocked=True)
        # Interval levels: 1 and 2 passed by test, working on level 3 (Major 3rd).
        for n, best, tries, passed, days in ((1, 9, 1, True, 6), (2, 8, 2, True, 3), (3, 6, 1, False, 1)):
            SkillProgress.objects.create(student=pupil, skill=f'interval.level{n}', best_score=best, last_score=best,
                                         max_score=10, passed=passed, attempts=tries,
                                         passed_at=now - timedelta(days=days) if passed else None,
                                         last_practised_at=now - timedelta(days=days))
        for days, asked, right in ((3, 20, 17), (1, 18, 17)):
            session = AuralTrainingSession.objects.create(student=pupil, mode='training', questions_attempted=asked,
                                                          questions_correct=right, highest_streak=8, current_level=2)
            AuralTrainingSession.objects.filter(pk=session.pk).update(
                started_at=now - timedelta(days=days), ended_at=now - timedelta(days=days) + timedelta(minutes=12))
