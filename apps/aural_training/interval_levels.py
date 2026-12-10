"""
Interval Training levels: ten levels, each adding one interval (two in level 1),
passed by a scored test of 10 questions (8 to pass). A passed level asks for a
re-test once RETEST_AFTER_DAYS have gone by since it was last passed: a prompt,
not a lock. See docs/INTERVAL_LEVELS_PLAN.md.

Level results are SkillProgress rows ('interval.level1' ... 'interval.level10').
Passing level n unlocks level n+1's new interval in StudentIntervalProgress, so
a level also counts as passed when the next level's new interval is already
unlocked. That covers pupils who moved up under the old 8 levels (5 right in a
row): old Level 7 unlocked m6 and m2 together, so new level 7 is passed and the
pupil is on level 8.
"""
from datetime import timedelta

from django.utils import timezone

# The interval(s) each level adds, level 1 first.
NEW_INTERVALS = [
    ['P5', 'P8'],
    ['P4'],
    ['M3'],
    ['m3'],
    ['M6'],
    ['M2'],
    ['m6'],
    ['m2'],
    ['M7'],
    ['m7'],
]
LEVEL_COUNT = len(NEW_INTERVALS)
TEST_LENGTH = 10
TEST_PASS_SCORE = 8          # matches PASS_FRACTION 0.75 in the skill-attempt API
TEST_MIN_EACH_NEW = 3        # each new interval comes up at least this often in a test
RETEST_AFTER_DAYS = 30


def skill_name(n):
    return f'interval.level{n}'


def level_intervals(n):
    """All the intervals in level n (1-based): everything up to and including its new ones."""
    return [i for new in NEW_INTERVALS[:n] for i in new]


def legacy_passed(n, unlocked):
    """Level n counts as passed because the next level's new interval is unlocked."""
    return n < LEVEL_COUNT and all(i in unlocked for i in NEW_INTERVALS[n])


def level_rows(unlocked, skills, now=None, open_all=False):
    """
    One dict per level for a learner.
      unlocked: set of unlocked interval keys (StudentIntervalProgress).
      skills: {skill name: SkillProgress} for the learner's 'interval.' skills.
      open_all: every level open (teacher preview).
    """
    now = now or timezone.now()
    rows = []
    for n in range(1, LEVEL_COUNT + 1):
        record = skills.get(skill_name(n))
        passed = bool(record and record.passed) or legacy_passed(n, unlocked)
        passed_at = record.passed_at if record and record.passed else None
        scored = bool(record and record.max_score)
        rows.append({
            'n': n,
            'skill': skill_name(n),
            'new_intervals': NEW_INTERVALS[n - 1],
            'intervals': level_intervals(n),
            'passed': passed,
            'best_score': record.best_score if scored else None,
            'max_score': record.max_score if scored else None,
            'attempts': record.attempts if record else 0,
            'passed_at': passed_at,
            'last_practised': record.last_practised_at if record else None,
            'retest_due': bool(passed and passed_at and now - passed_at >= timedelta(days=RETEST_AFTER_DAYS)),
        })
    # Open: passed levels and the first one not passed. Later levels are locked.
    current = next((r['n'] for r in rows if not r['passed']), LEVEL_COUNT)
    for r in rows:
        r['open'] = open_all or r['passed'] or r['n'] <= current
        r['current'] = r['n'] == current
    return rows


def current_level(rows):
    """The level to work on: the first not passed (the last level once all are passed)."""
    return next(r['n'] for r in rows if r['current'])


def learner_level_rows(student, child_profile=None, now=None, open_all=False):
    """Level rows for a learner, after recording any levels passed under the old rules."""
    from apps.aural_training.models import SkillProgress, StudentIntervalProgress

    now = now or timezone.now()
    unlocked = set(StudentIntervalProgress.objects.filter(
        student=student, child_profile=child_profile, unlocked=True,
    ).values_list('interval', flat=True))
    skills = {s.skill: s for s in SkillProgress.objects.filter(
        student=student, child_profile=child_profile, skill__startswith='interval.',
    )}
    # A level passed the old way gets a record, so its re-test clock starts now.
    for n in range(1, LEVEL_COUNT):
        name = skill_name(n)
        if legacy_passed(n, unlocked) and not (name in skills and skills[name].passed):
            record = skills.get(name) or SkillProgress(student=student, child_profile=child_profile, skill=name)
            record.passed = True
            record.passed_at = now
            record.save()
            skills[name] = record
    return level_rows(unlocked, skills, now, open_all)
