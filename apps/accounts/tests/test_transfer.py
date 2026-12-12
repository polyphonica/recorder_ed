from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from apps.accounts.models import ChildProfile
from apps.accounts.transfer import CHILD_RECORDS, SPECIAL, transfer_child_records

User = get_user_model()


class TransferCoverageTests(TestCase):
    def test_every_model_linked_to_a_child_is_handled(self):
        """A new model with a child_profile must be added to CHILD_RECORDS (or SPECIAL)."""
        handled = {label for label, _ in CHILD_RECORDS} | SPECIAL
        linked = {r.related_model._meta.label for r in ChildProfile._meta.related_objects}
        self.assertEqual(linked - handled, set())


class TransferTests(TestCase):
    def setUp(self):
        with self.settings(DEBUG=True):
            call_command('seed_help_demo', stdout=StringIO())
        self.parent = User.objects.get(username='help-demo-parent')
        self.child = self.parent.children.get()
        self.teacher = User.objects.get(username='help-demo-teacher')
        self.new_user = User.objects.create_user(username='poppy@example.com', email='poppy@example.com')

    def test_all_the_childs_records_move_and_nothing_stays_marked_as_the_childs(self):
        from apps.memory_trainer.models import MemoryAssignment, MemoryPiece
        from apps.messaging.models import Conversation, Message
        from apps.practice.models import PracticeEntry
        from apps.workshops.models import WorkshopRegistration
        from lessons.models import Lesson

        piece = MemoryPiece.objects.create(teacher=self.teacher, title='Test piece')
        MemoryAssignment.objects.create(piece=piece, teacher=self.teacher, student=self.parent, child_profile=self.child)
        conversation = Conversation.objects.create(domain='private_teaching', participant_1=self.teacher,
                                                   participant_2=self.parent, child_profile=self.child)
        Message.objects.create(conversation=conversation, sender=self.parent, content='From Poppy')
        lessons_before = Lesson.objects.filter(student=self.parent).count()
        self.assertGreater(lessons_before, 0)

        transfer_child_records(self.child, self.new_user)
        self.child.delete()

        self.assertEqual(Lesson.objects.filter(student=self.new_user).count(), lessons_before)
        self.assertFalse(Lesson.objects.filter(student=self.parent).exists())
        self.assertEqual(PracticeEntry.objects.filter(student=self.new_user, child_profile=None).count(), 3)
        self.assertFalse(PracticeEntry.objects.filter(student=self.parent).exists())
        registration = WorkshopRegistration.objects.get(student=self.new_user)
        self.assertEqual(registration.email, 'poppy@example.com')
        self.assertTrue(MemoryAssignment.objects.filter(student=self.new_user).exists())  # not deleted with the child
        conversation.refresh_from_db()
        self.assertEqual(conversation.participant_2, self.new_user)
        self.assertEqual(Message.objects.get(content='From Poppy').sender, self.new_user)

    def test_aural_training_progress_and_settings_move(self):
        from datetime import date
        from apps.aural_training.models import AuralPracticeDay, IntervalSettings, SkillProgress, VoiceSettings

        mine = dict(student=self.parent, child_profile=self.child)
        SkillProgress.objects.filter(**mine).delete()
        VoiceSettings.objects.filter(**mine).delete()
        IntervalSettings.objects.filter(**mine).delete()
        AuralPracticeDay.objects.filter(**mine).delete()
        SkillProgress.objects.create(**mine, skill='rhythm.tap.level1', passed=True, attempts=1, best_score=5, max_score=5)
        VoiceSettings.objects.create(**mine, voice_type='child', tonic_midi=62)
        IntervalSettings.objects.create(**mine, clef='bass')
        AuralPracticeDay.objects.create(**mine, date=date.today())

        transfer_child_records(self.child, self.new_user)
        self.child.delete()

        theirs = dict(student=self.new_user, child_profile=None)
        self.assertTrue(SkillProgress.objects.get(**theirs, skill='rhythm.tap.level1').passed)
        self.assertEqual(VoiceSettings.objects.get(**theirs).tonic_midi, 62)
        self.assertEqual(IntervalSettings.objects.get(**theirs).clef, 'bass')
        self.assertTrue(AuralPracticeDay.objects.filter(**theirs).exists())


class DeleteChildPageTests(TransferTests):
    def test_the_warning_says_what_is_kept_and_what_is_deleted(self):
        from django.urls import reverse
        self.client.force_login(self.parent)
        response = self.client.get(reverse('accounts:delete_child', args=[self.child.pk]))
        self.assertContains(response, 'Kept on your account')
        self.assertContains(response, '4 lesson requests and their lessons')
        self.assertContains(response, '3 practice log entries')
        self.assertContains(response, '1 workshop booking<')
        self.assertNotContains(response, 'permanently deleted')
        # Aural levels and settings go with the profile (they can't merge into the parent's own).
        self.assertContains(response, 'Aural Training levels, voice and settings')
