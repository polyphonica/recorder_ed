"""
Run plans: which stretch of the piece plays, and where the pupil's part is
silenced, for one run at a stage. The player only carries a plan out.

Everything works on the import's `structure` (bars in played order, MIDI
times in seconds). Lengths are measured in bars, as fractional bar
positions, so tempo changes don't distort them.

Rules (product brief, "Stages" and R6-R13):
- Gaps always end where the audio can rejoin: a phrase start ("P" mark) or a
  rehearsal mark (R7), or the end of the stretch being played.
- G1/G2 gaps also start at one of those; G3/G4 may start on any beat (R6).
- G1 never silences bars 1-2 or the final bar of the piece (R9).
- Gap positions are new on every run: they come from the seed (R8).
- Between gaps there is at least MIN_ANCHOR_BARS of the pupil's part.
- Stages 4-9 start at a landmark, and the first gap starts there. With no
  lead-in a one-bar count-in plays (the click part alone), leading into the
  landmark even when it is an upbeat (R13).
"""
import random
from bisect import bisect_right

from .score_import.build import pass_label

EPS = 1e-6

GAP_LEVELS = {
    #        bars (min, max), share of the stretch silenced, gaps may start mid-phrase
    'G1': {'bars': (1, 2), 'share': 0.25, 'mid_phrase': False},
    'G2': {'bars': (2, 4), 'share': 0.40, 'mid_phrase': False},
    'G3': {'bars': (2, 4), 'share': 0.40, 'mid_phrase': True},
    'G4': {'bars': (4, 8), 'share': 0.65, 'mid_phrase': True},
    'full': {'bars': None, 'share': 1.0, 'mid_phrase': False},
}

# gaps, start (beginning | section | landmark), lead-in bars (None = count-in only)
STAGES = {
    1: {'name': 'First answers', 'gaps': 'G1', 'start': 'beginning', 'lead_in': None},
    2: {'name': 'Longer answers', 'gaps': 'G2', 'start': 'beginning', 'lead_in': None},
    3: {'name': 'Full run-through', 'gaps': 'full', 'start': 'beginning', 'lead_in': None},
    4: {'name': 'Section starts', 'gaps': 'G2', 'start': 'section', 'lead_in': 4},
    5: {'name': 'Shorter run-up', 'gaps': 'G2', 'start': 'section', 'lead_in': 1},
    6: {'name': 'Mid-phrase gaps', 'gaps': 'G3', 'start': 'section', 'lead_in': 1},
    7: {'name': 'Cold starts', 'gaps': 'G3', 'start': 'section', 'lead_in': None},
    8: {'name': 'Anywhere', 'gaps': 'G3', 'start': 'landmark', 'lead_in': None},
    9: {'name': 'Anchors only', 'gaps': 'G4', 'start': 'landmark', 'lead_in': None},
}

# What the pupil reads about each stage (they never see gap levels or bar numbers)
STAGE_HELP = {
    1: 'Play from the beginning. Short bits of your part drop out: play them from memory.',
    2: 'Play from the beginning. Longer bits of your part drop out.',
    3: 'Play the whole piece from memory, with the accompaniment.',
    4: 'Start at a section. You hear a few bars first, then play from memory.',
    5: 'Start at a section, with just one bar to get going.',
    6: 'Start at a section. Your part can drop out in the middle of a phrase.',
    7: 'Start at a section with only a count-in.',
    8: 'Start anywhere in the piece with only a count-in.',
    9: 'Start anywhere. Your part is mostly silent: the audio only helps now and then.',
}

METRONOME_CHOICES = ('throughout', 'gaps', 'off')
START_CHOICES = ('beginning', 'section', 'landmark')
LEAD_IN_CHOICES = (None, 1, 4)

MIN_ANCHOR_BARS = 1.0       # the pupil's part sounds for at least this long between gaps
MIN_SEGMENT_BARS = 4.0      # a start from a landmark plays at least this far...
MIN_SEGMENT_BARS_G4 = 8.0   # ...or this far when gaps are 4-8 bars
TAIL_BARS = 1.0             # after the stretch, so the pupil hears the audio rejoin
ATTEMPTS = 40               # random fills tried: the first near enough the target wins...
SHARE_CLOSE_ENOUGH = 0.05   # ...within this; otherwise the nearest. (Always taking the
                            # nearest would give the same gaps every run: R8.)


class PlanError(ValueError):
    pass


def stage_settings(stage):
    try:
        s = STAGES[int(stage)]
    except (KeyError, TypeError, ValueError):
        raise PlanError(f'There is no stage {stage}.')
    return {'gaps': s['gaps'], 'start': s['start'], 'lead_in': s['lead_in']}


def clean_settings(settings):
    """A teacher's free settings (R16), checked; raises PlanError."""
    if not isinstance(settings, dict):
        raise PlanError('Settings are missing.')
    gaps, start, lead_in = settings.get('gaps'), settings.get('start'), settings.get('lead_in')
    if gaps not in GAP_LEVELS:
        raise PlanError(f'Unknown gap level {gaps!r}.')
    if start not in START_CHOICES:
        raise PlanError(f'Unknown starting point {start!r}.')
    if lead_in not in LEAD_IN_CHOICES:
        raise PlanError(f'Unknown lead-in {lead_in!r}.')
    if start == 'beginning':
        lead_in = None
    return {'gaps': gaps, 'start': start, 'lead_in': lead_in}


GAP_WORDS = {'G1': 'short gaps at phrase starts', 'G2': '2–4 bar gaps at phrase starts',
             'G3': '2–4 bar gaps, may start mid-phrase', 'G4': '4–8 bar gaps, anchors only',
             'full': 'whole part silent'}
START_WORDS = {'beginning': 'from the beginning', 'section': 'from a section', 'landmark': 'from any landmark'}


def describe_settings(settings):
    """'2–4 bar gaps at phrase starts, from a section, 1-bar lead-in'."""
    parts = [GAP_WORDS.get(settings.get('gaps'), ''), START_WORDS.get(settings.get('start'), '')]
    if settings.get('start') != 'beginning':
        lead = settings.get('lead_in')
        parts.append(f'{lead}-bar lead-in' if lead else 'count-in only')
    return ', '.join(p for p in parts if p)


def matching_stage(settings):
    """The named stage with exactly these settings, or None."""
    for n in STAGES:
        if stage_settings(n) == settings:
            return n
    return None


def run_mode(settings):
    """How the practice log names a run (R26)."""
    if settings.get('start') == 'beginning':
        return 'run_through'
    return 'section_start' if settings.get('lead_in') else 'cold_start'


# ---------------------------------------------------------------------------
# Bar positions
# ---------------------------------------------------------------------------

class Timeline:
    """Converts between seconds and bar positions (bar index + fraction)."""

    def __init__(self, structure):
        self.bars = structure['bars']
        self.starts = [b['start'] for b in self.bars]
        self.duration = structure['duration']
        self.beats = structure.get('beats', [])

    def pos(self, t):
        i = max(0, bisect_right(self.starts, t + EPS) - 1)
        b = self.bars[i]
        return i + min(1.0, max(0.0, (t - b['start']) / b['dur'])) if b['dur'] else float(i)

    def time(self, p):
        p = max(0.0, min(float(len(self.bars)), p))
        i = min(int(p), len(self.bars) - 1)
        b = self.bars[i]
        return b['start'] + (p - i) * b['dur']

    def bars_between(self, a, b):
        return self.pos(b) - self.pos(a)

    def bar_at(self, t):
        return self.bars[max(0, bisect_right(self.starts, t + EPS) - 1)]

    def bar_line_before(self, t, bars_back):
        """Start of the bar `bars_back` bars before the bar holding t."""
        i = max(0, bisect_right(self.starts, t + EPS) - 1)
        return self.bars[max(0, i - bars_back)]['start']

    def bar_starts_in(self, a, b):
        return [s for s in self.starts if a + EPS < s < b - EPS]

    def beats_in(self, a, b):
        return [t for t in self.beats if a - EPS <= t < b - EPS]


# ---------------------------------------------------------------------------
# Landmarks
# ---------------------------------------------------------------------------

def landmark_occurrences(structure, names=None, kind=None):
    """Every time a landmark is played, in order: (time, key, label, kind)."""
    names = names or {}
    out = []
    for lm in structure.get('landmarks', []):
        if kind and lm['kind'] != kind:
            continue
        name = names.get(lm['key']) or lm['default_name']
        for occ in lm['occurrences']:
            out.append({'time': occ['time'], 'key': lm['key'], 'pass': occ['pass'], 'kind': lm['kind'],
                        'label': pass_label(name, occ['pass']), 'bar': occ['bar']})
    out.sort(key=lambda o: o['time'])
    return out


def rejoin_points(structure):
    """Times where the audio may come back in: phrase starts and rehearsal marks (R7)."""
    times = {occ['time'] for ph in structure.get('phrases', []) for occ in ph['occurrences']}
    times |= {occ['time'] for lm in structure.get('landmarks', []) if lm['kind'] == 'section'
              for occ in lm['occurrences']}
    return sorted(times)


# ---------------------------------------------------------------------------
# Gaps
# ---------------------------------------------------------------------------

def _candidates(tl, level, seg_from, seg_to, boundaries, protected, first_from=None):
    """All allowed gaps (from, to) inside the stretch, by gap level."""
    lo, hi = GAP_LEVELS[level]['bars']
    ends = [b for b in boundaries if seg_from + EPS < b <= seg_to + EPS]
    if GAP_LEVELS[level]['mid_phrase']:
        starts = sorted(set(tl.beats_in(seg_from, seg_to)) | {b for b in boundaries if b < seg_to - EPS})
    else:
        starts = [b for b in boundaries if b < seg_to - EPS]
    starts = [s for s in starts if s >= seg_from - EPS]
    boundary_set = set(boundaries)

    def allowed(a, b):
        return not any(a < p_to - EPS and b > p_from + EPS for p_from, p_to in protected)

    out, nearest_spans = [], []
    for a in starts:
        spans = [(tl.bars_between(a, b), b) for b in ends if b > a + EPS and allowed(a, b)]
        if not spans:
            continue
        fitting = [(length, b) for length, b in spans if lo - 0.01 <= length <= hi + 0.01]
        if fitting:
            out.extend((a, b) for _, b in fitting)
        elif a in boundary_set:
            nearest = min(spans, key=lambda s: lo - s[0] if s[0] < lo else s[0] - hi)
            nearest_spans.append((a, nearest[1]))
    # Phrases that don't fit the range are snapped to the nearest span (R23),
    # but only where needed: for the first gap of a start from a landmark, or
    # when no phrase in the stretch fits at all (sparse "P" marks).
    if first_from is not None and not any(abs(a - first_from) < EPS for a, _ in out):
        out.extend(c for c in nearest_spans if abs(c[0] - first_from) < EPS)
    if not out:
        out = nearest_spans
    return out


def _fill(rng, tl, cands, target, seg_from, seg_to, first_from):
    """One random fill: add gaps until the silenced share reaches the target."""
    seg_len = tl.bars_between(seg_from, seg_to)
    chosen = []
    total = 0.0
    pool = cands[:]
    rng.shuffle(pool)
    if first_from is not None:
        firsts = [c for c in pool if abs(c[0] - first_from) < EPS]
        if firsts:
            chosen.append(firsts[0])
            total += tl.bars_between(*firsts[0])
    for a, b in pool:
        length = tl.bars_between(a, b)
        if chosen and total + length > target * seg_len + 0.5 * length:
            continue
        clear = all(tl.bars_between(b, ca) >= MIN_ANCHOR_BARS - 0.01 or tl.bars_between(cb, a) >= MIN_ANCHOR_BARS - 0.01
                    for ca, cb in chosen)
        if clear:
            chosen.append((a, b))
            total += length
        if total >= target * seg_len:
            break
    return sorted(chosen), (total / seg_len if seg_len else 0.0)


def choose_gaps(structure, level, seg_from, seg_to, seed, first_from=None):
    """Gaps for one run, as a sorted list of (from, to) times, and the share silenced."""
    if level == 'full':
        return [(seg_from, seg_to)], 1.0
    tl = Timeline(structure)
    boundaries = sorted(set(rejoin_points(structure)) | {seg_from, seg_to})
    protected = []
    if level == 'G1':
        # R9: never bars 1-2 or the final bar of the piece. Bars 1-2 of the
        # run too, when it starts part-way (last section first), so the pupil
        # finds their place by playing along.
        protected.append((0.0, tl.time(2.0)))
        if seg_from > EPS:
            protected.append((seg_from, tl.time(min(tl.pos(seg_from) + 2.0, float(len(tl.bars))))))
        protected.append((tl.time(len(tl.bars) - 1.0), tl.duration))
    cands = _candidates(tl, level, seg_from, seg_to, boundaries, protected, first_from)
    if not cands:
        return [], 0.0
    target = GAP_LEVELS[level]['share']
    rng = random.Random(seed)
    best = None
    for _ in range(ATTEMPTS):
        gaps, share = _fill(rng, tl, cands, target, seg_from, seg_to, first_from)
        if first_from is not None and not (gaps and abs(gaps[0][0] - first_from) < EPS):
            continue
        if abs(share - target) <= SHARE_CLOSE_ENOUGH:
            return gaps, share
        if best is None or abs(share - target) < abs(best[1] - target) - EPS:
            best = (gaps, share)
    return best if best else ([], 0.0)


# ---------------------------------------------------------------------------
# Run plan
# ---------------------------------------------------------------------------

def _start_points(structure, names, start):
    if start == 'section':
        return landmark_occurrences(structure, names, kind='section')
    return landmark_occurrences(structure, names)


def make_plan(structure, settings, *, names=None, seed=None, start_at=None, metronome='throughout',
              audio_offset=0.0, teacher=False):
    """Build the run plan the player carries out.

    settings: {'gaps': 'G1'..'G4'|'full', 'start': 'beginning'|'section'|'landmark',
               'lead_in': bars or None}
    start_at: (landmark key, pass) to start from, instead of a random one. For
              'beginning' stages it starts the run-through there instead (last
              section first).
    """
    names = names or {}
    if not structure or not structure.get('bars'):
        raise PlanError('This piece has not been read yet.')
    level = settings.get('gaps')
    if level not in GAP_LEVELS:
        raise PlanError(f'Unknown gap level {level!r}.')
    if metronome not in METRONOME_CHOICES:
        metronome = 'throughout'
    if seed is None:
        seed = random.randrange(1, 2 ** 31)
    rng = random.Random(seed)
    tl = Timeline(structure)
    duration = structure['duration']

    all_marks = landmark_occurrences(structure, names)
    start_mode = settings.get('start', 'beginning')
    chosen = None
    if start_at:
        key, pass_no = start_at
        chosen = next((o for o in all_marks if o['key'] == key and o['pass'] == int(pass_no)), None)
        if chosen is None:
            raise PlanError("That landmark isn't in this piece.")

    if start_mode == 'beginning':
        seg_from = chosen['time'] if chosen else 0.0
        seg_to = duration
        first_from = None
    else:
        points = _start_points(structure, names, start_mode)
        min_bars = MIN_SEGMENT_BARS_G4 if level == 'G4' else MIN_SEGMENT_BARS
        if chosen is None:
            usable = [o for o in points if tl.bars_between(o['time'], duration) >= 1.0]
            if not usable:
                raise PlanError('This piece has no landmarks to start from.')
            chosen = rng.choice(usable)
        seg_from = chosen['time']
        # Up to the next landmark of the same kind, at least min_bars on
        seg_to = next((o['time'] for o in points if tl.bars_between(seg_from, o['time']) >= min_bars - 0.01),
                      duration)
        first_from = seg_from

    gaps, share = choose_gaps(structure, level, seg_from, seg_to, seed, first_from=first_from)

    # Lead-in (all parts) or count-in (click alone) before the start
    lead_in = count_in = None
    play_from = seg_from
    if seg_from > EPS:
        bars_back = settings.get('lead_in')
        if bars_back:
            back_from = tl.bar_line_before(seg_from, bars_back)
            if abs(back_from - seg_from) < EPS:  # the landmark is a bar line
                back_from = tl.bar_line_before(seg_from - EPS, bars_back - 1)
            lead_in = {'from': round(back_from, 4), 'to': round(seg_from, 4)}
            play_from = back_from
        else:
            count_in = _count_in(tl, seg_from)
            play_from = count_in['from']
    elif start_mode != 'beginning':
        # Starting at the very first note: there's no bar before to borrow
        # the click from, so the player makes the clicks itself.
        count_in = _count_in(tl, 0.0)

    play_to = duration
    if start_mode != 'beginning' and seg_to < duration - EPS:
        play_to = tl.time(tl.pos(seg_to) + TAIL_BARS)

    plan = {
        'seed': seed,
        'settings': dict(settings),
        'metronome': metronome,
        'audio_offset': round(audio_offset, 4),
        'click_first_onset': structure.get('click_first_onset'),
        'play_from': round(play_from, 4),
        'play_to': round(play_to, 4),
        'start': round(seg_from, 4),
        'end': round(seg_to, 4),
        'start_label': chosen['label'] if chosen else '',
        'start_key': [chosen['key'], chosen['pass']] if chosen else None,
        'lead_in': lead_in,
        'count_in': count_in,
        'gaps': [{'from': round(a, 4), 'to': round(b, 4),
                  'bars': round(tl.bars_between(a, b), 2),
                  'bar_starts': [round(s, 4) for s in tl.bar_starts_in(a, b)]} for a, b in gaps],
        'share': round(share, 3),
        'landmarks': [[round(o['time'], 4), o['label']] for o in all_marks],
    }
    if teacher:
        plan['bars'] = [[b['start'], b['n'], b['written']] for b in structure['bars']
                        if play_from - EPS <= b['start'] < play_to]
    return plan


def _count_in(tl, at):
    """One bar of the click alone, ending exactly at `at` (an upbeat included).

    It uses the click part's own audio for the bar before the landmark, so it
    has the right tempo and metre. At time 0 there is no bar before: the
    count-in then has negative times, copying the first bar's beats, and is
    marked synthetic so the player makes the clicks.
    """
    if at <= EPS:
        bar = tl.bars[0]
        beats = [t - bar['dur'] for t in tl.beats_in(0.0, bar['start'] + bar['dur'])]
        return {'from': round(-bar['dur'], 4), 'to': 0.0, 'beats': [round(t, 4) for t in beats],
                'synthetic': True}
    first = max(0.0, tl.time(tl.pos(at) - 1.0))
    return {'from': round(first, 4), 'to': round(at, 4),
            'beats': [round(t, 4) for t in tl.beats_in(first, at)], 'synthetic': False}


def listen_plan(structure, start, *, audio_offset=0.0):
    """Plain playback from a time, no gaps: for "Play from here" on the check page."""
    return {
        'seed': None, 'settings': None, 'metronome': 'throughout',
        'audio_offset': round(audio_offset, 4),
        'click_first_onset': structure.get('click_first_onset'),
        'play_from': max(0.0, start), 'play_to': structure['duration'],
        'start': start, 'end': structure['duration'], 'lead_in': None, 'count_in': None,
        'gaps': [], 'share': 0.0, 'landmarks': [],
    }
