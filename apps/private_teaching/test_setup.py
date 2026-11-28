from datetime import time, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.private_teaching.models import LessonRequest, Subject, TeacherStudentApplication
from apps.private_teaching.setup import has_open_calendar, setup_summary
from apps.scheduling.models import TeacherAvailability, TeacherAvailabilitySettings
from lessons.models import Lesson


def make_teacher(username='tina', approved=True, **profile):
    user = User.objects.create_user(username, f'{username}@example.com', 'pw', first_name=username.title())
    user.profile.is_teacher = True
    user.profile.profile_completed = True
    if approved:
        user.profile.profile_approved_at = timezone.now()
    for k, v in profile.items():
        setattr(user.profile, k, v)
    user.profile.save()
    return user


def steps(teacher):
    return {s.key: s for s in setup_summary(teacher)['steps']}


class SetupChecklistTests(TestCase):
    def test_new_teacher_has_everything_to_do_and_waits_on_approval(self):
        teacher = make_teacher(approved=False)
        summary = setup_summary(teacher)
        s = {step.key: step for step in summary['steps']}
        self.assertTrue(s['profile'].waiting_on_admin)
        self.assertFalse(any(step.done for step in summary['steps']))
        self.assertFalse(summary['teacher_complete'])

    def test_steps_complete_from_real_data(self):
        teacher = make_teacher(lesson_formats='in_person')
        self.assertTrue(steps(teacher)['format'].done)  # in person needs no link
        Subject.objects.create(teacher=teacher, subject='Recorder', base_price_60min=0)
        self.assertFalse(steps(teacher)['subjects'].done)  # a subject with no price doesn't count
        Subject.objects.create(teacher=teacher, subject='Flute', base_price_60min=40)
        self.assertTrue(steps(teacher)['subjects'].done)
        TeacherAvailabilitySettings.objects.create(teacher=teacher, booking_method_confirmed=True)
        summary = setup_summary(teacher)
        self.assertTrue(summary['complete'])

    def test_online_teacher_needs_a_link(self):
        teacher = make_teacher(lesson_formats='both')
        self.assertFalse(steps(teacher)['format'].done)
        teacher.profile.default_zoom_link = 'https://zoom.us/j/1'
        teacher.profile.save()
        self.assertTrue(steps(teacher)['format'].done)

    def test_calendar_on_without_times_is_not_done_and_students_get_the_request_form(self):
        teacher = make_teacher()
        TeacherAvailabilitySettings.objects.create(teacher=teacher, use_availability_calendar=True)
        step = steps(teacher)['availability']
        self.assertFalse(step.done)
        self.assertTrue(step.warning)
        self.assertFalse(has_open_calendar(teacher))

        student = User.objects.create_user('sam', 'sam@example.com', 'pw')
        student.profile.profile_completed = True
        student.profile.save()
        TeacherStudentApplication.objects.create(
            applicant=student, teacher=teacher, status=TeacherStudentApplication.Status.ACCEPTED
        )
        Subject.objects.create(teacher=teacher, subject='Recorder', base_price_60min=40)
        self.client.force_login(student)
        url = reverse('private_teaching:book_with_teacher', args=[teacher.id])
        self.assertFalse(self.client.get(url).context['calendar_enabled'])

        TeacherAvailability.objects.create(teacher=teacher, day_of_week=0, start_time=time(9), end_time=time(12))
        self.assertTrue(steps(teacher)['availability'].done)
        self.assertTrue(self.client.get(url).context['calendar_enabled'])


class SetupPageTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.client.force_login(self.teacher)
        self.url = reverse('private_teaching:teacher_setup')

    def test_page_renders(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Set up your teaching')
        self.assertContains(response, "I'll take lesson requests")
        # Links in the checklist must open as pages (the subject form lives on Teacher Settings)
        for step in response.context['setup']['steps']:
            if step.url:
                self.assertEqual(self.client.get(step.url.split('#')[0]).status_code, 200, step.url)

    def test_choosing_requests_completes_availability_with_calendar_off(self):
        self.client.post(self.url, {'action': 'use_requests'})
        settings = TeacherAvailabilitySettings.objects.get(teacher=self.teacher)
        self.assertFalse(settings.use_availability_calendar)
        self.assertTrue(settings.booking_method_confirmed)
        self.assertTrue(steps(self.teacher)['availability'].done)

    def test_saving_format_and_link_fills_upcoming_online_lessons_only(self):
        student = User.objects.create_user('sam', 'sam@example.com', 'pw')
        subject = Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=40)
        request = LessonRequest.objects.create(student=student)
        tomorrow = timezone.localdate() + timedelta(days=1)

        def lesson(**kw):
            return Lesson.objects.create(lesson_request=request, student=student, teacher=self.teacher,
                                         subject=subject, lesson_date=tomorrow, lesson_time=time(10), **kw)
        online = lesson()
        onsite = lesson(location=Lesson.ONSITE)
        has_link = lesson(zoom_link='https://meet.google.com/abc')

        self.client.post(self.url, {'action': 'format', 'lesson_formats': 'online',
                                    'default_zoom_link': 'https://zoom.us/j/999'})
        self.teacher.profile.refresh_from_db()
        self.assertEqual(self.teacher.profile.lesson_formats, 'online')
        self.assertEqual(self.teacher.profile.default_zoom_link, 'https://zoom.us/j/999')
        for obj, expected in ((online, 'https://zoom.us/j/999'), (onsite, ''), (has_link, 'https://meet.google.com/abc')):
            obj.refresh_from_db()
            self.assertEqual(obj.zoom_link, expected)

    def test_invalid_link_is_rejected(self):
        self.client.post(self.url, {'action': 'format', 'lesson_formats': 'online', 'default_zoom_link': 'zoom meeting 123'})
        self.teacher.profile.refresh_from_db()
        self.assertEqual(self.teacher.profile.lesson_formats, '')
        self.assertEqual(self.teacher.profile.default_zoom_link, '')

        self.client.post(reverse('private_teaching:update_zoom_link'), {'default_zoom_link': 'javascript:alert(1)'})
        self.teacher.profile.refresh_from_db()
        self.assertEqual(self.teacher.profile.default_zoom_link, '')


class SetupCardTests(TestCase):
    def test_card_shows_until_teachers_own_steps_are_done(self):
        teacher = make_teacher(approved=False, lesson_formats='in_person')
        self.client.force_login(teacher)
        self.assertContains(self.client.get(reverse('domain_selector')), 'Continue setup')

        Subject.objects.create(teacher=teacher, subject='Recorder', base_price_60min=40)
        TeacherAvailabilitySettings.objects.create(teacher=teacher, booking_method_confirmed=True)
        # Only the admin's approval is left: the card goes away
        self.assertNotContains(self.client.get(reverse('domain_selector')), 'Continue setup')


class AddSubjectFromSetupTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.client.force_login(self.teacher)

    def test_subject_form_opened_from_setup_returns_to_setup(self):
        settings_url = steps(self.teacher)['subjects'].url.split('#')[0]
        self.assertContains(self.client.get(settings_url), 'name="return_to" value="setup"')
        response = self.client.post(reverse('private_teaching:subject_create'), {
            'subject': 'Recorder', 'base_price_60min': '40', 'is_active': 'on', 'return_to': 'setup',
        })
        self.assertRedirects(response, reverse('private_teaching:teacher_setup'), fetch_redirect_response=False)
        self.assertTrue(steps(self.teacher)['subjects'].done)

    def test_failed_save_from_setup_goes_back_to_the_form(self):
        response = self.client.post(reverse('private_teaching:subject_create'), {'subject': '', 'return_to': 'setup'})
        self.assertRedirects(response, reverse('private_teaching:teacher_settings') + '?from=setup#add-subject',
                             fetch_redirect_response=False)

    def test_settings_page_without_setup_keeps_old_behaviour(self):
        self.assertNotContains(self.client.get(reverse('private_teaching:teacher_settings')), 'name="return_to"')
        response = self.client.post(reverse('private_teaching:subject_create'), {'subject': 'Flute', 'base_price_60min': '30', 'is_active': 'on'})
        self.assertRedirects(response, reverse('private_teaching:teacher_settings'), fetch_redirect_response=False)


class FindTeacherTests(TestCase):
    def test_student_with_a_teacher_sees_every_public_teacher(self):
        mine = make_teacher('mina')
        other = make_teacher('olly')
        hidden = make_teacher('nina', approved=False)
        student = User.objects.create_user('sam', 'sam@example.com', 'pw')
        student.profile.profile_completed = True
        student.profile.save()
        TeacherStudentApplication.objects.create(
            applicant=student, teacher=mine, status=TeacherStudentApplication.Status.ACCEPTED
        )
        self.client.force_login(student)

        # The home page sends students who have a teacher to their dashboard...
        self.assertEqual(self.client.get(reverse('private_teaching:home')).status_code, 302)
        # ...so My Teachers' browse button must go to the teacher list instead
        my_teachers = self.client.get(reverse('private_teaching:my_teachers'))
        self.assertContains(my_teachers, reverse('private_teaching:find_teacher'))

        response = self.client.get(reverse('private_teaching:find_teacher'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['teachers']), [mine, other])
        self.assertNotIn(hidden, response.context['teachers'])
        self.assertContains(response, reverse('private_teaching:apply_to_teacher', args=[other.id]))
        self.assertContains(response, reverse('private_teaching:book_with_teacher', args=[mine.id]))
        self.assertNotContains(response, reverse('private_teaching:apply_to_teacher', args=[mine.id]))

    def test_page_is_public(self):
        make_teacher('olly')
        self.assertContains(self.client.get(reverse('private_teaching:find_teacher')), 'Olly')

    def test_card_lists_each_instrument_on_its_own_line(self):
        make_teacher('olly', instruments_taught='Recorder: Beginner to Grade 8\r\n\r\nFlute: Grade 1 to 5')
        response = self.client.get(reverse('private_teaching:find_teacher'))
        self.assertContains(response, '<span>Recorder: Beginner to Grade 8</span>', html=False)
        self.assertContains(response, '<span>Flute: Grade 1 to 5</span>', html=False)


class FindTeacherLinkTests(TestCase):
    def setUp(self):
        self.mine = make_teacher('mina')
        self.other = make_teacher('olly')
        self.student = User.objects.create_user('sam', 'sam@example.com', 'pw')
        self.student.profile.profile_completed = True
        self.student.profile.save()
        TeacherStudentApplication.objects.create(
            applicant=self.student, teacher=self.mine, status=TeacherStudentApplication.Status.ACCEPTED
        )
        self.client.force_login(self.student)
        self.find_url = reverse('private_teaching:find_teacher')

    def test_dashboard_and_nav_link_to_find_a_teacher(self):
        response = self.client.get(reverse('private_teaching:student_dashboard'))
        self.assertContains(response, 'Find a Teacher')
        self.assertContains(response, f'href="{self.find_url}"')

    def test_declined_student_is_offered_another_teacher(self):
        TeacherStudentApplication.objects.create(
            applicant=self.student, teacher=self.other, status=TeacherStudentApplication.Status.DECLINED
        )
        self.assertContains(self.client.get(reverse('private_teaching:student_dashboard')), 'Find another teacher')

    def test_profile_button_applies_or_books(self):
        own = self.client.get(reverse('accounts:teacher_profile', args=[self.mine.id]))
        self.assertContains(own, reverse('private_teaching:book_with_teacher', args=[self.mine.id]))
        other = self.client.get(reverse('accounts:teacher_profile', args=[self.other.id]))
        self.assertContains(other, reverse('private_teaching:apply_to_teacher', args=[self.other.id]))

    def test_apply_page_goes_back_to_find_a_teacher(self):
        response = self.client.get(reverse('private_teaching:apply_to_teacher', args=[self.other.id]))
        self.assertContains(response, f'href="{self.find_url}"')
        self.assertNotContains(response, f'href="{reverse("private_teaching:home")}"')
