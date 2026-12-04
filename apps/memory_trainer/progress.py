"""
Moving through the stages (R18) and learning the last section first (R24).

Agreed 4 December 2026:
- Move up: the last 3 rated runs at the current stage are all solid and fall
  on at least 2 different days. Move back one stage: the last 3 are all lost.
  The pupil accepts or stays; staying needs 3 fresh runs before the next
  suggestion. Only runs since the latest stage change count.
- Teacher's own settings: no suggestions.
- Last section first: stage 1 starts at the final section (each section's last
  playing, so repeats don't add steps); after 2 solid runs
  in a row the section before is added (automatically). Each run has a
  4-bar lead-in, and the recorder plays the span's first 2 bars. Move-up is only
  suggested once the span covers the whole piece. Stages 2-3 use the whole
  piece.

Everything is worked out from the runs and the stage history, so nothing
needs keeping in step.
"""
from django.db import transaction
from django.utils import timezone

from .runplan import EPS, STAGES, Timeline, landmark_occurrences

RUNS_TO_MOVE = 3
DAYS_TO_MOVE_UP = 2
SOLID_TO_GROW_SPAN = 2
# Bars all parts play before a part-way start, so the pupil hears the music
# arrive there (agreed 4 December 2026)
SPAN_LEAD_IN_BARS = 4


# ---------------------------------------------------------------------------
# Last section first
# ---------------------------------------------------------------------------

def span_starts(piece):
    """Where stage 1 can start, in played order: None (the beginning), then the
    last time each section is played.

    The last playing only: with repeats, starting from a section's first time
    through adds nothing new (E, D E, E D E...), and from its last playing the
    span still includes everything after it. A section in the first bar (after
    a count-in, say) is the beginning.
    """
    structure = piece.structure or {}
    if not structure.get('bars'):
        return [None]
    tl = Timeline(structure)
    last = {}
    for occ in landmark_occurrences(structure, piece.landmark_names, kind='section'):
        last[occ['key']] = occ  # sorted by time, so the last one wins
    return [None] + sorted((o for o in last.values() if tl.bars_between(0.0, o['time']) > 1 + EPS),
                           key=lambda o: o['time'])


def span_active(assignment):
    """Does stage 1 currently start part-way through (last section first)?"""
    piece = assignment.piece
    if not piece.last_section_first or assignment.custom_settings or assignment.stage != 1:
        return False
    return assignment.span_sections < len(span_starts(piece))


def span_start(assignment):
    """The section occurrence the current span starts at, or None for the whole piece."""
    if not span_active(assignment):
        return None
    starts = span_starts(assignment.piece)
    return starts[len(starts) - assignment.span_sections]


def span_info(assignment):
    """For display: {'label', 'included', 'total'} or None."""
    start = span_start(assignment)
    if start is None:
        return None
    return {'label': start['label'], 'included': assignment.span_sections,
            'total': len(span_starts(assignment.piece))}


def _since(assignment):
    """Runs only count from the latest stage change (any reason)."""
    last = assignment.stage_changes.order_by('-at').values_list('at', flat=True).first()
    return last or assignment.created_at


def _rated_runs(assignment, limit, **filters):
    return list(assignment.runs.filter(started_at__gte=_since(assignment), stage=assignment.stage, **filters)
                .exclude(rating='').order_by('-started_at')[:limit])


@transaction.atomic
def grow_span_if_solid(assignment):
    """After a rating: add the section before once the span has 2 solid runs in a row.

    Returns the new start's label ('the beginning' for the whole piece), or None.
    """
    from .models import MemoryAssignment, MemoryStageChange
    assignment = MemoryAssignment.objects.select_for_update().get(pk=assignment.pk)
    if not span_active(assignment):
        return None
    runs = _rated_runs(assignment, SOLID_TO_GROW_SPAN, span=assignment.span_sections)
    if len(runs) < SOLID_TO_GROW_SPAN or any(r.rating != 'solid' for r in runs):
        return None
    assignment.span_sections += 1
    assignment.save(update_fields=['span_sections', 'updated_at'])
    start = span_start(assignment)
    label = start['label'] if start else 'the beginning'
    MemoryStageChange.objects.create(
        assignment=assignment, from_stage=assignment.stage, to_stage=assignment.stage,
        settings={'span_start': label}, changed_by='pupil', reason='span')
    return label


def reset_span(assignment):
    """Teacher: start stage 1 from the last section again."""
    from .models import MemoryStageChange
    assignment.span_sections = 1
    assignment.save(update_fields=['span_sections', 'updated_at'])
    MemoryStageChange.objects.create(
        assignment=assignment, from_stage=assignment.stage, to_stage=assignment.stage,
        changed_by='teacher', reason='span_reset')


# ---------------------------------------------------------------------------
# Suggestions (R18)
# ---------------------------------------------------------------------------

def suggestion(assignment):
    """{'direction': 'up'|'down', 'to_stage', 'to_name'} or None."""
    if assignment.custom_settings or assignment.stage not in STAGES:
        return None
    runs = _rated_runs(assignment, RUNS_TO_MOVE)
    if len(runs) < RUNS_TO_MOVE:
        return None
    ratings = {r.rating for r in runs}
    if ratings == {'solid'} and assignment.stage < max(STAGES) and not span_active(assignment):
        days = {timezone.localdate(r.started_at) for r in runs}
        if len(days) >= DAYS_TO_MOVE_UP:
            return _suggest('up', assignment.stage + 1)
    if ratings == {'lost'} and assignment.stage > min(STAGES):
        return _suggest('down', assignment.stage - 1)
    return None


def _suggest(direction, to_stage):
    return {'direction': direction, 'to_stage': to_stage, 'to_name': STAGES[to_stage]['name']}


@transaction.atomic
def answer_suggestion(assignment, accept):
    """The pupil moves as suggested, or stays. False if nothing was waiting."""
    from .models import MemoryAssignment, MemoryStageChange
    from .services import set_stage
    assignment = MemoryAssignment.objects.select_for_update().get(pk=assignment.pk)
    suggested = suggestion(assignment)
    if suggested is None:
        return False
    if accept:
        set_stage(assignment, stage=suggested['to_stage'], by='pupil',
                  reason='suggested_up' if suggested['direction'] == 'up' else 'suggested_down')
    else:
        MemoryStageChange.objects.create(
            assignment=assignment, from_stage=assignment.stage, to_stage=assignment.stage,
            changed_by='pupil', reason='stayed',
            settings={'declined': suggested['direction']})
    return True
