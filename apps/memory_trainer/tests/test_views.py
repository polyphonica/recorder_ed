"""
Teacher pages and the upload -> convert -> import flow.

The flow tests need ffmpeg/ffprobe and are skipped without them. Celery
tasks run straight away here (as on staging, which runs them eagerly).
"""
import array
import os
import shutil
import subprocess
import tempfile
import wave
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.memory_trainer.score_import import midi
from apps.memory_trainer.models import MemoryPart, MemoryPiece
from apps.memory_trainer.services import part_name_from_filename
from apps.core.tasks import send_email_task
from apps.memory_trainer.tasks import import_piece, process_part

FIXTURES = os.path.join(os.path.dirname(__file__), 'fixtures')
User = get_user_model()


def ffmpeg_works():
    for tool in ('ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            return False
        try:
            if subprocess.run([tool, '-version'], capture_output=True, timeout=10).returncode != 0:
                return False
        except (OSError, subprocess.TimeoutExpired):
            return False
    return True


HAS_FFMPEG = ffmpeg_works()
RATE = 8000


def wav_bytes(seconds, clicks=(), tone=False):
    """Mono 8 kHz WAV: silence, short clicks at the given times, or a quiet tone."""
    n = int(seconds * RATE)
    samples = array.array('h', [0]) * n
    if tone:
        for i in range(0, n, 20):
            samples[i] = 3000
    for t in clicks:
        start = int(t * RATE)
        for i in range(start, min(n, start + 200)):
            samples[i] = 20000 if (i - start) % 4 < 2 else -20000
    path = tempfile.mktemp(suffix='.wav')
    try:
        with wave.open(path, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(samples.tobytes())
        with open(path, 'rb') as fh:
            return fh.read()
    finally:
        os.remove(path)


def fixture(name, upload_name=None, content_type='application/octet-stream'):
    with open(os.path.join(FIXTURES, name), 'rb') as fh:
        return SimpleUploadedFile(upload_name or name, fh.read(), content_type=content_type)


class MemoryTrainerTestBase(TestCase):
    def setUp(self):
        self.private_root = tempfile.mkdtemp()
        self.override = override_settings(PRIVATE_MEDIA_ROOT=self.private_root, PRIVATE_MEDIA_X_ACCEL=False,
                                          ALLOWED_HOSTS=['testserver'])
        self.override.enable()
        for task in (import_piece, process_part, send_email_task):
            patcher = mock.patch.object(task, 'delay', side_effect=task)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.teacher = self.make_user('teacher', teacher=True)
        self.other_teacher = self.make_user('other', teacher=True)
        self.client.force_login(self.teacher)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.private_root, ignore_errors=True)

    def make_user(self, username, teacher=False):
        user = User.objects.create_user(username=username, email=f'{username}@example.com', password='pw')
        profile = user.profile
        profile.is_teacher = teacher
        profile.is_student = not teacher
        profile.profile_completed = True
        profile.email_verified = True
        profile.save()
        return user

    def create_piece(self, name='memoriser_test', title='Memoriser Test'):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse('memory_trainer:piece_create'), {
                'title': title,
                'midi_file': fixture(f'{name}.mid', f'{title}.mid', 'audio/midi'),
                'musicxml_file': fixture(f'{name}.musicxml', f'{title}.musicxml', 'application/xml'),
            })
        self.assertEqual(response.status_code, 302, getattr(response, 'context', None) and response.context['form'].errors)
        return MemoryPiece.objects.get(title=title)

    def add_part(self, piece, filename, data, **extra):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('memory_trainer:part_create', kwargs={'pk': piece.pk}),
                                    {'audio': SimpleUploadedFile(filename, data, content_type='audio/wav'),
                                     **extra})


class PieceTests(MemoryTrainerTestBase):
    def test_create_reads_score_and_waits_for_parts(self):
        piece = self.create_piece()
        self.assertEqual(piece.status, MemoryPiece.Status.INCOMPLETE)
        self.assertEqual(piece.import_report['played_bars'], 32)
        self.assertEqual(piece.import_report['missing_parts'], ["the pupil's part"])
        self.assertEqual(piece.midi_filename, 'Memoriser Test.mid')
        self.assertTrue(piece.midi_file.name.startswith(f'memory_trainer/{piece.pk}/'))
        response = self.client.get(reverse('memory_trainer:piece_detail', kwargs={'pk': piece.pk}))
        self.assertContains(response, 'Nearly there')
        self.assertContains(response, 'Start, phrase 2')
        # The private-teaching menu bar shows here, with Memory Trainer under Resources
        self.assertContains(response, '<i class="fas fa-brain mr-2"></i>Memory Trainer', html=False)

    def test_preview_plan(self):
        piece = self.create_piece()
        url = reverse('memory_trainer:preview_plan', kwargs={'pk': piece.pk})
        plan = self.client.get(url, {'stage': 8, 'start': 'P12@1|2', 'metronome': 'gaps', 'seed': 5}).json()
        self.assertEqual(plan['start_label'], 'Start, phrase 2, second time')
        self.assertEqual(plan['metronome'], 'gaps')
        self.assertEqual(plan['seed'], 5)
        self.assertEqual(plan['gaps'][0]['from'], plan['start'])
        self.assertIsNotNone(plan['count_in'])
        self.assertIn('bars', plan)  # teacher plans carry bar numbers
        # Random start and gaps when no start or seed is given
        self.assertEqual(self.client.get(url, {'stage': 1}).status_code, 200)
        self.assertEqual(self.client.get(url, {'stage': 12}).status_code, 400)
        self.assertEqual(self.client.get(url, {'stage': 4, 'start': 'Z|1'}).status_code, 400)

    def test_preview_plan_is_the_teachers_only(self):
        piece = self.create_piece()
        self.client.force_login(self.other_teacher)
        response = self.client.get(reverse('memory_trainer:preview_plan', kwargs={'pk': piece.pk}), {'stage': 1})
        self.assertEqual(response.status_code, 404)

    def test_bad_files_rejected_by_form(self):
        response = self.client.post(reverse('memory_trainer:piece_create'), {
            'title': 'X',
            'midi_file': SimpleUploadedFile('x.mid', b'nope'),
            'musicxml_file': SimpleUploadedFile('x.pdf', b'%PDF'),
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('midi_file', response.context['form'].errors)
        self.assertIn('musicxml_file', response.context['form'].errors)
        self.assertFalse(MemoryPiece.objects.exists())

    def test_mismatched_score_files_need_attention_and_email(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('memory_trainer:piece_create'), {
                'title': 'Mixed up',
                'midi_file': fixture('allegro.mid'),
                'musicxml_file': fixture('memoriser_test.musicxml'),
            })
        piece = MemoryPiece.objects.get()
        self.assertEqual(piece.status, MemoryPiece.Status.ERROR)
        from django.core import mail
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Mixed up', mail.outbox[0].subject)

    def test_other_teachers_cannot_see_or_change(self):
        piece = self.create_piece()
        self.client.force_login(self.other_teacher)
        for name in ('piece_detail', 'piece_edit', 'piece_delete'):
            self.assertEqual(self.client.get(reverse(f'memory_trainer:{name}', kwargs={'pk': piece.pk})).status_code, 404)
        self.assertEqual(self.client.post(reverse('memory_trainer:piece_reimport', kwargs={'pk': piece.pk})).status_code, 404)
        self.assertEqual(self.client.get(reverse('memory_trainer:piece_list')).context['pieces'].count(), 0)

    def test_students_are_kept_out(self):
        student = self.make_user('pupil')
        self.client.force_login(student)
        response = self.client.get(reverse('memory_trainer:piece_list'))
        self.assertNotEqual(response.status_code, 200)

    def test_landmark_names(self):
        piece = self.create_piece('allegro', 'Allegro')
        form_data = {f'lm_{i}': '' for i in range(14)}
        form_data['lm_0'] = 'Opening theme'
        form_data['lm_1'] = 'B'  # same as the score: not stored
        self.client.post(reverse('memory_trainer:landmark_names', kwargs={'pk': piece.pk}), form_data)
        piece.refresh_from_db()
        self.assertEqual(piece.landmark_names, {'A': 'Opening theme'})
        self.assertEqual(piece.landmarks()[0]['name'], 'Opening theme')
        response = self.client.get(reverse('memory_trainer:piece_detail', kwargs={'pk': piece.pk}))
        self.assertContains(response, 'Opening theme, second time')

    def test_reupload_keeps_landmark_names(self):
        piece = self.create_piece('allegro', 'Allegro')
        piece.landmark_names = {'C': 'Development'}
        piece.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('memory_trainer:piece_edit', kwargs={'pk': piece.pk}), {
                'title': 'Allegro',
                'musicxml_file': fixture('allegro.musicxml'),
            })
        piece.refresh_from_db()
        self.assertEqual(piece.landmark_names, {'C': 'Development'})
        self.assertEqual(piece.status, MemoryPiece.Status.INCOMPLETE)

    def test_delete_removes_files(self):
        piece = self.create_piece()
        path = piece.midi_file.path
        self.assertTrue(os.path.exists(path))
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('memory_trainer:piece_delete', kwargs={'pk': piece.pk}))
        self.assertFalse(MemoryPiece.objects.exists())
        self.assertFalse(os.path.exists(path))


class PartFlowTests(MemoryTrainerTestBase):
    LENGTH = 61.0   # the Memoriser Test plays for 59.47 s; exported audio has a tail

    def setUp(self):
        super().setUp()
        if not HAS_FFMPEG:
            self.skipTest('ffmpeg not installed')
        self.piece = self.create_piece()

    def click_track(self, shift=0.0):
        """Clicks where the MIDI's Wood Block notes are, plus a count-in bar."""
        with open(os.path.join(FIXTURES, 'memoriser_test.mid'), 'rb') as fh:
            m = midi.parse(fh.read())
        times = [m.tick_to_seconds(t) for t, _ in m.track_named('Wood Block').notes]
        return wav_bytes(self.LENGTH, clicks=[0.0, 0.6, 1.2, 1.8] + [t + shift for t in times])

    def test_full_setup_becomes_ready(self):
        self.add_part(self.piece, 'Memoriser Test 01 Alto Recorder.wav', wav_bytes(self.LENGTH, tone=True))
        self.add_part(self.piece, 'Memoriser Test 02 Piano 03 Piano.wav', wav_bytes(self.LENGTH, tone=True))
        self.add_part(self.piece, 'Memoriser Test 04 Wood Block.wav', self.click_track())
        self.piece.refresh_from_db()
        parts = {p.name: p for p in self.piece.parts.all()}
        self.assertEqual({n: p.role for n, p in parts.items()},
                         {'Alto Recorder': 'pupil', 'Piano': 'accompaniment', 'Wood Block': 'click'})
        for p in parts.values():
            self.assertEqual(p.status, MemoryPart.Status.READY, p.failure_reason)
            self.assertFalse(p.original_file)
            self.assertTrue(p.audio_file.name.startswith(f'audioplayer/memory_trainer/{self.piece.pk}/'))
            self.assertTrue(p.audio_file.name.endswith('.m4a'))
        self.assertEqual(self.piece.status, MemoryPiece.Status.READY, self.piece.import_report)
        # One successful import per part upload (the pupil's part alone is enough)
        self.assertEqual(self.piece.revision, 3)
        self.assertLessEqual(abs(self.piece.import_report['click_offset_ms']), 10)
        self.assertAlmostEqual(self.piece.structure['click_first_onset'], 2.4, delta=0.011)
        self.assertIn('before the music starts', ' '.join(self.piece.import_report['warnings']))
        # No original upload is left behind
        originals = os.path.join(self.private_root, 'memory_trainer', str(self.piece.pk), 'originals')
        self.assertEqual(os.listdir(originals) if os.path.isdir(originals) else [], [])

        # The check page offers the audio through signed links
        response = self.client.get(reverse('memory_trainer:piece_detail', kwargs={'pk': self.piece.pk}))
        self.assertContains(response, '/audioplayer/files/')
        # ...and each phrase start can be played from
        self.assertEqual([p['name'] for p in response.context['listen_parts']],
                         ['Alto Recorder', 'Piano', 'Wood Block'])
        self.assertContains(response, 'title="Play from here"', count=2)
        # ...and the teacher can try each stage with the same player
        self.assertContains(response, 'Try a stage')
        self.assertContains(response, 'js/memoriser-player.js')
        self.assertEqual(len(response.context['stages']), 9)
        self.assertEqual(response.context['player_config']['clickFirstOnset'],
                         self.piece.structure['click_first_onset'])

    def test_late_click_audio_fails_import(self):
        self.add_part(self.piece, 'Alto Recorder.wav', wav_bytes(self.LENGTH, tone=True))
        self.add_part(self.piece, 'Wood Block.wav', self.click_track(shift=0.2))
        self.piece.refresh_from_db()
        self.assertEqual(self.piece.status, MemoryPiece.Status.ERROR)
        self.assertIn('later than the MIDI', ' '.join(self.piece.import_report['errors']))

    def test_parts_of_different_lengths_fail(self):
        self.add_part(self.piece, 'Alto Recorder.wav', wav_bytes(self.LENGTH, tone=True))
        self.add_part(self.piece, 'Wood Block.wav', wav_bytes(self.LENGTH + 0.5, clicks=[2.4]))
        self.piece.refresh_from_db()
        self.assertEqual(self.piece.status, MemoryPiece.Status.ERROR)
        self.assertIn("aren't all the same length", ' '.join(self.piece.import_report['errors']))

    def test_second_pupil_part_refused(self):
        self.add_part(self.piece, 'Alto Recorder.wav', wav_bytes(self.LENGTH, tone=True))
        response = self.add_part(self.piece, 'Descant.wav', wav_bytes(self.LENGTH, tone=True), role='pupil')
        self.assertEqual(response.status_code, 200)
        self.assertIn('role', response.context['form'].errors)

    def test_remove_part_reimports(self):
        self.add_part(self.piece, 'Alto Recorder.wav', wav_bytes(self.LENGTH, tone=True))
        part = self.piece.parts.get()
        audio_path = part.audio_file.path
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('memory_trainer:part_delete', kwargs={'pk': self.piece.pk, 'part_pk': part.pk}))
        self.piece.refresh_from_db()
        self.assertEqual(self.piece.status, MemoryPiece.Status.INCOMPLETE)
        self.assertFalse(os.path.exists(audio_path))

    def test_unreadable_audio_fails_part(self):
        self.add_part(self.piece, 'Alto Recorder.wav', b'RIFF0000WAVEjunk')
        part = self.piece.parts.get()
        self.assertEqual(part.status, MemoryPart.Status.FAILED)
        self.piece.refresh_from_db()
        self.assertEqual(self.piece.status, MemoryPiece.Status.ERROR)


class PartNameTests(TestCase):
    def test_sibelius_names(self):
        self.assertEqual(part_name_from_filename('Memoriser Test 01 Alto Recorder.aiff'), 'Alto Recorder')
        self.assertEqual(part_name_from_filename('4 Allegro from Sonata in F Major 02 Piano 03 Piano.aiff'), 'Piano')
        self.assertEqual(part_name_from_filename('Wood Block.wav'), 'Wood Block')
