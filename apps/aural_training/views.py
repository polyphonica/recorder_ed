from itertools import groupby

from django.views.generic import TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q


def teacher_preview(user, child_profile=None):
    """
    Teachers practising as themselves see every step and level open, so they
    can try everything before deciding which pupils it suits (agreed 10 Dec
    2026). Never for a teacher's own children: they are real pupils.
    """
    return child_profile is None and hasattr(user, 'profile') and bool(user.profile.is_teacher)


def learner_has_teacher(user, child_profile=None):
    """True if this learner (the user, or one of their children) has a teacher on recorder-ed."""
    from apps.private_teaching.models import TeacherStudentApplication
    from lessons.models import Lesson

    if TeacherStudentApplication.objects.filter(applicant=user, child_profile=child_profile, status='accepted').exists():
        return True
    return Lesson.objects.filter(
        student=user, lesson_request__child_profile=child_profile, approved_status=Lesson.ApprovalStatus.ACCEPTED,
    ).exists()


def teacher_help_mode(user, child_profile=None):
    """
    What the trainer says when a learner is struggling (agreed 12 Dec 2026):
    'find' (no teacher yet: suggest one), 'ask' (they have a teacher, who can
    see their progress), or None (teachers practising as themselves).
    """
    if teacher_preview(user, child_profile):
        return None
    return 'ask' if learner_has_teacher(user, child_profile) else 'find'


def learner_context(request):
    """
    Who is practising: the user themselves, or one of their children
    (chosen with ?child=<id>). Returns template context for both pages.
    """
    from apps.accounts.models import ChildProfile
    from .models import SkillProgress, VoiceSettings

    user = request.user
    child_profiles = []
    selected_child = None
    if hasattr(user, 'profile') and user.profile.is_guardian:
        child_profiles = list(ChildProfile.objects.filter(guardian=user))
        wanted = request.GET.get('child', '')
        selected_child = next((c for c in child_profiles if str(c.id) == wanted), None)

    voice = VoiceSettings.objects.filter(student=user, child_profile=selected_child).first()
    scale_passed = SkillProgress.objects.filter(
        student=user, child_profile=selected_child, skill='scale.up', passed=True,
    ).exists()

    # Stage 1 (major keys, root position) or Stage 2 (minor keys and
    # inversions), chosen with ?stage=2 and kept when moving between tabs.
    stage = 2 if request.GET.get('stage') == '2' else 1
    child_part = f'child={selected_child.id}' if selected_child else ''

    def query(*parts):
        parts = [p for p in parts if p]
        return '?' + '&'.join(parts) if parts else ''

    return {
        'api_base_url': '/aural-training/api/',
        'child_profiles': child_profiles,
        'selected_child': selected_child,
        # Links between tabs keep the child and the stage.
        'child_query': query(child_part, 'stage=2' if stage == 2 else ''),
        'stage': stage,
        'stage1_query': query(child_part),
        'stage2_query': query(child_part, 'stage=2'),
        'voice_settings': voice,
        'scale_passed': scale_passed,
        'teacher_preview': teacher_preview(user, selected_child),
        'teacher_help': teacher_help_mode(user, selected_child),
    }


def visible_test_sets(user):
    """Aural test sets a user can see: their teachers' and shared ones (teachers: shared and their own)."""
    from .models import AuralTestSet
    from apps.private_teaching.models import TeacherStudentApplication

    if hasattr(user, 'profile') and user.profile.is_teacher:
        return AuralTestSet.objects.filter(Q(is_shared=True) | Q(created_by=user))
    teacher_ids = TeacherStudentApplication.objects.filter(
        applicant=user, status='accepted'
    ).values_list('teacher_id', flat=True)
    return AuralTestSet.objects.filter(Q(is_shared=True) | Q(created_by_id__in=teacher_ids))


class OverviewView(LoginRequiredMixin, TemplateView):
    """
    The aural trainer's front page: a card for each part with where the
    learner has got to, and a button back to whatever they practised last.
    """
    template_name = 'aural_training/overview.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(learner_context(self.request))
        context['active_tab'] = 'overview'

        from .summary import learner_aural_summary
        user = self.request.user
        summary = learner_aural_summary(user, context['selected_child'])
        context['summary'] = summary

        def latest(dates):
            dates = [d for d in dates if d]
            return max(dates) if dates else None

        stage = context['stage']
        if stage == 2:
            # Stage 2 so far: Melodies and Cadences (minor keys) and Chords (inversions,
            # minor keys); Rhythm is the same in both stages.
            rhythm_last = latest(r['last_practised'] for a in summary['rhythm_activities'] for r in a['rows'])
            last = {
                'rhythm': rhythm_last,
                'cadences': latest(r['last_practised'] for r in summary['cadence_levels'] if r['stage'] == 2),
                'chords': latest(r['last_practised'] for r in summary['chord2_levels']),
                'melodies': latest(r['last_practised'] for a in summary['melody_activities'] if a['stage'] == 2 for r in a['rows']),
            }
        else:
            last = {
                'scale': latest(r['last_practised'] for r in summary['scale_steps']),
                'cadences': latest(r['last_practised'] for r in summary['cadence_levels'] if r['stage'] == 1),
                'chords': latest(r['last_practised'] for r in summary['chord_levels']),
                'melodies': latest(r['last_practised'] for a in summary['melody_activities'] if a['stage'] == 1 for r in a['rows']),
                'rhythm': latest(r['last_practised'] for a in summary['rhythm_activities'] for r in a['rows']),
                'intervals': latest(
                    [s.started_at for s in summary['recent_sessions']]
                    + [p.updated_at for p in summary['interval_progress'] if p.attempts]
                    + [r['last_practised'] for r in summary['interval_levels']]
                ),
            }
        practised = {part: when for part, when in last.items() if when}
        context['carry_on'] = max(practised, key=practised.get) if practised else None
        context['cadences_total'] = len([r for r in summary['cadence_levels'] if r['stage'] == stage])
        context['test_sets'] = visible_test_sets(user).filter(tests__isnull=False).distinct().count()
        return context


class StudentTrainingView(LoginRequiredMixin, TemplateView):
    """
    Interval training. Not tied to the singing voice: each question starts on
    a different note, in the clef and directions the learner has chosen.
    """
    template_name = 'aural_training/student_training.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(learner_context(self.request))
        context['active_tab'] = 'intervals'

        from .api.views import interval_settings_payload
        from .models import IntervalSettings
        settings_obj = IntervalSettings.objects.filter(
            student=self.request.user, child_profile=context['selected_child'],
        ).first()
        context['interval_settings'] = interval_settings_payload(settings_obj)
        return context


class ScaleTrainingView(LoginRequiredMixin, TemplateView):
    """
    Sing the major scale in a key that suits the student's voice.
    """
    template_name = 'aural_training/scale_training.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(learner_context(self.request))
        context['active_tab'] = 'scale'

        from django.middleware.csrf import get_token
        from .api.views import voice_settings_payload
        from .models import SkillProgress, DEFAULT_TONIC_MIDI, MIN_TONIC_MIDI, MAX_TONIC_MIDI
        child = context['selected_child']
        skills = SkillProgress.objects.filter(
            student=self.request.user, child_profile=child, skill__startswith='scale.',
        )
        context['trainer_config'] = {
            'apiBase': context['api_base_url'],
            'csrfToken': get_token(self.request),
            'childProfile': str(child.id) if child else None,
            'voice': voice_settings_payload(context['voice_settings'], child),
            'defaultTonics': DEFAULT_TONIC_MIDI,
            'minTonic': MIN_TONIC_MIDI,
            'maxTonic': MAX_TONIC_MIDI,
            'openAll': context['teacher_preview'],
            'skills': {
                p.skill: {'passed': p.passed, 'best': p.best_score, 'max': p.max_score, 'attempts': p.attempts}
                for p in skills
            },
        }
        return context


class StudentProgressView(LoginRequiredMixin, TemplateView):
    """
    Shows student's aural training progress summary.
    """
    template_name = 'aural_training/student_progress.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .models import StudentIntervalProgress, AuralTrainingSession

        context.update(learner_context(self.request))
        child = context['selected_child']

        # Get progress data (the student themselves, or the chosen child)
        context['interval_progress'] = StudentIntervalProgress.objects.filter(
            student=self.request.user, child_profile=child,
        ).order_by('interval')

        # Get recent sessions
        context['recent_sessions'] = AuralTrainingSession.objects.filter(
            student=self.request.user, child_profile=child,
        ).order_by('-started_at')[:10]

        return context


class CadenceTrainingView(LoginRequiredMixin, TemplateView):
    """
    Recognise perfect, plagal, imperfect and interrupted cadences, in levels.
    """
    template_name = 'aural_training/cadence_training.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(learner_context(self.request))
        context['active_tab'] = 'cadences'

        from django.middleware.csrf import get_token
        from .models import SkillProgress
        child = context['selected_child']
        voice = context['voice_settings']
        skills = SkillProgress.objects.filter(
            student=self.request.user, child_profile=child, skill__startswith='cadence.',
        )
        context['trainer_config'] = {
            'apiBase': context['api_base_url'],
            'csrfToken': get_token(self.request),
            'childProfile': str(child.id) if child else None,
            'playbackSpeed': voice.playback_speed if voice else 'steady',
            'skills': {
                p.skill: {'passed': p.passed, 'best': p.best_score, 'max': p.max_score, 'attempts': p.attempts}
                for p in skills
            },
            # Stage 1: levels 1-4 (major); Stage 2: levels 5-8 (minor), shown as its levels 1-4.
            'stage': context['stage'],
            'openAll': context['teacher_preview'],
        }
        return context


class ChordTrainingView(LoginRequiredMixin, TemplateView):
    """
    Chords (Hear it): name a chord by what it does in a major key (I, IV, V,
    then vi, ii and V7). Practise, then pass a test, as in Intervals.
    """
    template_name = 'aural_training/chord_training.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(learner_context(self.request))
        context['active_tab'] = 'chords'

        from django.middleware.csrf import get_token
        from . import chord_levels
        from .api.views import voice_settings_payload
        child = context['selected_child']
        voice = context['voice_settings']
        stage = context['stage']
        rows = chord_levels.learner_chord_rows(self.request.user, child, stage=stage, open_all=context['teacher_preview'])
        context['trainer_config'] = {
            # Stage 1: chords by function; Stage 2: inversions with figured bass, then minor keys.
            'stage': stage,
            'apiBase': context['api_base_url'],
            'csrfToken': get_token(self.request),
            'childProfile': str(child.id) if child else None,
            'playbackSpeed': voice.playback_speed if voice else 'steady',
            'levels': chord_levels.rows_for_page(rows),
            'openAll': context['teacher_preview'],
            'testLength': chord_levels.TEST_LENGTH,
            'testPass': chord_levels.TEST_PASS_SCORE,
            'minEachNew': chord_levels.TEST_MIN_EACH_NEW,
            # Sing it: sung in the key chosen in Sing the Scale.
            'voice': voice_settings_payload(voice, child),
        }
        return context


class MelodyTrainingView(LoginRequiredMixin, TemplateView):
    """
    Melodies: hold a whole melody in your head (agreed 12 Dec 2026).
    Which line?, Spot the change, and Sing or play it back, each with its own
    levels (melody_levels.py). Stage 1 major keys, Stage 2 minor.
    """
    template_name = 'aural_training/melody_training.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(learner_context(self.request))
        context['active_tab'] = 'melodies'

        from django.middleware.csrf import get_token
        from . import melody_levels
        from .api.views import voice_settings_payload
        from .models import IntervalSettings
        child = context['selected_child']
        voice = context['voice_settings']
        stage = context['stage']
        rows = melody_levels.learner_melody_rows(self.request.user, child, stage=stage, open_all=context['teacher_preview'])
        interval_settings = IntervalSettings.objects.filter(student=self.request.user, child_profile=child).first()
        context['activities'] = [(a, melody_levels.ACTIVITY_NAMES[a]) for a in melody_levels.ACTIVITIES]
        context['trainer_config'] = {
            'stage': stage,
            'apiBase': context['api_base_url'],
            'csrfToken': get_token(self.request),
            'childProfile': str(child.id) if child else None,
            'playbackSpeed': voice.playback_speed if voice else 'steady',
            'levels': melody_levels.rows_for_page(rows),
            'openAll': context['teacher_preview'],
            'tests': {a: {'length': n, 'pass': p} for a, (n, p) in melody_levels.TESTS.items()},
            # Sing mode: keys near the learner's doh from Sing the Scale.
            'voice': voice_settings_payload(voice, child),
            # Written lines use the clef chosen in Intervals.
            'clef': interval_settings.clef if interval_settings else 'treble',
        }
        return context


class RhythmTrainingView(LoginRequiredMixin, TemplateView):
    """
    Rhythm (agreed 12 Dec 2026): Tap it back, Which rhythm?, Spot the change
    and Feel the beat, each with its own levels (rhythm_levels.py). The same
    in both stages.
    """
    template_name = 'aural_training/rhythm_training.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(learner_context(self.request))
        context['active_tab'] = 'rhythm'

        from django.middleware.csrf import get_token
        from . import rhythm_levels
        child = context['selected_child']
        voice = context['voice_settings']
        rows = rhythm_levels.learner_rhythm_rows(self.request.user, child, open_all=context['teacher_preview'])
        context['activities'] = [(a, rhythm_levels.ACTIVITY_NAMES[a]) for a in rhythm_levels.ACTIVITIES]
        context['trainer_config'] = {
            'apiBase': context['api_base_url'],
            'csrfToken': get_token(self.request),
            'childProfile': str(child.id) if child else None,
            'playbackSpeed': voice.playback_speed if voice else 'steady',
            'levels': rhythm_levels.rows_for_page(rows),
            'openAll': context['teacher_preview'],
            'tests': {a: {'length': n, 'pass': p} for a, (n, p) in rhythm_levels.TESTS.items()},
        }
        return context


# ---------------------------------------------------------------------------
# Aural Tests tab
# ---------------------------------------------------------------------------

class AuralTestsView(LoginRequiredMixin, TemplateView):
    template_name = 'aural_training/aural_tests.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        is_teacher = hasattr(user, 'profile') and user.profile.is_teacher
        test_sets = visible_test_sets(user).prefetch_related('tests').select_related('created_by')

        context['test_sets'] = test_sets
        context['is_teacher'] = is_teacher
        # Keeps the chosen child when moving back to the other tabs.
        context.update(learner_context(self.request))
        context['active_tab'] = 'tests'
        return context


# ---------------------------------------------------------------------------
# Test Set CRUD (teachers only)
# ---------------------------------------------------------------------------

def _require_teacher(request):
    """Return True if user is a teacher, otherwise redirect with error."""
    if not hasattr(request.user, 'profile') or not request.user.profile.is_teacher:
        messages.error(request, 'Only teachers can manage aural test sets.')
        return False
    return True


@login_required
def aural_test_set_create(request):
    if not _require_teacher(request):
        return redirect('aural_training:aural_tests')

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        is_shared = request.POST.get('is_shared') == 'on'
        order = request.POST.get('order', '0').strip() or '0'

        errors = []
        if not name:
            errors.append('Name is required.')
        try:
            order = int(order)
        except ValueError:
            order = 0

        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            from .models import AuralTestSet
            AuralTestSet.objects.create(
                name=name,
                description=description,
                created_by=request.user,
                is_shared=is_shared,
                order=order,
            )
            messages.success(request, f'Test set "{name}" created.')
            return redirect('aural_training:aural_tests')

    return render(request, 'aural_training/aural_test_set_form.html', {'action': 'Create'})


@login_required
def aural_test_set_edit(request, pk):
    from .models import AuralTestSet
    test_set = get_object_or_404(AuralTestSet, pk=pk)

    if not _require_teacher(request):
        return redirect('aural_training:aural_tests')
    if test_set.created_by != request.user:
        messages.error(request, 'You can only edit your own test sets.')
        return redirect('aural_training:aural_tests')

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        is_shared = request.POST.get('is_shared') == 'on'
        order = request.POST.get('order', '0').strip() or '0'

        errors = []
        if not name:
            errors.append('Name is required.')
        try:
            order = int(order)
        except ValueError:
            order = 0

        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            test_set.name = name
            test_set.description = description
            test_set.is_shared = is_shared
            test_set.order = order
            test_set.save()
            messages.success(request, f'Test set "{name}" updated.')
            return redirect('aural_training:aural_tests')

    return render(request, 'aural_training/aural_test_set_form.html', {
        'action': 'Edit',
        'test_set': test_set,
    })


@login_required
def aural_test_set_delete(request, pk):
    from .models import AuralTestSet
    test_set = get_object_or_404(AuralTestSet, pk=pk)

    if not _require_teacher(request):
        return redirect('aural_training:aural_tests')
    if test_set.created_by != request.user:
        messages.error(request, 'You can only delete your own test sets.')
        return redirect('aural_training:aural_tests')

    if request.method == 'POST':
        name = test_set.name
        test_set.delete()
        messages.success(request, f'Test set "{name}" deleted.')
    return redirect('aural_training:aural_tests')


# ---------------------------------------------------------------------------
# Test CRUD (teachers only)
# ---------------------------------------------------------------------------

@login_required
def aural_test_create(request, set_pk):
    from .models import AuralTestSet
    test_set = get_object_or_404(AuralTestSet, pk=set_pk)

    if not _require_teacher(request):
        return redirect('aural_training:aural_tests')
    if test_set.created_by != request.user:
        messages.error(request, 'You can only add tests to your own sets.')
        return redirect('aural_training:aural_tests')

    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        instructions = request.POST.get('instructions', '').strip()
        audio_file = request.FILES.get('audio_file')
        audio_file_2 = request.FILES.get('audio_file_2') or None
        audio_file_3 = request.FILES.get('audio_file_3') or None
        order = request.POST.get('order', '0').strip() or '0'

        errors = []
        if not title:
            errors.append('Title is required.')
        if not instructions:
            errors.append('Instructions are required.')
        if not audio_file:
            errors.append('Please upload an audio file.')
        for label, f in [('Original', audio_file), ('Version A', audio_file_2), ('Version B', audio_file_3)]:
            if f:
                if not f.name.lower().endswith(('.mp3', '.wav', '.ogg', '.m4a')):
                    errors.append(f'{label}: accepted formats are MP3, WAV, OGG, M4A.')
                elif f.size > 50 * 1024 * 1024:
                    errors.append(f'{label}: file must be under 50MB.')
        try:
            order = int(order)
        except ValueError:
            order = 0

        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            from .models import AuralTest
            AuralTest.objects.create(
                test_set=test_set,
                title=title,
                instructions=instructions,
                audio_file=audio_file,
                audio_file_2=audio_file_2,
                audio_file_3=audio_file_3,
                order=order,
            )
            messages.success(request, f'Test "{title}" added to {test_set.name}.')
            return redirect('aural_training:aural_tests')

    return render(request, 'aural_training/aural_test_form.html', {
        'action': 'Add',
        'test_set': test_set,
        'initial_slots': 1,
    })


@login_required
def aural_test_edit(request, pk):
    from .models import AuralTest
    test = get_object_or_404(AuralTest, pk=pk)
    test_set = test.test_set

    if not _require_teacher(request):
        return redirect('aural_training:aural_tests')
    if test_set.created_by != request.user:
        messages.error(request, 'You can only edit tests in your own sets.')
        return redirect('aural_training:aural_tests')

    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        instructions = request.POST.get('instructions', '').strip()
        audio_file = request.FILES.get('audio_file') or None
        audio_file_2 = request.FILES.get('audio_file_2') or None
        audio_file_3 = request.FILES.get('audio_file_3') or None
        clear_2 = request.POST.get('clear_audio_file_2') == 'on'
        clear_3 = request.POST.get('clear_audio_file_3') == 'on'
        order = request.POST.get('order', '0').strip() or '0'

        errors = []
        if not title:
            errors.append('Title is required.')
        if not instructions:
            errors.append('Instructions are required.')
        for label, f in [('Original', audio_file), ('Version A', audio_file_2), ('Version B', audio_file_3)]:
            if f:
                if not f.name.lower().endswith(('.mp3', '.wav', '.ogg', '.m4a')):
                    errors.append(f'{label}: accepted formats are MP3, WAV, OGG, M4A.')
                elif f.size > 50 * 1024 * 1024:
                    errors.append(f'{label}: file must be under 50MB.')
        try:
            order = int(order)
        except ValueError:
            order = 0

        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            test.title = title
            test.instructions = instructions
            test.order = order
            if audio_file:
                test.audio_file = audio_file
            if audio_file_2:
                test.audio_file_2 = audio_file_2
            elif clear_2:
                test.audio_file_2 = None
            if audio_file_3:
                test.audio_file_3 = audio_file_3
            elif clear_3:
                test.audio_file_3 = None
            test.save()
            messages.success(request, f'Test "{title}" updated.')
            return redirect('aural_training:aural_tests')

    initial_slots = 1
    if test.audio_file_2:
        initial_slots = 2
    if test.audio_file_3:
        initial_slots = 3

    return render(request, 'aural_training/aural_test_form.html', {
        'action': 'Edit',
        'test_set': test_set,
        'test': test,
        'initial_slots': initial_slots,
    })


# ---------------------------------------------------------------------------
# Glossary
# ---------------------------------------------------------------------------

class GlossaryView(LoginRequiredMixin, TemplateView):
    template_name = 'aural_training/glossary.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .models import GlossaryTerm
        from apps.private_teaching.models import TeacherStudentApplication

        user = self.request.user
        is_teacher = hasattr(user, 'profile') and user.profile.is_teacher

        if is_teacher:
            terms = GlossaryTerm.objects.filter(
                Q(is_shared=True) | Q(created_by=user)
            ).select_related('created_by')
        else:
            teacher_ids = TeacherStudentApplication.objects.filter(
                applicant=user, status='accepted'
            ).values_list('teacher_id', flat=True)
            terms = GlossaryTerm.objects.filter(
                Q(is_shared=True) | Q(created_by_id__in=teacher_ids)
            ).select_related('created_by')

        grouped = []
        for grade, items in groupby(terms, key=lambda t: t.grade):
            grouped.append({
                'grade': grade,
                'grade_label': f'Grade {grade}' if grade else 'General',
                'terms': list(items),
            })

        context['grouped_terms'] = grouped
        context['is_teacher'] = is_teacher
        return context


@login_required
def glossary_term_create(request):
    if not _require_teacher(request):
        return redirect('aural_training:glossary')

    if request.method == 'POST':
        term = request.POST.get('term', '').strip()
        definition = request.POST.get('definition', '').strip()
        grade = request.POST.get('grade', '').strip() or None
        is_shared = request.POST.get('is_shared') == 'on'
        order = request.POST.get('order', '0').strip() or '0'

        errors = []
        if not term:
            errors.append('Term is required.')
        if not definition:
            errors.append('Definition is required.')
        if grade is not None:
            try:
                grade = int(grade)
                if not 1 <= grade <= 8:
                    raise ValueError
            except ValueError:
                errors.append('Grade must be between 1 and 8.')
                grade = None
        try:
            order = int(order)
        except ValueError:
            order = 0

        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            from .models import GlossaryTerm
            GlossaryTerm.objects.create(
                term=term,
                definition=definition,
                grade=grade,
                created_by=request.user,
                is_shared=is_shared,
                order=order,
            )
            messages.success(request, f'"{term}" added to the glossary.')
            return redirect('aural_training:glossary')

    from .models import GRADE_CHOICES
    return render(request, 'aural_training/glossary_term_form.html', {
        'action': 'Add',
        'grade_choices': GRADE_CHOICES,
    })


@login_required
def glossary_term_edit(request, pk):
    from .models import GlossaryTerm
    glossary_term = get_object_or_404(GlossaryTerm, pk=pk)

    if not _require_teacher(request):
        return redirect('aural_training:glossary')
    if glossary_term.created_by != request.user:
        messages.error(request, 'You can only edit your own glossary terms.')
        return redirect('aural_training:glossary')

    if request.method == 'POST':
        term = request.POST.get('term', '').strip()
        definition = request.POST.get('definition', '').strip()
        grade = request.POST.get('grade', '').strip() or None
        is_shared = request.POST.get('is_shared') == 'on'
        order = request.POST.get('order', '0').strip() or '0'

        errors = []
        if not term:
            errors.append('Term is required.')
        if not definition:
            errors.append('Definition is required.')
        if grade is not None:
            try:
                grade = int(grade)
                if not 1 <= grade <= 8:
                    raise ValueError
            except ValueError:
                errors.append('Grade must be between 1 and 8.')
                grade = None
        try:
            order = int(order)
        except ValueError:
            order = 0

        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            glossary_term.term = term
            glossary_term.definition = definition
            glossary_term.grade = grade
            glossary_term.is_shared = is_shared
            glossary_term.order = order
            glossary_term.save()
            messages.success(request, f'"{term}" updated.')
            return redirect('aural_training:glossary')

    from .models import GRADE_CHOICES
    return render(request, 'aural_training/glossary_term_form.html', {
        'action': 'Edit',
        'glossary_term': glossary_term,
        'grade_choices': GRADE_CHOICES,
    })


@login_required
def glossary_term_delete(request, pk):
    from .models import GlossaryTerm
    glossary_term = get_object_or_404(GlossaryTerm, pk=pk)

    if not _require_teacher(request):
        return redirect('aural_training:glossary')
    if glossary_term.created_by != request.user:
        messages.error(request, 'You can only delete your own glossary terms.')
        return redirect('aural_training:glossary')

    if request.method == 'POST':
        term = glossary_term.term
        glossary_term.delete()
        messages.success(request, f'"{term}" removed from the glossary.')
    return redirect('aural_training:glossary')


@login_required
def aural_test_delete(request, pk):
    from .models import AuralTest
    test = get_object_or_404(AuralTest, pk=pk)

    if not _require_teacher(request):
        return redirect('aural_training:aural_tests')
    if test.test_set.created_by != request.user:
        messages.error(request, 'You can only delete tests in your own sets.')
        return redirect('aural_training:aural_tests')

    if request.method == 'POST':
        title = test.title
        test.delete()
        messages.success(request, f'Test "{title}" deleted.')
    return redirect('aural_training:aural_tests')
