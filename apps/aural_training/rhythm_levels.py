"""
Rhythm levels (agreed 12 Dec 2026). Taps come from a tap pad or the space bar;
clapping into the mic is for later.

Four activities:
  tap     Tap it back - a bar of clicks, then a rhythm; the learner taps it back
          and each note is marked for timing (static/js/aural/rhythm-core.js).
  which   Which rhythm? - several rhythms are written out, one is played: which?
  change  Spot the change - a rhythm is written and played, then played again
          with one change inside whole beats: where?
  beat    Feel the beat - a short piece plays; tap along, then say 2, 3 or 4
          beats in a bar (6/8 counts as 2). Only the answer is scored.

tap, which and change share one ladder of seven levels; beat has its own four.
Each activity has its own levels, as in Melodies: unscored practice, then a
test, and a re-test due RETEST_AFTER_DAYS after a pass. Rhythm is the same in
both stages.

Level results are SkillProgress rows 'rhythm.<activity>.levelN'.
"""
from datetime import timedelta

from django.utils import timezone

from .interval_levels import RETEST_AFTER_DAYS

ACTIVITIES = ['tap', 'which', 'change', 'beat']
ACTIVITY_NAMES = {
    'tap': 'Tap it back',
    'which': 'Which rhythm?',
    'change': 'Spot the change',
    'beat': 'Feel the beat',
}
# (questions in a test, score to pass): the server passes at 75% or more.
TESTS = {
    'tap': (5, 4),
    'which': (10, 8),
    'change': (10, 8),
    'beat': (8, 6),
}

# Level titles, level 1 first (as in rhythm-core.js).
LEVEL_TITLES = [
    'Crotchets and minims',
    'Three and two beats in a bar',
    'Rests',
    'Quavers',
    'Dotted crotchets',
    'Four bars and semiquavers',
    'Six-eight time',
]
BEAT_LEVEL_TITLES = [
    'Two or three time',
    'Two, three or four time',
    'Lighter accents, more tempos',
    'Six-eight time too',
]


def titles(activity):
    return BEAT_LEVEL_TITLES if activity == 'beat' else LEVEL_TITLES


def level_count(activity):
    return len(titles(activity))


def level_title(activity, n):
    return titles(activity)[n - 1]


def skill_name(activity, n):
    return f'rhythm.{activity}.level{n}'


def skill_prefix(activity=None):
    return 'rhythm.' + (f'{activity}.' if activity else '')


def skill_choices():
    """(skill, label) pairs for SkillProgress.skill."""
    return [
        (skill_name(a, n), f'Rhythm, {ACTIVITY_NAMES[a]}: level {n} ({level_title(a, n).lower()})')
        for a in ACTIVITIES for n in range(1, level_count(a) + 1)
    ]


def total_levels():
    return sum(level_count(a) for a in ACTIVITIES)


def level_rows(skills, activity, now=None, open_all=False):
    """
    One dict per level of one activity for a learner.
      skills: {skill name: SkillProgress} for the learner's 'rhythm.' skills.
      open_all: every level open (teacher preview).
    Levels open as in Melodies: level 1, passed levels, any level up to the one
    after the highest passed, and any level already tested.
    """
    now = now or timezone.now()
    count = level_count(activity)
    rows = []
    for n in range(1, count + 1):
        name = skill_name(activity, n)
        record = skills.get(name)
        passed = bool(record and record.passed)
        passed_at = record.passed_at if passed else None
        rows.append({
            'n': n,
            'skill': name,
            'activity': activity,
            'label': level_title(activity, n),
            'passed': passed,
            'best_score': record.best_score if record and record.max_score else None,
            'max_score': record.max_score if record and record.max_score else None,
            'attempts': record.attempts if record else 0,
            'passed_at': passed_at,
            'last_practised': record.last_practised_at if record else None,
            'retest_due': bool(passed and passed_at and now - passed_at >= timedelta(days=RETEST_AFTER_DAYS)),
        })
    current = next((r['n'] for r in rows if not r['passed']), count)
    highest_passed = max((r['n'] for r in rows if r['passed']), default=0)
    for r in rows:
        r['open'] = open_all or r['passed'] or r['n'] <= max(current, highest_passed + 1) or r['attempts'] > 0
        r['current'] = r['n'] == current
    return rows


def learner_rhythm_rows(student, child_profile=None, now=None, open_all=False):
    """{activity: rows} for a learner."""
    from .models import SkillProgress

    skills = {s.skill: s for s in SkillProgress.objects.filter(
        student=student, child_profile=child_profile, skill__startswith=skill_prefix(),
    )}
    return {a: level_rows(skills, a, now, open_all) for a in ACTIVITIES}


def rows_for_page(rows_by_activity):
    """The rows as JSON-friendly dicts for the Rhythm page."""
    return {
        activity: [
            {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in r.items() if k != 'last_practised'}
            for r in rows
        ]
        for activity, rows in rows_by_activity.items()
    }
