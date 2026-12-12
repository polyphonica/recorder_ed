from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from rest_framework.exceptions import NotFound
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone

from apps.aural_training.interval_levels import current_level as interval_test_level, learner_level_rows
from apps.aural_training.models import (
    AuralPracticeDay,
    StudentIntervalProgress, AuralTrainingSession, VoiceSettings, SkillProgress, IntervalSettings,
    DEFAULT_TONIC_MIDI, SKILL_CHOICES, suggest_voice_type,
)
from .serializers import (
    IntervalProgressSerializer, SessionSerializer,
    RecordAnswerSerializer, UnlockIntervalsSerializer,
    VoiceSettingsSerializer, SkillProgressSerializer, SkillAttemptSerializer,
    IntervalSettingsSerializer,
)


class LoadProgressAPIView(APIView):
    """
    GET: Load all progress data for current student on page load.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        child = get_child_profile(request, request.query_params.get('child_profile'))

        # Get or create progress records for all intervals
        progress_records = []
        default_unlocked = ['P5', 'P8']  # Level 1 intervals

        for interval_code, interval_name in StudentIntervalProgress.INTERVAL_CHOICES:
            progress, created = StudentIntervalProgress.objects.get_or_create(
                student=request.user,
                child_profile=child,
                interval=interval_code,
                defaults={'unlocked': interval_code in default_unlocked}
            )
            progress_records.append(progress)

        # Calculate totals
        total_attempts = sum(p.attempts for p in progress_records)
        total_correct = sum(p.correct for p in progress_records)
        intervals_mastered = sum(1 for p in progress_records if p.is_mastered)
        from apps.aural_training.views import teacher_preview
        open_all = teacher_preview(request.user, child)
        levels = learner_level_rows(request.user, child, open_all=open_all)
        interval_progress = IntervalProgressSerializer(progress_records, many=True).data
        if open_all:
            # Teacher preview: every interval counts as unlocked (nothing is saved).
            for p in interval_progress:
                p['unlocked'] = True

        return Response({
            'interval_progress': interval_progress,
            # Teacher preview: every level open (see views.teacher_preview).
            'open_all': open_all,
            'total_attempts': total_attempts,
            'total_correct': total_correct,
            'intervals_mastered': intervals_mastered,
            # The scored levels (see interval_levels.py) and the level to work on (1-10).
            'levels': levels,
            'test_level': interval_test_level(levels),
        })


class StartSessionAPIView(APIView):
    """
    POST: Start a new training session.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        mode = request.data.get('mode', 'training')
        child = get_child_profile(request, request.data.get('child_profile'))

        session = AuralTrainingSession.objects.create(
            student=request.user,
            child_profile=child,
            mode=mode
        )

        return Response(SessionSerializer(session).data, status=status.HTTP_201_CREATED)


class RecordAnswerAPIView(APIView):
    """
    POST: Record a single answer and update progress.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = RecordAnswerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Get session
        try:
            session = AuralTrainingSession.objects.get(
                id=data['session_id'],
                student=request.user
            )
        except AuralTrainingSession.DoesNotExist:
            return Response({'error': 'Session not found'}, status=status.HTTP_404_NOT_FOUND)

        # Update session stats
        session.questions_attempted += 1
        if data['correct']:
            session.questions_correct += 1
        session.highest_streak = max(session.highest_streak, data.get('current_streak', 0))
        session.current_level = data.get('current_level', session.current_level)
        session.save()

        # Update interval progress
        progress, _ = StudentIntervalProgress.objects.get_or_create(
            student=request.user,
            child_profile=session.child_profile,
            interval=data['interval']
        )
        progress.attempts += 1
        if data['correct']:
            progress.correct += 1
        progress.save()
        AuralPracticeDay.mark(request.user, session.child_profile)

        return Response({
            'session': SessionSerializer(session).data,
            'interval_progress': IntervalProgressSerializer(progress).data
        })


class UnlockIntervalsAPIView(APIView):
    """
    POST: Unlock intervals when student levels up.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = UnlockIntervalsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        child = get_child_profile(request, request.data.get('child_profile'))

        unlocked_progress = []
        for interval in data['intervals']:
            progress, _ = StudentIntervalProgress.objects.get_or_create(
                student=request.user,
                child_profile=child,
                interval=interval
            )
            progress.unlocked = True
            progress.save()
            unlocked_progress.append(progress)

        return Response({
            'unlocked': IntervalProgressSerializer(unlocked_progress, many=True).data
        })


class EndSessionAPIView(APIView):
    """
    POST: End an active session.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        session_id = request.data.get('session_id')

        try:
            session = AuralTrainingSession.objects.get(
                id=session_id,
                student=request.user,
                ended_at__isnull=True
            )
        except AuralTrainingSession.DoesNotExist:
            return Response({'error': 'Active session not found'}, status=status.HTTP_404_NOT_FOUND)

        session.ended_at = timezone.now()
        session.save()

        return Response(SessionSerializer(session).data)


# ---------------------------------------------------------------------------
# Scale singing: voice settings and skill progress
# ---------------------------------------------------------------------------

# A skill counts as passed at this fraction of the maximum score.
PASS_FRACTION = 0.75


def get_child_profile(request, child_profile_id):
    """
    Return the guardian's own ChildProfile for this id, or None for the
    student themselves. Raises NotFound if the child isn't theirs.
    """
    if not child_profile_id:
        return None
    from apps.accounts.models import ChildProfile
    try:
        return ChildProfile.objects.get(id=child_profile_id, guardian=request.user)
    except (ChildProfile.DoesNotExist, ValueError, DjangoValidationError):
        raise NotFound('Child profile not found')


def voice_settings_payload(settings_obj, child_profile):
    """Saved settings, or a suggested default when there are none yet."""
    if settings_obj:
        return {
            'saved': True,
            'voice_type': settings_obj.voice_type,
            'tonic_midi': settings_obj.tonic_midi,
            'five_note_mode': settings_obj.five_note_mode,
            'playback_speed': settings_obj.playback_speed,
        }
    suggested = suggest_voice_type(child_profile)
    return {
        'saved': False,
        'voice_type': suggested,
        'tonic_midi': DEFAULT_TONIC_MIDI[suggested or 'child'],
        'five_note_mode': False,
        'playback_speed': 'steady',
    }


class VoiceSettingsAPIView(APIView):
    """
    GET: the student's voice settings (or a suggestion if not set).
    PUT: save them.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        child = get_child_profile(request, request.query_params.get('child_profile'))
        obj = VoiceSettings.objects.filter(student=request.user, child_profile=child).first()
        return Response(voice_settings_payload(obj, child))

    def put(self, request):
        child = get_child_profile(request, request.data.get('child_profile'))
        serializer = VoiceSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj, _ = VoiceSettings.objects.update_or_create(
            student=request.user, child_profile=child, defaults=serializer.validated_data,
        )
        return Response(voice_settings_payload(obj, child))


INTERVAL_SETTINGS_FIELDS = ['clef', 'start_notes', 'play_up', 'play_down', 'play_together']


def interval_settings_payload(settings_obj):
    """Saved interval settings, or the defaults (treble clef, natural notes, up and down)."""
    obj = settings_obj or IntervalSettings()
    payload = {field: getattr(obj, field) for field in INTERVAL_SETTINGS_FIELDS}
    payload['saved'] = settings_obj is not None
    return payload


class IntervalSettingsAPIView(APIView):
    """
    GET: the learner's interval settings (or the defaults).
    PUT: save them.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        child = get_child_profile(request, request.query_params.get('child_profile'))
        obj = IntervalSettings.objects.filter(student=request.user, child_profile=child).first()
        return Response(interval_settings_payload(obj))

    def put(self, request):
        child = get_child_profile(request, request.data.get('child_profile'))
        serializer = IntervalSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj, _ = IntervalSettings.objects.update_or_create(
            student=request.user, child_profile=child, defaults=serializer.validated_data,
        )
        return Response(interval_settings_payload(obj))


class ScaleProgressAPIView(APIView):
    """GET: progress on each scale-singing (or cadence) skill."""
    permission_classes = [IsAuthenticated]
    prefix = 'scale.'

    def get(self, request):
        child = get_child_profile(request, request.query_params.get('child_profile'))
        records = SkillProgress.objects.filter(
            student=request.user, child_profile=child, skill__startswith=self.prefix,
        )
        return Response({'skills': SkillProgressSerializer(records, many=True).data})


class CadenceProgressAPIView(ScaleProgressAPIView):
    """GET: progress on each cadence level."""
    prefix = 'cadence.'


class SkillAttemptAPIView(APIView):
    """POST: record one attempt at a skill (score only, never audio)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        child = get_child_profile(request, request.data.get('child_profile'))
        serializer = SkillAttemptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        progress, _ = SkillProgress.objects.get_or_create(
            student=request.user, child_profile=child, skill=data['skill'],
        )
        progress.attempts += 1
        progress.last_score = data['score']
        progress.max_score = data['max_score']
        progress.best_score = max(progress.best_score, data['score'])
        if data['score'] >= data['max_score'] * PASS_FRACTION:
            progress.passed = True
            progress.passed_at = timezone.now()
        progress.last_practised_at = timezone.now()
        progress.save()
        AuralPracticeDay.mark(request.user, child)
        return Response(SkillProgressSerializer(progress).data)


# Practice that has no levels or scores, so no SkillProgress row.
PRACTICE_ONLY = {'chord.sing_home'}


class SkillPractisedAPIView(APIView):
    """
    POST {skill}: practice (unscored) on a level, e.g. Chords practice,
    or practice-only work such as Chords: Sing it (practice day only).
    Updates when it was last practised and the practice day, but not the
    attempts or scores, which are for tests only.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        child = get_child_profile(request, request.data.get('child_profile'))
        skill = request.data.get('skill')
        if skill in PRACTICE_ONLY:
            # Practice with no levels (Chords: Sing it): just the practice day.
            AuralPracticeDay.mark(request.user, child)
            return Response({'skill': skill})
        if skill not in dict(SKILL_CHOICES) or not skill.startswith(('chord.', 'melody.', 'rhythm.')):
            return Response({'error': 'unknown skill'}, status=status.HTTP_400_BAD_REQUEST)
        progress, _ = SkillProgress.objects.get_or_create(
            student=request.user, child_profile=child, skill=skill,
        )
        progress.last_practised_at = timezone.now()
        progress.save(update_fields=['last_practised_at'])
        AuralPracticeDay.mark(request.user, child)
        return Response({'skill': skill})


class ResetProgressAPIView(APIView):
    """
    POST: start again.
      scope 'intervals': clear interval scores, unlocked intervals and level results (back to level 1).
      scope 'scale': clear Sing the Scale scores; with include_voice, also the
      voice and key so the student chooses them again.
      scope 'cadences': clear cadence levels (back to level 1); with stage 1 or 2,
      only that stage's levels (1-4 or 5-8); with level N,
      clear only that level's score (the other levels and what's open stay).
      scope 'chords': clear Chords levels (back to level 1); with level N, as for cadences.
      scope 'melodies': clear one Melodies activity ('which', 'change' or 'sing')
      for one stage; with level N, only that level.
      scope 'rhythm': clear one Rhythm activity ('tap', 'which', 'change' or
      'beat'); with level N, only that level.
    Session history is kept.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        child = get_child_profile(request, request.data.get('child_profile'))
        scope = request.data.get('scope')
        if scope == 'intervals':
            StudentIntervalProgress.objects.filter(student=request.user, child_profile=child).delete()
            SkillProgress.objects.filter(
                student=request.user, child_profile=child, skill__startswith='interval.',
            ).delete()
        elif scope == 'scale':
            SkillProgress.objects.filter(
                student=request.user, child_profile=child, skill__startswith='scale.',
            ).delete()
            if request.data.get('include_voice'):
                VoiceSettings.objects.filter(student=request.user, child_profile=child).delete()
        elif scope == 'melodies':
            from ..melody_levels import ACTIVITIES, skill_name, skill_prefix
            activity = request.data.get('activity')
            stage = 2 if request.data.get('stage') in (2, '2') else 1
            if activity not in ACTIVITIES:
                return Response({'error': 'unknown activity'}, status=status.HTTP_400_BAD_REQUEST)
            records = SkillProgress.objects.filter(student=request.user, child_profile=child)
            level = request.data.get('level')
            if level is not None:
                skill = skill_name(activity, level, stage)
                if skill not in dict(SKILL_CHOICES):
                    return Response({'error': 'unknown level'}, status=status.HTTP_400_BAD_REQUEST)
                records.filter(skill=skill).delete()
                return Response({'reset': scope, 'activity': activity, 'stage': stage, 'level': int(level)})
            records.filter(skill__startswith=skill_prefix(activity, stage)).delete()
            return Response({'reset': scope, 'activity': activity, 'stage': stage})
        elif scope == 'rhythm':
            from ..rhythm_levels import ACTIVITIES as RHYTHM_ACTIVITIES, skill_name as rhythm_skill, skill_prefix as rhythm_prefix
            activity = request.data.get('activity')
            if activity not in RHYTHM_ACTIVITIES:
                return Response({'error': 'unknown activity'}, status=status.HTTP_400_BAD_REQUEST)
            records = SkillProgress.objects.filter(student=request.user, child_profile=child)
            level = request.data.get('level')
            if level is not None:
                skill = rhythm_skill(activity, level)
                if skill not in dict(SKILL_CHOICES):
                    return Response({'error': 'unknown level'}, status=status.HTTP_400_BAD_REQUEST)
                records.filter(skill=skill).delete()
                return Response({'reset': scope, 'activity': activity, 'level': int(level)})
            records.filter(skill__startswith=rhythm_prefix(activity)).delete()
            return Response({'reset': scope, 'activity': activity})
        elif scope in ('cadences', 'chords'):
            stage = request.data.get('stage')
            chord_stage2 = scope == 'chords' and stage in (2, '2')
            prefix = 'cadence.' if scope == 'cadences' else ('chord.s2.' if chord_stage2 else 'chord.')
            records = SkillProgress.objects.filter(student=request.user, child_profile=child)
            level = request.data.get('level')
            if level is not None:
                skill = f'{prefix}level{level}'
                if skill not in dict(SKILL_CHOICES):
                    return Response({'error': 'unknown level'}, status=status.HTTP_400_BAD_REQUEST)
                records.filter(skill=skill).delete()
                return Response({'reset': scope, 'level': int(level)})
            if scope == 'chords' and stage in (1, '1'):
                # Stage 1 Chords only (Stage 2 rows are chord.s2.*).
                records.filter(skill__startswith='chord.level').delete()
                return Response({'reset': scope, 'stage': 1})
            if chord_stage2:
                records.filter(skill__startswith=prefix).delete()
                return Response({'reset': scope, 'stage': 2})
            if scope == 'cadences' and stage in (1, 2, '1', '2'):
                # One stage's cadence levels: 1-4 (major) or 5-8 (minor).
                first = 1 if int(stage) == 1 else 5
                records.filter(skill__in=[f'cadence.level{n}' for n in range(first, first + 4)]).delete()
                return Response({'reset': scope, 'stage': int(stage)})
            records.filter(skill__startswith=prefix).delete()
        else:
            return Response(
                {'error': "scope must be 'intervals', 'scale', 'cadences', 'chords', 'melodies' or 'rhythm'"}, status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({'reset': scope})
