from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone


class TeacherProfileSearchTests(TestCase):
    """A teacher's profile page tells search engines every instrument they list."""

    def test_meta_description_lists_instruments_taught(self):
        teacher = get_user_model().objects.create_user('clara', 'clara@example.com', 'pw',
                                                       first_name='Clara', last_name='Hartley')
        p = teacher.profile
        p.is_teacher = True
        p.profile_completed = True
        p.teacher_status = 'active'
        p.profile_approved_at = timezone.now()
        p.instruments_taught = '• Recorder: Beginner to Grade 8\nClarinet: up to Grade 5\nViolin\nMusic Theory: Grades 1-5'
        p.save()
        page = self.client.get(reverse('accounts:teacher_profile', args=[teacher.id]))
        self.assertContains(page, '<meta name="description" content="Clara Hartley teaches Recorder, Clarinet, Violin, Music Theory.')
        self.assertContains(page, 'clarinet teacher, violin teacher')
