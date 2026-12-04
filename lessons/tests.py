from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from lessons.models import Lesson

User = get_user_model()


class LessonPageButtonTests(TestCase):
    """The lesson page's Message Teacher / Edit Lesson buttons (they compared against user.user, so never showed)."""

    def setUp(self):
        with self.settings(DEBUG=True):
            call_command('seed_help_demo', stdout=StringIO())
        self.teacher = User.objects.get(username='help-demo-teacher')

    def lesson_for(self, username):
        return Lesson.objects.filter(student__username=username, status=Lesson.Status.ASSIGNED).first()

    def test_pupil_can_message_their_teacher(self):
        lesson = self.lesson_for('help-demo-pupil')
        self.client.force_login(lesson.student)
        response = self.client.get(reverse('lessons:lesson_detail', args=[lesson.pk]))
        self.assertContains(response, reverse('messaging:start_private_teaching_conversation', args=[self.teacher.pk]))
        self.assertNotContains(response, 'Edit Lesson')

    def test_parent_messages_about_their_child(self):
        lesson = self.lesson_for('help-demo-parent')
        child = lesson.lesson_request.child_profile
        self.client.force_login(lesson.student)
        response = self.client.get(reverse('lessons:lesson_detail', args=[lesson.pk]))
        self.assertContains(response, reverse('messaging:start_private_teaching_conversation_child',
                                              args=[self.teacher.pk, child.pk]))

    def test_teacher_can_edit_and_sees_private_notes(self):
        lesson = self.lesson_for('help-demo-pupil')
        lesson.private_note = 'Only for the teacher'
        lesson.save()
        self.client.force_login(self.teacher)
        response = self.client.get(reverse('lessons:lesson_detail', args=[lesson.pk]))
        self.assertContains(response, 'Edit Lesson')
        self.assertContains(response, 'Only for the teacher')
        self.client.force_login(lesson.student)
        self.assertNotContains(self.client.get(reverse('lessons:lesson_detail', args=[lesson.pk])),
                               'Only for the teacher')
