"""
Melodies levels (agreed 12 Dec 2026): hold a whole melody in your head.

Three activities share one level ladder (static/js/aural/melody-core.js):
  which   Which line? - several short lines are written out, one is played: which?
  change  Spot the change - one line is written and played, then played again
          with one note changed: which note?
  sing    Sing or play it back - a bar of clicks, the melody, another bar of
          clicks, then the learner sings it or plays it on any instrument; the
          mic marks the pitches (any octave), not the rhythm.

Each activity has its own levels, as in Chords: unscored practice, then a test
(which and change: 10 questions, 8 to pass; sing: 5 melodies, 4 to pass), and a
re-test due RETEST_AFTER_DAYS after a pass. Stage 1 is major keys; Stage 2 is
the same ladder in minor keys (la-based).

Level results are SkillProgress rows 'melody.<activity>.levelN' (Stage 1) and
'melody.s2.<activity>.levelN' (Stage 2).
"""
from datetime import timedelta

from django.utils import timezone

from .interval_levels import RETEST_AFTER_DAYS

ACTIVITIES = ['which', 'change', 'sing']
ACTIVITY_NAMES = {
    'which': 'Which line?',
    'change': 'Spot the change',
    'sing': 'Sing or play it back',
}
# (questions in a test, score to pass): the server passes at 75% or more.
TESTS = {
    'which': (10, 8),
    'change': (10, 8),
    'sing': (5, 4),
}

# Short descriptions of the levels, level 1 first (as in melody-core.js).
LEVEL_TITLES = [
    'Doh, re and mi',
    'Up to soh',
    'Leaps between doh, mi and soh',
    'Add la and the soh below',
    'The whole octave',
    'Four bars, new time signatures and quavers',
    'Dotted rhythms and endings on soh',
]
# Stage 2 (minor keys): la-based solfa, la is the key note.
LEVEL_TITLES_MINOR = [
    'La, ti and doh',
    'Up to mi',
    'Leaps between la, doh and mi',
    'Add fa and the mi below',
    'The whole octave',
    'Four bars, new time signatures and quavers',
    'Dotted rhythms and endings on mi',
]
LEVEL_COUNT = len(LEVEL_TITLES)


def level_title(n, stage=1):
    return (LEVEL_TITLES_MINOR if stage == 2 else LEVEL_TITLES)[n - 1]


def skill_name(activity, n, stage=1):
    return f'melody.s2.{activity}.level{n}' if stage == 2 else f'melody.{activity}.level{n}'


def skill_prefix(activity=None, stage=1):
    base = 'melody.s2.' if stage == 2 else 'melody.'
    return base + (f'{activity}.' if activity else '')


def skill_choices():
    """(skill, label) pairs for SkillProgress.skill, Stage 1 then Stage 2."""
    out = []
    for stage in (1, 2):
        for activity in ACTIVITIES:
            for n in range(1, LEVEL_COUNT + 1):
                title = level_title(n, stage)
                where = f'stage 2, level {n} (minor: {title.lower()})' if stage == 2 else f'level {n} ({title.lower()})'
                out.append((skill_name(activity, n, stage), f'Melodies, {ACTIVITY_NAMES[activity]}: {where}'))
    return out


def level_rows(skills, activity, now=None, stage=1, open_all=False):
    """
    One dict per level of one activity for a learner.
      skills: {skill name: SkillProgress} for the learner's 'melody.' skills.
      open_all: every level open (teacher preview).
    Levels open as in Chords: level 1, passed levels, any level up to the one
    after the highest passed, and any level already tested.
    """
    now = now or timezone.now()
    rows = []
    for n in range(1, LEVEL_COUNT + 1):
        name = skill_name(activity, n, stage)
        record = skills.get(name)
        passed = bool(record and record.passed)
        passed_at = record.passed_at if passed else None
        rows.append({
            'n': n,
            'skill': name,
            'stage': stage,
            'activity': activity,
            'label': level_title(n, stage),
            'passed': passed,
            'best_score': record.best_score if record and record.max_score else None,
            'max_score': record.max_score if record and record.max_score else None,
            'attempts': record.attempts if record else 0,
            'passed_at': passed_at,
            'last_practised': record.last_practised_at if record else None,
            'retest_due': bool(passed and passed_at and now - passed_at >= timedelta(days=RETEST_AFTER_DAYS)),
        })
    current = next((r['n'] for r in rows if not r['passed']), LEVEL_COUNT)
    highest_passed = max((r['n'] for r in rows if r['passed']), default=0)
    for r in rows:
        r['open'] = open_all or r['passed'] or r['n'] <= max(current, highest_passed + 1) or r['attempts'] > 0
        r['current'] = r['n'] == current
    return rows


def learner_melody_rows(student, child_profile=None, now=None, stage=1, open_all=False):
    """{activity: rows} for a learner, for one stage."""
    from .models import SkillProgress

    skills = {s.skill: s for s in SkillProgress.objects.filter(
        student=student, child_profile=child_profile, skill__startswith=skill_prefix(stage=stage),
    )}
    return {a: level_rows(skills, a, now, stage, open_all) for a in ACTIVITIES}


def rows_for_page(rows_by_activity):
    """The rows as JSON-friendly dicts for the Melodies page."""
    return {
        activity: [
            {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in r.items() if k != 'last_practised'}
            for r in rows
        ]
        for activity, rows in rows_by_activity.items()
    }
