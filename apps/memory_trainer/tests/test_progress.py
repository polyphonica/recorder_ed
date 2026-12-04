"""
Milestone 5: stage suggestions (R18) and learning the last section first (R24).
"""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from apps.memory_trainer.models import MemoryAssignment, MemoryRun, MemoryStageChange
from apps.memory_trainer.progress import span_info, span_starts, suggestion
from apps.memory_trainer.services import set_stage
from apps.memory_trainer.tests.test_assignments import AssignmentTestBase
from apps.memory_trainer.tests.test_runplan import PIECE


class ProgressTestBase(AssignmentTestBase):
    def setUp(self):
        super().setUp()
        # Sections A-F every 8 bars (A at the very start)
        self.piece.structure = PIECE
        self.piece.save(update_fields=['structure'])
        self.a = self.assignment(stage=4)
        MemoryAssignment.objects.filter(pk=self.a.pk).update(created_at=timezone.now() - timedelta(days=30))
        self.a.refresh_from_db()
        self.client.force_login(self.pupil)

    def runs(self, *ratings, days_ago=(0,), stage=None, span=None):
        """Rated runs made now, in order; days_ago (cycled) moves them back whole days."""
        for i, rating in enumerate(ratings):
            run = MemoryRun.objects.create(assignment=self.a, stage=stage or self.a.stage, settings={},
                                           mode='run_through', rating=rating, span=span)
            ago = days_ago[i % len(days_ago)]
            if ago:
                MemoryRun.objects.filter(pk=run.pk).update(started_at=run.started_at - timedelta(days=ago))

    def backdate_changes(self, days=10):
        MemoryStageChange.objects.filter(assignment=self.a).update(at=timezone.now() - timedelta(days=days))

    def rate(self, rating):
        start = self.client.post(reverse('memory_trainer:run_start', kwargs={'pk': self.a.pk})).json()
        return start, self.client.post(start['rate_url'], {'rating': rating}).json()


class SuggestionTests(ProgressTestBase):
    def test_move_up_needs_three_solid_on_two_days(self):
        self.runs('solid', 'solid', 'solid')
        self.assertIsNone(suggestion(self.a), 'all on one day')
        MemoryRun.objects.all().delete()
        self.runs('solid', 'solid', 'solid', days_ago=(2, 1, 0))
        self.assertEqual(suggestion(self.a), {'direction': 'up', 'to_stage': 5, 'to_name': 'Shorter run-up'})

    def test_any_other_rating_in_the_last_three_stops_it(self):
        self.runs('solid', 'shaky', 'solid', days_ago=(2, 1, 0))
        self.assertIsNone(suggestion(self.a))
        self.runs('lost', 'lost', 'shaky')
        self.assertIsNone(suggestion(self.a))

    def test_move_back_after_three_lost(self):
        self.runs('lost', 'lost', 'lost')
        self.assertEqual(suggestion(self.a)['direction'], 'down')
        self.assertEqual(suggestion(self.a)['to_stage'], 3)

    def test_ends_of_the_stage_list(self):
        set_stage(self.a, stage=1)
        self.runs('lost', 'lost', 'lost')
        self.assertIsNone(suggestion(self.a))
        set_stage(self.a, stage=9)
        self.runs('solid', 'solid', 'solid', days_ago=(2, 1, 0))
        self.assertIsNone(suggestion(self.a))

    def test_unrated_runs_and_other_stages_dont_count(self):
        self.runs('solid', 'solid', days_ago=(2, 1))
        self.runs('', '')  # stopped without a rating
        self.runs('solid', stage=3)
        self.assertIsNone(suggestion(self.a))
        self.runs('solid')
        self.assertEqual(suggestion(self.a)['direction'], 'up')

    def test_runs_before_a_stage_change_dont_count(self):
        self.runs('solid', 'solid', 'solid', days_ago=(2, 1, 0))
        set_stage(self.a, stage=5)
        set_stage(self.a, stage=4)
        self.assertIsNone(suggestion(self.a))

    def test_no_suggestions_on_the_teachers_own_settings(self):
        set_stage(self.a, settings={'gaps': 'G2', 'start': 'landmark', 'lead_in': 4})
        self.runs('lost', 'lost', 'lost', stage=None)
        MemoryRun.objects.update(stage=None)
        self.assertIsNone(suggestion(self.a))

    def test_unchanged_stage_isnt_recorded(self):
        before = MemoryStageChange.objects.count()
        self.assertFalse(set_stage(self.a, stage=4))
        self.assertEqual(MemoryStageChange.objects.count(), before)

    def test_rating_returns_the_suggestion(self):
        self.runs('solid', 'solid', days_ago=(2, 1))
        _, rated = self.rate('solid')
        self.assertEqual(rated['suggestion']['to_stage'], 5)
        self.assertIsNone(rated['span_grew'])
        page = self.client.get(reverse('memory_trainer:pupil_player', kwargs={'pk': self.a.pk}))
        self.assertContains(page, 'Ready for <strong>Shorter run-up</strong>?', html=False)

    def test_pupil_accepts(self):
        self.runs('solid', 'solid', 'solid', days_ago=(2, 1, 0))
        response = self.client.post(reverse('memory_trainer:suggestion_answer', kwargs={'pk': self.a.pk}),
                                    {'answer': 'move'})
        self.assertRedirects(response, reverse('memory_trainer:pupil_player', kwargs={'pk': self.a.pk}))
        self.a.refresh_from_db()
        self.assertEqual(self.a.stage, 5)
        change = self.a.stage_changes.order_by('-at').first()
        self.assertEqual((change.from_stage, change.to_stage, change.changed_by, change.reason),
                         (4, 5, 'pupil', 'suggested_up'))
        self.assertIsNone(suggestion(self.a))

    def test_pupil_stays_and_needs_three_fresh_runs(self):
        self.runs('lost', 'lost', 'lost')
        self.client.post(reverse('memory_trainer:suggestion_answer', kwargs={'pk': self.a.pk}), {'answer': 'stay'})
        self.a.refresh_from_db()
        self.assertEqual(self.a.stage, 4)
        change = self.a.stage_changes.order_by('-at').first()
        self.assertEqual((change.reason, change.settings), ('stayed', {'declined': 'down'}))
        self.assertIsNone(suggestion(self.a))
        self.runs('lost', 'lost')
        self.assertIsNone(suggestion(self.a))
        self.runs('lost')
        self.assertEqual(suggestion(self.a)['direction'], 'down')

    def test_answering_with_nothing_waiting_changes_nothing(self):
        self.client.post(reverse('memory_trainer:suggestion_answer', kwargs={'pk': self.a.pk}), {'answer': 'move'})
        self.a.refresh_from_db()
        self.assertEqual(self.a.stage, 4)
        self.assertFalse(self.a.stage_changes.exists())

    def test_teacher_sees_the_waiting_suggestion(self):
        self.runs('solid', 'solid', 'solid', days_ago=(2, 1, 0))
        self.client.force_login(self.teacher)
        page = self.client.get(reverse('memory_trainer:assignment_detail', kwargs={'pk': self.a.pk}))
        self.assertContains(page, 'the pupil is being offered stage 5, Shorter run-up')


class LastSectionFirstTests(ProgressTestBase):
    def setUp(self):
        super().setUp()
        self.piece.last_section_first = True
        self.piece.save(update_fields=['last_section_first'])
        set_stage(self.a, stage=1)

    def test_span_starts(self):
        self.assertEqual([s and s['label'] for s in span_starts(self.piece)], [None, 'B', 'C', 'D', 'E', 'F'])
        self.assertEqual(span_info(self.a), {'label': 'F', 'included': 1, 'total': 6})

    def test_stage_one_starts_at_the_last_section(self):
        start, _ = self.rate('shaky')
        self.assertEqual((start['start'], start['start_label']), (80.0, 'F'))
        self.assertEqual(MemoryRun.objects.get().span, 1)
        # 4 bars of all parts before F, no click count-in
        self.assertEqual(start['lead_in'], {'from': 72.0, 'to': 80.0})
        self.assertIsNone(start['count_in'])

    def test_recorder_plays_the_first_two_bars_of_the_span(self):
        for span in range(1, 6):
            MemoryAssignment.objects.filter(pk=self.a.pk).update(span_sections=span)
            self.a.refresh_from_db()
            for _ in range(15):
                start, _ = self.rate('shaky')
                self.assertTrue(start['gaps'], 'stage 1 still has gaps')
                self.assertGreaterEqual(start['gaps'][0]['from'], start['start'] + 4.0 - 1e-6,
                                        f"gap in the first 2 bars from {start['start_label']}")

    def test_two_solid_in_a_row_adds_the_section_before(self):
        _, first = self.rate('solid')
        self.assertIsNone(first['span_grew'])
        _, second = self.rate('solid')
        self.assertEqual(second['span_grew'], 'E')
        self.a.refresh_from_db()
        self.assertEqual(self.a.span_sections, 2)
        start, _ = self.rate('shaky')
        self.assertEqual(start['start_label'], 'E')
        change = self.a.stage_changes.order_by('-at').first()
        self.assertEqual((change.reason, change.settings), ('span', {'span_start': 'E'}))

    def test_a_shaky_run_breaks_the_pair(self):
        self.rate('solid')
        self.rate('shaky')
        _, rated = self.rate('solid')
        self.assertIsNone(rated['span_grew'])
        _, rated = self.rate('solid')
        self.assertEqual(rated['span_grew'], 'E')

    def test_whole_piece_then_stage_up(self):
        MemoryAssignment.objects.filter(pk=self.a.pk).update(span_sections=5)
        self.a.refresh_from_db()
        self.backdate_changes()
        self.runs('solid', 'solid', 'solid', days_ago=(2, 1, 0), span=5)
        self.assertIsNone(suggestion(self.a), 'no move up while the span is short of the whole piece')
        _, rated = self.rate('solid')
        self.assertEqual(rated['span_grew'], 'the beginning')
        self.a.refresh_from_db()
        self.assertIsNone(span_info(self.a))
        start, _ = self.rate('solid')
        self.assertEqual(start['start'], 0.0)
        self.assertIsNone(MemoryRun.objects.order_by('-started_at').first().span)
        self.assertIsNone(suggestion(self.a), 'only one run since the span covered the whole piece')
        self.backdate_changes()
        MemoryRun.objects.filter(span=5).delete()
        self.runs('solid', 'solid', days_ago=(2, 1))
        self.assertEqual(suggestion(self.a)['to_stage'], 2)

    def test_three_lost_still_suggests_nothing_at_stage_one(self):
        self.runs('lost', 'lost', 'lost', span=1)
        self.assertIsNone(suggestion(self.a))

    def test_stage_two_uses_the_whole_piece(self):
        set_stage(self.a, stage=2)
        self.assertIsNone(span_info(self.a))
        start, _ = self.rate('solid')
        self.assertEqual(start['start'], 0.0)

    def test_pupil_and_teacher_pages(self):
        page = self.client.get(reverse('memory_trainer:pupil_player', kwargs={'pk': self.a.pk}))
        self.assertContains(page, 'Learning the end first: play from <strong>F</strong> to the end', html=False)
        self.client.force_login(self.teacher)
        page = self.client.get(reverse('memory_trainer:assignment_detail', kwargs={'pk': self.a.pk}))
        self.assertContains(page, 'Stage 1 runs from <strong>F</strong> to the end (1 of 6 sections)', html=False)
        self.assertNotContains(page, 'Back to the last section')

    def test_teacher_resets_the_span(self):
        MemoryAssignment.objects.filter(pk=self.a.pk).update(span_sections=3)
        self.client.force_login(self.teacher)
        response = self.client.post(reverse('memory_trainer:span_reset', kwargs={'pk': self.a.pk}))
        self.assertRedirects(response, reverse('memory_trainer:assignment_detail', kwargs={'pk': self.a.pk}))
        self.a.refresh_from_db()
        self.assertEqual(self.a.span_sections, 1)
        self.assertEqual(self.a.stage_changes.order_by('-at').first().reason, 'span_reset')
        page = self.client.get(reverse('memory_trainer:assignment_detail', kwargs={'pk': self.a.pk}))
        self.assertContains(page, 'back to the last section, by you')

    def test_other_pupils_and_teachers_cant_use_the_endpoints(self):
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.post(reverse('memory_trainer:span_reset', kwargs={'pk': self.a.pk})).status_code, 404)
        stranger = self.make_user('stranger')
        self.client.force_login(stranger)
        response = self.client.post(reverse('memory_trainer:suggestion_answer', kwargs={'pk': self.a.pk}),
                                    {'answer': 'move'})
        self.assertEqual(response.status_code, 404)

    def test_repeats_use_each_sections_last_playing(self):
        # Count-in bar, then A B A B C: A's first playing is the beginning
        structure = dict(PIECE)
        def section(key, *bars):
            return {'key': key, 'default_name': key, 'kind': 'section', 'index': bars[0] - 1, 'written': str(bars[0]),
                    'beat_q': 0.0, 'beat': '1',
                    'occurrences': [{'bar': b, 'time': (b - 1) * 2.0, 'pass': i + 1} for i, b in enumerate(bars)]}
        structure['landmarks'] = [section('A', 2, 18), section('B', 10, 26), section('C', 34)]
        self.piece.structure = structure
        self.piece.save(update_fields=['structure'])
        self.assertEqual([s and s['label'] for s in span_starts(self.piece)],
                         [None, 'A, second time', 'B, second time', 'C'])

    def test_piece_without_sections(self):
        structure = dict(PIECE, landmarks=[lm for lm in PIECE['landmarks'] if lm['kind'] != 'section'])
        self.piece.structure = structure
        self.piece.save(update_fields=['structure'])
        self.assertIsNone(span_info(self.a))
        start, _ = self.rate('solid')
        self.assertEqual(start['start'], 0.0)
