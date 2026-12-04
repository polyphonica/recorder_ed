"""
Milestone 4: assigning pieces, the pupil's player and runs, the practice log
and the teacher's progress page.
"""
from datetime import date, time

from django.core import mail

from django.urls import reverse

from apps.accounts.models import ChildProfile
from apps.memory_trainer.models import MemoryAssignment, MemoryPart, MemoryRun, MemoryStageChange
from apps.private_teaching.models import LessonRequest, Subject
from lessons.models import Lesson

from apps.memory_trainer.tests.test_views import MemoryTrainerTestBase


class AssignmentTestBase(MemoryTrainerTestBase):
    def setUp(self):
        super().setUp()
        self.piece = self.create_piece()
        # A ready pupil part, without needing ffmpeg
        self.part = MemoryPart.objects.create(
            piece=self.piece, name='Alto Recorder', role=MemoryPart.Role.PUPIL, status=MemoryPart.Status.READY,
            audio_file=f'audioplayer/memory_trainer/{self.piece.pk}/pupil.m4a', duration=59.47)
        self.pupil = self.make_user('pupil')
        self.make_lesson(self.teacher, self.pupil)

    def make_lesson(self, teacher, student, status=Lesson.ApprovalStatus.ACCEPTED):
        subject, _ = Subject.objects.get_or_create(teacher=teacher, subject='Recorder',
                                                  defaults={'base_price_60min': 50})
        request = LessonRequest.objects.create(student=student)
        return Lesson.objects.create(lesson_request=request, subject=subject, student=student, teacher=teacher,
                                     lesson_date=date.today(), lesson_time=time(10, 0), approved_status=status)

    def assign(self, pupil_key=None, stage=1, notes=''):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('memory_trainer:assign', kwargs={'pk': self.piece.pk}),
                                    {'pupil': pupil_key or f'user_{self.pupil.id}', 'stage': stage, 'notes': notes})

    def assignment(self, **kwargs):
        defaults = {'piece': self.piece, 'teacher': self.teacher, 'student': self.pupil, 'stage': 1}
        defaults.update(kwargs)
        return MemoryAssignment.objects.create(**defaults)


class AssignTests(AssignmentTestBase):
    def test_assign_a_pupil(self):
        response = self.assign(stage=4, notes='Learn B first')
        self.assertEqual(response.status_code, 302)
        a = MemoryAssignment.objects.get()
        self.assertEqual((a.student, a.child_profile, a.stage, a.notes), (self.pupil, None, 4, 'Learn B first'))
        change = MemoryStageChange.objects.get()
        self.assertEqual((change.to_stage, change.reason, change.changed_by), (4, 'started', 'teacher'))
        detail = self.client.get(reverse('memory_trainer:piece_detail', kwargs={'pk': self.piece.pk}))
        self.assertContains(detail, 'Stage 4: Section starts')
        self.assertEqual(self.client.get(reverse('memory_trainer:piece_list')).context['pieces'][0].pupil_count, 1)

    def test_pupil_is_emailed(self):
        mail.outbox.clear()
        self.assign(notes='Learn B first')
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ['pupil@example.com'])
        self.assertIn('You have a new piece to memorise: Memoriser Test', message.subject)
        a = MemoryAssignment.objects.get()
        self.assertIn(reverse('memory_trainer:pupil_player', kwargs={'pk': a.pk}), message.body)
        self.assertIn('Learn B first', message.body)

    def test_no_email_when_assigning_fails(self):
        mail.outbox.clear()
        self.assign(f'user_{self.other_teacher.id}')
        self.assertEqual(len(mail.outbox), 0)

    def test_only_pupils_with_an_accepted_lesson(self):
        stranger = self.make_user('stranger')
        pending = self.make_user('pending')
        self.make_lesson(self.teacher, pending, status=Lesson.ApprovalStatus.PENDING)
        other = self.make_user('others_pupil')
        self.make_lesson(self.other_teacher, other)
        form = self.client.get(reverse('memory_trainer:assign', kwargs={'pk': self.piece.pk})).context['form']
        keys = [k for k, _ in form.fields['pupil'].choices]
        self.assertEqual(keys, ['', f'user_{self.pupil.id}'])
        for user in (stranger, pending, other):
            response = self.assign(f'user_{user.id}')
            self.assertEqual(response.status_code, 200)
        self.assertFalse(MemoryAssignment.objects.exists())

    def test_deleted_lessons_do_not_count(self):
        Lesson.objects.filter(student=self.pupil).update(is_deleted=True)
        self.assertEqual(self.assign().status_code, 200)
        self.assertFalse(MemoryAssignment.objects.exists())

    def test_guardian_assigns_each_child(self):
        guardian = self.make_user('parent')
        guardian.profile.is_guardian = True
        guardian.profile.save()
        child = ChildProfile.objects.create(guardian=guardian, first_name='Ada', last_name='Lovelace',
                                            date_of_birth=date(2015, 1, 1))
        self.make_lesson(self.teacher, guardian)
        self.assertEqual(self.assign(f'child_{child.id}').status_code, 302)
        a = MemoryAssignment.objects.get()
        self.assertEqual((a.student, a.child_profile), (guardian, child))
        self.assertEqual(a.student_display, 'Ada Lovelace')
        self.assertEqual(mail.outbox[-1].to, ['parent@example.com'])
        self.assertIn('Ada has a new piece to memorise', mail.outbox[-1].subject)
        self.assertIn("bits of Ada's part drop out", mail.outbox[-1].body)

    def test_no_duplicate_active_assignment(self):
        self.assign()
        response = self.assign()
        self.assertContains(response, 'already has this piece')
        self.assertEqual(MemoryAssignment.objects.count(), 1)

    def test_not_until_the_pupil_part_is_ready(self):
        self.part.status = MemoryPart.Status.PROCESSING
        self.part.save()
        self.assign()
        self.assertFalse(MemoryAssignment.objects.exists())

    def test_other_teacher_cannot_assign_or_see_progress(self):
        a = self.assignment()
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.assign().status_code, 404)
        self.assertEqual(self.client.get(reverse('memory_trainer:assignment_detail', kwargs={'pk': a.pk})).status_code, 404)


class TeacherProgressTests(AssignmentTestBase):
    def test_set_named_stage_and_free_settings(self):
        a = self.assignment()
        url = reverse('memory_trainer:assignment_detail', kwargs={'pk': a.pk})
        self.client.post(url, {'kind': 'stage', 'stage': 5})
        a.refresh_from_db()
        self.assertEqual((a.stage, a.custom_settings), (5, None))
        self.client.post(url, {'kind': 'custom', 'gaps': 'G4', 'start': 'section', 'lead_in': '4'})
        a.refresh_from_db()
        self.assertEqual(a.custom_settings, {'gaps': 'G4', 'start': 'section', 'lead_in': 4})
        self.assertIn('Own settings', a.stage_label)
        # Free settings that match a named stage become that stage
        self.client.post(url, {'kind': 'custom', 'gaps': 'G3', 'start': 'landmark', 'lead_in': ''})
        a.refresh_from_db()
        self.assertEqual((a.stage, a.custom_settings), (8, None))
        history = list(a.stage_changes.order_by('at', 'id').values_list('from_stage', 'to_stage'))
        self.assertEqual(history, [(1, 5), (5, None), (None, 8)])

    def test_bad_stage_form(self):
        a = self.assignment()
        response = self.client.post(reverse('memory_trainer:assignment_detail', kwargs={'pk': a.pk}),
                                    {'kind': 'custom', 'gaps': 'G9', 'start': 'section'})
        self.assertEqual(response.status_code, 200)
        a.refresh_from_db()
        self.assertEqual(a.stage, 1)

    def test_progress_page_shows_log(self):
        a = self.assignment()
        MemoryRun.objects.create(assignment=a, stage=1, settings={}, mode='run_through', rating='solid')
        MemoryRun.objects.create(assignment=a, stage=1, settings={}, mode='run_through')
        response = self.client.get(reverse('memory_trainer:assignment_detail', kwargs={'pk': a.pk}))
        self.assertContains(response, 'Practice log')
        self.assertEqual(response.context['summary']['total'], 2)
        self.assertEqual(response.context['summary']['solid'], 1)
        self.assertEqual(response.context['summary']['recent_days'], 1)
        self.assertContains(response, 'Not rated')

    def test_stop_access_keeps_the_log(self):
        a = self.assignment()
        MemoryRun.objects.create(assignment=a, stage=1, settings={}, mode='run_through')
        self.client.post(reverse('memory_trainer:assignment_active', kwargs={'pk': a.pk}), {'active': '0'})
        a.refresh_from_db()
        self.assertFalse(a.is_active)
        self.assertEqual(a.runs.count(), 1)
        # ...and the piece can be assigned to the pupil again
        self.assertEqual(self.assign().status_code, 302)


class PupilTests(AssignmentTestBase):
    def setUp(self):
        super().setUp()
        self.a = self.assignment(stage=8, notes='Try starting at the D.S.')
        self.client.force_login(self.pupil)

    def test_my_pieces_and_menu_link(self):
        response = self.client.get(reverse('memory_trainer:my_pieces'))
        self.assertContains(response, 'Memoriser Test')
        self.assertContains(response, 'Anywhere')
        self.assertContains(response, '<i class="fas fa-brain mr-1"></i>Memory Trainer', html=False)

    def test_dashboard_tile_and_quick_action(self):
        response = self.client.get(reverse('private_teaching:student_dashboard'))
        self.assertContains(response, '<i class="fas fa-brain mr-2"></i>Memory Trainer', html=False)
        self.assertContains(response, '1 piece to memorise')
        self.assertContains(response, 'not practised yet')
        MemoryRun.objects.create(assignment=self.a, stage=8, settings={}, mode='cold_start')
        response = self.client.get(reverse('private_teaching:student_dashboard'))
        self.assertContains(response, 'last practised')
        self.a.is_active = False
        self.a.save()
        response = self.client.get(reverse('private_teaching:student_dashboard'))
        self.assertNotContains(response, '<i class="fas fa-brain mr-2"></i>Memory Trainer', html=False)
        self.assertNotContains(response, 'to memorise')

    def test_no_menu_link_without_pieces(self):
        self.a.is_active = False
        self.a.save()
        response = self.client.get(reverse('memory_trainer:my_pieces'))
        self.assertContains(response, 'No pieces yet')
        self.assertNotContains(response, '<i class="fas fa-brain mr-1"></i>Memory Trainer', html=False)

    def test_player_page(self):
        response = self.client.get(reverse('memory_trainer:pupil_player', kwargs={'pk': self.a.pk}))
        self.assertContains(response, 'Start anywhere in the piece with only a count-in.')
        self.assertContains(response, 'Try starting at the D.S.')
        config = response.context['player_config']
        self.assertEqual([p['url'] for p in config['parts']],
                         [reverse('memory_trainer:part_audio', kwargs={'part_pk': self.part.pk})])
        self.assertNotIn('planUrl', config)

    def test_run_is_logged_without_bar_numbers(self):
        self.a.metronome = 'gaps'
        self.a.save()
        response = self.client.post(reverse('memory_trainer:run_start', kwargs={'pk': self.a.pk}))
        self.assertEqual(response.status_code, 200)
        plan = response.json()
        self.assertNotIn('bars', plan)  # R32
        self.assertEqual(plan['metronome'], 'gaps')
        run = MemoryRun.objects.get()
        self.assertEqual(str(run.id), plan['run_id'])
        self.assertEqual((run.stage, run.mode, run.start_landmark, run.plan_seed),
                         (8, 'cold_start', plan['start_label'], plan['seed']))
        self.assertEqual(run.settings, {'gaps': 'G3', 'start': 'landmark', 'lead_in': None})

        rate = self.client.post(plan['rate_url'], {'rating': 'shaky'})
        self.assertEqual(rate.json()['label'], 'Shaky')
        run.refresh_from_db()
        self.assertEqual(run.rating, 'shaky')
        self.assertIsNotNone(run.rated_at)
        self.assertEqual(self.client.post(plan['rate_url'], {'rating': 'great'}).status_code, 400)

    def test_free_settings_are_used(self):
        self.a.custom_settings = {'gaps': 'full', 'start': 'beginning', 'lead_in': None}
        self.a.save()
        plan = self.client.post(reverse('memory_trainer:run_start', kwargs={'pk': self.a.pk})).json()
        self.assertEqual(plan['share'], 1.0)
        run = MemoryRun.objects.get()
        self.assertEqual((run.stage, run.mode), (None, 'run_through'))

    def test_metronome_choice_is_saved(self):
        url = reverse('memory_trainer:pupil_metronome', kwargs={'pk': self.a.pk})
        self.assertEqual(self.client.post(url, {'metronome': 'off'}).status_code, 200)
        self.a.refresh_from_db()
        self.assertEqual(self.a.metronome, 'off')
        self.assertEqual(self.client.post(url, {'metronome': 'loud'}).status_code, 400)

    def test_part_audio_redirects_to_a_signed_link(self):
        response = self.client.get(reverse('memory_trainer:part_audio', kwargs={'part_pk': self.part.pk}))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/audioplayer/files/', response['Location'])

    def test_other_pupils_are_kept_out(self):
        other = self.make_user('other_pupil')
        self.client.force_login(other)
        for name in ('pupil_player',):
            self.assertEqual(self.client.get(reverse(f'memory_trainer:{name}', kwargs={'pk': self.a.pk})).status_code, 404)
        self.assertEqual(self.client.post(reverse('memory_trainer:run_start', kwargs={'pk': self.a.pk})).status_code, 404)
        self.assertEqual(self.client.get(reverse('memory_trainer:part_audio', kwargs={'part_pk': self.part.pk})).status_code, 404)
        run = MemoryRun.objects.create(assignment=self.a, stage=8, settings={}, mode='cold_start')
        self.assertEqual(self.client.post(reverse('memory_trainer:run_rate', kwargs={'run_pk': run.pk}),
                                          {'rating': 'solid'}).status_code, 404)

    def test_stopped_access_closes_everything(self):
        self.a.is_active = False
        self.a.save()
        self.assertEqual(self.client.get(reverse('memory_trainer:pupil_player', kwargs={'pk': self.a.pk})).status_code, 404)
        self.assertEqual(self.client.post(reverse('memory_trainer:run_start', kwargs={'pk': self.a.pk})).status_code, 404)
        self.assertEqual(self.client.get(reverse('memory_trainer:part_audio', kwargs={'part_pk': self.part.pk})).status_code, 404)

    def test_pupils_cannot_reach_teacher_pages(self):
        for url in (reverse('memory_trainer:assignment_detail', kwargs={'pk': self.a.pk}),
                    reverse('memory_trainer:piece_detail', kwargs={'pk': self.piece.pk})):
            self.assertNotEqual(self.client.get(url).status_code, 200)

    def test_unready_piece_shows_a_message(self):
        self.part.status = MemoryPart.Status.PROCESSING
        self.part.save()
        response = self.client.get(reverse('memory_trainer:pupil_player', kwargs={'pk': self.a.pk}))
        self.assertContains(response, 'still getting this piece ready')
        self.assertEqual(self.client.post(reverse('memory_trainer:run_start', kwargs={'pk': self.a.pk})).status_code, 400)
