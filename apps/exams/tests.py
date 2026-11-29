import os
import shutil
import tempfile
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.private_teaching.models import Subject

from .models import ExamBoard, ExamRegistration

User = get_user_model()

PDF = b'%PDF-1.4\n%fake certificate\n'
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 16


def make_user(username, teacher=False):
    user = User.objects.create_user(username, f'{username}@example.com', 'pw')
    user.profile.is_teacher = teacher
    user.profile.profile_completed = True  # else ProfileCompletionMiddleware redirects
    user.profile.save()
    return user


class ExamResultsTests(TestCase):
    def setUp(self):
        self.private_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.private_root, ignore_errors=True)
        override = override_settings(PRIVATE_MEDIA_ROOT=self.private_root, PRIVATE_MEDIA_X_ACCEL=False)
        override.enable()
        self.addCleanup(override.disable)
        patcher = mock.patch('apps.exams.views.ExamNotificationService.send_exam_results_notification')
        patcher.start()
        self.addCleanup(patcher.stop)

        self.teacher = make_user('teacher', teacher=True)
        self.student = make_user('student')
        self.stranger = make_user('stranger')
        subject = Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=Decimal('30'))
        board = ExamBoard.objects.create(name=ExamBoard.ABRSM)
        self.exam = ExamRegistration.objects.create(
            student=self.student, teacher=self.teacher, subject=subject,
            exam_board=board, grade_type=ExamRegistration.PRACTICAL, grade_level=5,
            status=ExamRegistration.REGISTERED,
        )
        self.results_url = reverse('exams:exam_results', args=[self.exam.pk])
        self.certificate_url = reverse('exams:exam_certificate', args=[self.exam.pk])

    def post_results(self, **extra):
        data = {
            'status': ExamRegistration.RESULTS_RECEIVED,
            'mark_achieved': 126, 'mark_total': 150, 'grade_achieved': 'merit',
        }
        data.update(extra)
        self.client.force_login(self.teacher)
        return self.client.post(self.results_url, data)

    def stored_path(self):
        self.exam.refresh_from_db()
        return os.path.join(self.private_root, self.exam.certificate_file.name)

    # Marks

    def test_abrsm_practical_defaults_to_150(self):
        self.client.force_login(self.teacher)
        response = self.client.get(self.results_url)
        self.assertEqual(response.context['form']['mark_total'].value(), 150)

    def test_results_form_preselects_results_received_for_existing_exam(self):
        self.client.force_login(self.teacher)
        response = self.client.get(self.results_url)
        self.assertEqual(response.context['form']['status'].value(), ExamRegistration.RESULTS_RECEIVED)

    def test_teacher_list_shows_result(self):
        self.post_results()
        response = self.client.get(reverse('exams:exam_list'))
        self.assertContains(response, '126/150')
        self.assertContains(response, 'Merit')

    def test_result_shown_even_if_status_left_unchanged(self):
        self.post_results(status=ExamRegistration.REGISTERED)
        self.exam.refresh_from_db()
        self.assertTrue(self.exam.has_results)

    def test_mark_over_maximum_is_rejected(self):
        response = self.post_results(mark_total=100)
        self.assertEqual(response.status_code, 200)
        self.assertIn('mark_achieved', response.context['form'].errors)

    # Certificate upload

    def test_upload_certificate(self):
        response = self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        self.assertEqual(response.status_code, 302)
        path = self.stored_path()
        self.assertTrue(path.startswith(self.private_root))
        self.assertTrue(os.path.exists(path))

    def test_rejects_wrong_type_and_disguised_files(self):
        for name, content in [('cert.docx', b'PK\x03\x04'), ('cert.pdf', b'<html>not a pdf')]:
            response = self.post_results(certificate_file=SimpleUploadedFile(name, content))
            self.assertEqual(response.status_code, 200, name)
            self.assertIn('certificate_file', response.context['form'].errors)
        self.exam.refresh_from_db()
        self.assertFalse(self.exam.certificate_file)

    def test_saving_without_a_file_keeps_existing_certificate(self):
        self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        path = self.stored_path()
        self.post_results(examiner_comments='Lovely tone')
        self.assertEqual(self.stored_path(), path)
        self.assertTrue(os.path.exists(path))

    def test_replacing_deletes_old_file(self):
        self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        old = self.stored_path()
        self.post_results(certificate_file=SimpleUploadedFile('cert.png', PNG))
        new = self.stored_path()
        self.assertNotEqual(old, new)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))

    def test_remove_certificate(self):
        self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        old = self.stored_path()
        self.post_results(remove_certificate='on')
        self.exam.refresh_from_db()
        self.assertFalse(self.exam.certificate_file)
        self.assertFalse(os.path.exists(old))

    def test_deleting_exam_deletes_certificate(self):
        self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        path = self.stored_path()
        self.exam.delete()
        self.assertFalse(os.path.exists(path))

    # Certificate access

    def test_teacher_and_student_can_view_certificate(self):
        self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        for user in (self.teacher, self.student):
            self.client.force_login(user)
            response = self.client.get(self.certificate_url)
            self.assertEqual(response.status_code, 200, user.username)
            self.assertEqual(response['Content-Type'], 'application/pdf')
            self.assertEqual(b''.join(response.streaming_content), PDF)

    def test_other_users_cannot_view_certificate(self):
        self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.certificate_url).status_code, 404)

    def test_no_certificate_is_404(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.certificate_url).status_code, 404)

    @override_settings(PRIVATE_MEDIA_X_ACCEL=True)
    def test_production_hands_file_to_nginx(self):
        self.post_results(certificate_file=SimpleUploadedFile('cert.pdf', PDF))
        self.exam.refresh_from_db()
        self.client.force_login(self.teacher)
        response = self.client.get(self.certificate_url)
        self.assertEqual(response['X-Accel-Redirect'], '/protected/' + self.exam.certificate_file.name)
