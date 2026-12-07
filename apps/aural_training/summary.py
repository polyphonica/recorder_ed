"""
A learner's progress across the whole aural trainer (Sing the Scale,
Intervals and Cadences), for the teacher's student progress page.

A learner is a student, or one of a guardian's children: each child's
progress is kept separately.
"""
from .api.views import LEVEL_INTERVALS, LoadProgressAPIView
from .models import (
    AuralTrainingSession, IntervalSettings, SkillProgress, StudentIntervalProgress, VoiceSettings,
    SKILL_CHOICES,
)

SCALE_STEPS = [
    ('scale.listen', 'Listen and sing along'),
    ('scale.up', 'Sing it going up'),
    ('scale.down', 'Sing it going down'),
    ('scale.jump', 'Jump to a note'),
]

CADENCE_LEVELS = [
    (f'cadence.level{n}', n, label.split('(', 1)[1].rstrip(')'))
    for n, (skill, label) in enumerate(
        [c for c in SKILL_CHOICES if c[0].startswith('cadence.')], start=1,
    )
]

NOTE_NAMES = ['C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B']


def learner_aural_summary(student, child_profile=None):
    """Everything a teacher needs to see about one learner's aural training."""
    skills = {
        p.skill: p for p in SkillProgress.objects.filter(student=student, child_profile=child_profile)
    }

    def skill_row(skill, **extra):
        p = skills.get(skill)
        return {
            'skill': skill,
            'passed': bool(p and p.passed),
            'best': p.best_score if p else None,
            'max': p.max_score if p else None,
            'attempts': p.attempts if p else 0,
            'last_practised': p.last_practised_at if p else None,
            **extra,
        }

    scale_steps = [skill_row(skill, label=label) for skill, label in SCALE_STEPS]
    cadence_levels = [skill_row(skill, n=n, label=label) for skill, n, label in CADENCE_LEVELS]

    voice = VoiceSettings.objects.filter(student=student, child_profile=child_profile).first()
    voice_summary = None
    if voice:
        voice_summary = {
            'voice_type': voice.get_voice_type_display(),
            'doh': NOTE_NAMES[voice.tonic_midi % 12],
            'five_note_mode': voice.five_note_mode,
            'speed': voice.get_playback_speed_display(),
        }

    interval_settings = IntervalSettings.objects.filter(student=student, child_profile=child_profile).first()
    interval_settings_text = None
    if interval_settings:
        ways = [w for w, on in (('up', interval_settings.play_up), ('down', interval_settings.play_down),
                                ('together', interval_settings.play_together)) if on]
        interval_settings_text = (f"{interval_settings.get_clef_display()}, "
                                  f"{interval_settings.get_start_notes_display().lower()}, played {', '.join(ways)}")

    intervals = list(
        StudentIntervalProgress.objects.filter(student=student, child_profile=child_profile)
    )
    # Smallest interval first (minor 2nd ... octave), not alphabetical.
    order = [code for code, _ in StudentIntervalProgress.INTERVAL_CHOICES]
    intervals.sort(key=lambda p: order.index(p.interval) if p.interval in order else len(order))
    attempts = sum(p.attempts for p in intervals)
    # Intervals level reached (1-8); each level below it has been passed.
    interval_level = 1 + LoadProgressAPIView()._calculate_level(intervals) if intervals else 1
    correct = sum(p.correct for p in intervals)
    sessions = list(
        # Only sessions with answers: every visit to the page starts one, and Explore never has answers.
        AuralTrainingSession.objects.filter(
            student=student, child_profile=child_profile, questions_attempted__gt=0,
        ).order_by('-started_at')[:5]
    )

    dates = [row['last_practised'] for row in scale_steps + cadence_levels if row['last_practised']]
    if sessions:
        dates.append(sessions[0].started_at)
    dates += [p.updated_at for p in intervals if p.attempts]

    scale_passed = sum(1 for row in scale_steps if row['passed'])
    cadences_passed = sum(1 for row in cadence_levels if row['passed'])

    return {
        'name': child_profile.full_name if child_profile else student.get_full_name(),
        'is_child': child_profile is not None,
        'voice': voice_summary,
        'scale_steps': scale_steps,
        'scale_passed': scale_passed,
        'interval_progress': intervals,
        'interval_attempts': attempts,
        'interval_accuracy': round(correct / attempts * 100) if attempts else 0,
        'intervals_unlocked': sum(1 for p in intervals if p.unlocked),
        'intervals_mastered': sum(1 for p in intervals if p.is_mastered),
        'interval_level': interval_level,
        'interval_settings': interval_settings_text,
        'interval_levels_total': len(LEVEL_INTERVALS),
        'recent_sessions': sessions,
        'cadence_levels': cadence_levels,
        'cadences_passed': cadences_passed,
        # Sing the Scale steps, Intervals levels and Cadences levels passed.
        'steps_and_levels_passed': scale_passed + (interval_level - 1) + cadences_passed,
        'last_practised': max(dates) if dates else None,
        'started': bool(skills or attempts or sessions),
    }
