from rest_framework import serializers
from apps.aural_training.models import (
    StudentIntervalProgress, AuralTrainingSession, SkillProgress,
    VOICE_TYPE_CHOICES, SKILL_CHOICES, PLAYBACK_SPEED_CHOICES, MIN_TONIC_MIDI, MAX_TONIC_MIDI,
    CLEF_CHOICES, START_NOTE_CHOICES,
)


class IntervalProgressSerializer(serializers.ModelSerializer):
    accuracy = serializers.ReadOnlyField()
    is_mastered = serializers.ReadOnlyField()
    interval_display = serializers.CharField(source='get_interval_display', read_only=True)

    class Meta:
        model = StudentIntervalProgress
        fields = [
            'id', 'interval', 'interval_display',
            'attempts', 'correct', 'unlocked',
            'accuracy', 'is_mastered', 'updated_at'
        ]
        read_only_fields = ['id', 'updated_at']


class SessionSerializer(serializers.ModelSerializer):
    duration_minutes = serializers.ReadOnlyField()
    accuracy = serializers.ReadOnlyField()
    mode_display = serializers.CharField(source='get_mode_display', read_only=True)

    class Meta:
        model = AuralTrainingSession
        fields = [
            'id', 'mode', 'mode_display',
            'started_at', 'ended_at', 'duration_minutes',
            'questions_attempted', 'questions_correct',
            'highest_streak', 'current_level', 'accuracy'
        ]
        read_only_fields = ['id', 'started_at']


class RecordAnswerSerializer(serializers.Serializer):
    """Serializer for recording an individual answer"""
    session_id = serializers.UUIDField()
    interval = serializers.ChoiceField(choices=StudentIntervalProgress.INTERVAL_CHOICES)
    correct = serializers.BooleanField()
    current_streak = serializers.IntegerField(min_value=0, required=False, default=0)
    current_level = serializers.IntegerField(min_value=0, max_value=7, required=False, default=0)


class UnlockIntervalsSerializer(serializers.Serializer):
    """Serializer for unlocking intervals when leveling up"""
    intervals = serializers.ListField(
        child=serializers.ChoiceField(choices=StudentIntervalProgress.INTERVAL_CHOICES)
    )


class VoiceSettingsSerializer(serializers.Serializer):
    voice_type = serializers.ChoiceField(choices=VOICE_TYPE_CHOICES)
    tonic_midi = serializers.IntegerField(min_value=MIN_TONIC_MIDI, max_value=MAX_TONIC_MIDI)
    five_note_mode = serializers.BooleanField(required=False, default=False)
    # Left out of a save, the stored speed is kept.
    playback_speed = serializers.ChoiceField(choices=PLAYBACK_SPEED_CHOICES, required=False)


class SkillProgressSerializer(serializers.ModelSerializer):
    class Meta:
        model = SkillProgress
        fields = ['skill', 'attempts', 'best_score', 'last_score', 'max_score', 'passed', 'passed_at', 'last_practised_at']


class SkillAttemptSerializer(serializers.Serializer):
    skill = serializers.ChoiceField(choices=SKILL_CHOICES)
    score = serializers.IntegerField(min_value=0, max_value=20)
    max_score = serializers.IntegerField(min_value=1, max_value=20)

    def validate(self, data):
        if data['score'] > data['max_score']:
            raise serializers.ValidationError('score cannot be more than max_score')
        return data


class IntervalSettingsSerializer(serializers.Serializer):
    clef = serializers.ChoiceField(choices=CLEF_CHOICES)
    start_notes = serializers.ChoiceField(choices=START_NOTE_CHOICES)
    play_up = serializers.BooleanField()
    play_down = serializers.BooleanField()
    play_together = serializers.BooleanField()

    def validate(self, data):
        if not (data['play_up'] or data['play_down'] or data['play_together']):
            raise serializers.ValidationError('Choose at least one way to play the intervals.')
        return data
