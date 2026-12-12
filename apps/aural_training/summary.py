"""
A learner's progress across the whole aural trainer (Sing the Scale,
Intervals, Melodies, Chords and Cadences), for the teacher's student progress page.

A learner is a student, or one of a guardian's children: each child's
progress is kept separately.
"""
from datetime import timedelta

from django.utils import timezone
from django.utils.timesince import timesince

from . import chord_levels, melody_levels, rhythm_levels
from .interval_levels import LEVEL_COUNT as INTERVAL_LEVEL_COUNT, current_level, learner_level_rows
from .models import (
    AuralPracticeDay, AuralTrainingSession, IntervalSettings, SkillProgress, StudentIntervalProgress, VoiceSettings,
    SKILL_CHOICES,
)

SCALE_STEPS = [
    ('scale.listen', 'Listen and sing along'),
    ('scale.up', 'Sing it going up'),
    ('scale.down', 'Sing it going down'),
    ('scale.doh_up', 'Doh and back, going up'),
    ('scale.doh_down', 'Doh and back, going down'),
    ('scale.top_doh', 'From top doh'),
    ('scale.jump', 'Jump to a note'),
]
# Five-note mode (doh to soh) has no top doh, so no "From top doh" step.
FIVE_NOTE_SKIPS = {'scale.top_doh'}

CADENCE_LEVELS = [
    (f'cadence.level{n}', n, label.split('(', 1)[1].rstrip(')'))
    for n, (skill, label) in enumerate(
        [c for c in SKILL_CHOICES if c[0].startswith('cadence.')], start=1,
    )
]

NOTE_NAMES = ['C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B']

# An interval counts as "hard" once answered this often with less than this right.
HARD_MIN_ATTEMPTS = 5
HARD_BELOW_PERCENT = 75
# A step or level counts as "stuck" once tried this often without passing.
STUCK_MIN_ATTEMPTS = 2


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

    voice = VoiceSettings.objects.filter(student=student, child_profile=child_profile).first()
    five_note = bool(voice and voice.five_note_mode)
    scale_steps = [
        skill_row(skill, label=label) for skill, label in SCALE_STEPS
        if not (five_note and skill in FIVE_NOTE_SKIPS)
    ]
    # Cadences levels 1-4 are Stage 1 (major), 5-8 Stage 2 (minor, shown as its levels 1-4).
    cadence_levels = [
        skill_row(skill, n=n, label=label, stage=1 if n <= 4 else 2, stage_n=n if n <= 4 else n - 4)
        for skill, n, label in CADENCE_LEVELS
    ]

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
    # Scored Intervals levels (see interval_levels.py): one row per level, with
    # its test results; the level to work on is the first not passed.
    interval_names = dict(StudentIntervalProgress.INTERVAL_CHOICES)
    interval_levels = learner_level_rows(student, child_profile)
    for row in interval_levels:
        row['label'] = ' and '.join(interval_names[i] for i in row['new_intervals'])
    interval_level = current_level(interval_levels)
    intervals_passed = sum(1 for row in interval_levels if row['passed'])
    interval_retests_due = [row['n'] for row in interval_levels if row['retest_due']]
    correct = sum(p.correct for p in intervals)
    sessions = list(
        # Only sessions with answers: every visit to the page starts one, and Explore never has answers.
        AuralTrainingSession.objects.filter(
            student=student, child_profile=child_profile, questions_attempted__gt=0,
        ).order_by('-started_at')[:5]
    )

    # Chords levels: a 10-question test each, like Intervals (see chord_levels.py).
    chord_skills = {k: v for k, v in skills.items() if k.startswith('chord.')}
    chord_rows = chord_levels.level_rows(chord_skills)
    chords_passed = sum(1 for row in chord_rows if row['passed'])
    chord_retests_due = [row['n'] for row in chord_rows if row['retest_due']]
    # Stage 2 Chords: inversions with figured bass.
    chord2_rows = chord_levels.level_rows(chord_skills, stage=2)
    chords2_passed = sum(1 for row in chord2_rows if row['passed'])
    chord2_retests_due = [row['n'] for row in chord2_rows if row['retest_due']]
    chords2_tried = any(row['attempts'] or row['last_practised'] for row in chord2_rows)

    # Melodies: three activities (Which line?, Spot the change, Sing or play it
    # back), each with its own levels, in Stage 1 (major) and Stage 2 (minor).
    melody_skills = {k: v for k, v in skills.items() if k.startswith('melody.')}
    melody_activities = []
    for stage in (1, 2):
        for activity in melody_levels.ACTIVITIES:
            rows = melody_levels.level_rows(melody_skills, activity, stage=stage)
            passed = sum(1 for row in rows if row['passed'])
            melody_activities.append({
                'stage': stage,
                'activity': activity,
                'name': melody_levels.ACTIVITY_NAMES[activity],
                'rows': rows,
                'passed': passed,
                'level': next(row['n'] for row in rows if row['current']),
                'retests_due': [row['n'] for row in rows if row['retest_due']],
                'tried': passed > 0 or any(row['attempts'] or row['last_practised'] for row in rows),
            })
    melody_rows = [row for a in melody_activities for row in a['rows']]
    melodies_passed = {s: sum(a['passed'] for a in melody_activities if a['stage'] == s) for s in (1, 2)}
    melodies_tried = {s: any(a['tried'] for a in melody_activities if a['stage'] == s) for s in (1, 2)}

    # Rhythm: four activities with their own levels, the same in both stages.
    rhythm_skills = {k: v for k, v in skills.items() if k.startswith('rhythm.')}
    rhythm_activities = []
    for activity in rhythm_levels.ACTIVITIES:
        rows = rhythm_levels.level_rows(rhythm_skills, activity)
        passed = sum(1 for row in rows if row['passed'])
        rhythm_activities.append({
            'activity': activity,
            'name': rhythm_levels.ACTIVITY_NAMES[activity],
            'rows': rows,
            'passed': passed,
            'count': len(rows),
            'level': next(row['n'] for row in rows if row['current']),
            'retests_due': [row['n'] for row in rows if row['retest_due']],
            'tried': passed > 0 or any(row['attempts'] or row['last_practised'] for row in rows),
        })
    rhythm_rows = [row for a in rhythm_activities for row in a['rows']]
    rhythm_passed = sum(a['passed'] for a in rhythm_activities)
    rhythm_tried = any(a['tried'] for a in rhythm_activities)

    dates = [row['last_practised'] for row in scale_steps + cadence_levels + interval_levels + chord_rows + chord2_rows + melody_rows
             + rhythm_rows if row['last_practised']]
    if sessions:
        dates.append(sessions[0].started_at)
    dates += [p.updated_at for p in intervals if p.attempts]

    scale_passed = sum(1 for row in scale_steps if row['passed'])
    cadences_passed = sum(1 for row in cadence_levels if row['passed'])
    cadences_passed_stage = {s: sum(1 for row in cadence_levels if row['passed'] and row['stage'] == s) for s in (1, 2)}

    # At a glance: how often, what's hard, where they're stuck.
    since = timezone.localdate() - timedelta(days=13)
    days_practised_14 = AuralPracticeDay.objects.filter(
        student=student, child_profile=child_profile, date__gte=since,
    ).count()
    hard_intervals = sorted(
        (
            {'name': p.get_interval_display(), 'accuracy': round(p.correct / p.attempts * 100)}
            for p in intervals if p.attempts >= HARD_MIN_ATTEMPTS
        ),
        key=lambda h: h['accuracy'],
    )
    hard_intervals = [h for h in hard_intervals if h['accuracy'] < HARD_BELOW_PERCENT][:3]

    stuck = []
    for n, row in enumerate(scale_steps, start=1):
        if not row['passed']:
            if row['attempts'] >= STUCK_MIN_ATTEMPTS:
                stuck.append({'short': f'Sing the Scale step {n}',
                              'text': f"Sing the Scale step {n} ({row['label']}): tried {row['attempts']} times, best {row['best']}/{row['max']}"})
            break
    for row in interval_levels:
        if not row['passed']:
            if row['attempts'] >= STUCK_MIN_ATTEMPTS:
                stuck.append({'short': f"Intervals level {row['n']}",
                              'text': f"Intervals level {row['n']} ({row['label']}): {row['attempts']} tests, best {row['best_score']}/{row['max_score']}"})
            break
    for rows, name in ((chord_rows, 'Chords level'), (chord2_rows, 'Chords Stage 2 level')):
        for row in rows:
            if not row['passed']:
                if row['attempts'] >= STUCK_MIN_ATTEMPTS:
                    stuck.append({'short': f"{name} {row['n']}",
                                  'text': f"{name} {row['n']} ({row['label']}): {row['attempts']} tests, best {row['best_score']}/{row['max_score']}"})
                break
    for a in melody_activities:
        for row in a['rows']:
            if not row['passed']:
                if row['attempts'] >= STUCK_MIN_ATTEMPTS:
                    name = f"Melodies{' Stage 2' if a['stage'] == 2 else ''}: {a['name']} level {row['n']}"
                    stuck.append({'short': name,
                                  'text': f"{name} ({row['label']}): {row['attempts']} tests, best {row['best_score']}/{row['max_score']}"})
                break
    for a in rhythm_activities:
        for row in a['rows']:
            if not row['passed']:
                if row['attempts'] >= STUCK_MIN_ATTEMPTS:
                    name = f"Rhythm: {a['name']} level {row['n']}"
                    stuck.append({'short': name,
                                  'text': f"{name} ({row['label']}): {row['attempts']} tests, best {row['best_score']}/{row['max_score']}"})
                break
    for stage in (1, 2):
        for row in (r for r in cadence_levels if r['stage'] == stage):
            if not row['passed']:
                if row['attempts'] >= STUCK_MIN_ATTEMPTS:
                    name = f"Cadences level {row['stage_n']}" if stage == 1 else f"Cadences Stage 2 level {row['stage_n']}"
                    stuck.append({'short': name,
                                  'text': f"{name} ({row['label']}): tried {row['attempts']} times, best {row['best']}/{row['max']}"})
                break

    return {
        'name': child_profile.full_name if child_profile else student.get_full_name(),
        'is_child': child_profile is not None,
        'voice': voice_summary,
        'scale_steps': scale_steps,
        'scale_passed': scale_passed,
        'scale_total': len(scale_steps),
        'interval_progress': intervals,
        'interval_attempts': attempts,
        'interval_accuracy': round(correct / attempts * 100) if attempts else 0,
        'intervals_unlocked': sum(1 for p in intervals if p.unlocked),
        'intervals_mastered': sum(1 for p in intervals if p.is_mastered),
        'interval_level': interval_level,
        'interval_levels': interval_levels,
        'intervals_passed': intervals_passed,
        'interval_retests_due': interval_retests_due,
        'interval_settings': interval_settings_text,
        'interval_levels_total': INTERVAL_LEVEL_COUNT,
        'recent_sessions': sessions,
        'chord_levels': chord_rows,
        'chords_passed': chords_passed,
        'chord_level': chord_levels.current_level(chord_rows),
        'chord_levels_total': chord_levels.LEVEL_COUNT,
        'chord_retests_due': chord_retests_due,
        'chord2_levels': chord2_rows,
        'chords2_passed': chords2_passed,
        'chord2_level': chord_levels.current_level(chord2_rows),
        'chord2_levels_total': chord_levels.STAGE2_COUNT,
        'chord2_retests_due': chord2_retests_due,
        'chords2_tried': chords2_tried,
        'melody_activities': melody_activities,
        'melodies_passed': melodies_passed[1],
        'melodies2_passed': melodies_passed[2],
        'melodies_tried': melodies_tried[1],
        'melodies2_tried': melodies_tried[2],
        # Per stage: every level of all three activities.
        'melody_levels_total': melody_levels.LEVEL_COUNT * len(melody_levels.ACTIVITIES),
        'rhythm_activities': rhythm_activities,
        'rhythm_passed': rhythm_passed,
        'rhythm_tried': rhythm_tried,
        'rhythm_levels_total': rhythm_levels.total_levels(),
        'cadence_levels': cadence_levels,
        'cadences_passed': cadences_passed,
        'cadences_passed_stage1': cadences_passed_stage[1],
        'cadences_passed_stage2': cadences_passed_stage[2],
        # Sing the Scale steps and Intervals, Melodies, Rhythm, Chords and Cadences levels passed (both stages).
        'steps_and_levels_passed': (scale_passed + intervals_passed + melodies_passed[1] + melodies_passed[2]
                                    + rhythm_passed + chords_passed + chords2_passed + cadences_passed),
        'last_practised': max(dates) if dates else None,
        'started': bool(skills or attempts or sessions),
        'days_practised_14': days_practised_14,
        'last_practised_words': practised_ago(
            AuralPracticeDay.objects.filter(student=student, child_profile=child_profile)
            .values_list('date', flat=True).first()
            or (timezone.localdate(max(dates)) if dates else None)
        ),
        'hard_intervals': hard_intervals,
        'stuck': stuck,
    }


def aural_one_line(summary):
    """
    One line for the lesson page, e.g. "Practised 3 days ago (4 days in the last
    2 weeks) · Intervals level 4 of 10 · Melodies 3/21 · Rhythm 2/25 · Chords 1/4 · Cadences 2/8 · finds Minor 6th, Major 7th hard".
    Melodies, Rhythm and Chords are left out until the learner has tried them.
    """
    if not summary['started']:
        return 'No aural training yet'
    parts = []
    when = summary['last_practised_words']
    if when:
        days = summary['days_practised_14']
        parts.append(f"Practised {when.lower()} ({days} day{'s' if days != 1 else ''} in the last 2 weeks)")
    parts.append(f"Sing the Scale {summary['scale_passed']}/{summary['scale_total']}")
    if summary['intervals_passed'] == summary['interval_levels_total']:
        intervals = f"Intervals all {summary['interval_levels_total']} levels passed"
    else:
        intervals = f"Intervals level {summary['interval_level']} of {summary['interval_levels_total']}"
    if summary['interval_retests_due']:
        due = summary['interval_retests_due']
        intervals += f" (re-test due on level{'s' if len(due) > 1 else ''} {', '.join(map(str, due))})"
    parts.append(intervals)
    for key, passed, label in (('melodies_tried', 'melodies_passed', 'Melodies'), ('melodies2_tried', 'melodies2_passed', 'Melodies Stage 2')):
        if summary[key]:
            parts.append(f"{label} {summary[passed]}/{summary['melody_levels_total']}")
    if summary['rhythm_tried']:
        parts.append(f"Rhythm {summary['rhythm_passed']}/{summary['rhythm_levels_total']}")
    if summary['chords_passed'] or any(row['attempts'] or row['last_practised'] for row in summary['chord_levels']):
        chords = f"Chords {summary['chords_passed']}/{summary['chord_levels_total']}"
        if summary['chord_retests_due']:
            due = summary['chord_retests_due']
            chords += f" (re-test due on level{'s' if len(due) > 1 else ''} {', '.join(map(str, due))})"
        parts.append(chords)
    if summary['chords2_tried'] or summary['chords2_passed']:
        chords2 = f"Chords Stage 2 {summary['chords2_passed']}/{summary['chord2_levels_total']}"
        if summary['chord2_retests_due']:
            due = summary['chord2_retests_due']
            chords2 += f" (re-test due on level{'s' if len(due) > 1 else ''} {', '.join(map(str, due))})"
        parts.append(chords2)
    parts.append(f"Cadences {summary['cadences_passed']}/{len(summary['cadence_levels'])}")
    if summary['hard_intervals']:
        parts.append('finds ' + ', '.join(h['name'] for h in summary['hard_intervals']) + ' hard')
    if summary['stuck']:
        parts.append('stuck on ' + ' and '.join(item['short'] for item in summary['stuck']))
    return ' · '.join(parts)


def learner_last_practised(student, child_profile=None):
    """
    When a learner last practised any part, in words, for the My Students
    list: "Today", "Yesterday", "5 days ago", "3 weeks ago"; None if never.
    """
    day = AuralPracticeDay.objects.filter(student=student, child_profile=child_profile).first()
    return practised_ago(day.date if day else None)


def practised_ago(day):
    """A date in words: "Today", "Yesterday", "5 days ago", "3 weeks ago"; None if no date."""
    if not day:
        return None
    days = (timezone.localdate() - day).days
    if days <= 0:
        return 'Today'
    if days == 1:
        return 'Yesterday'
    if days < 14:
        return f'{days} days ago'
    return timesince(day).split(',')[0] + ' ago'
