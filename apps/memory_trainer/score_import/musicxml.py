"""
MusicXML reader for the Memory Trainer.

Reads, for every written bar: its length, time signature, repeats, 1st/2nd-time
endings, jumps (segno, coda, D.S., D.C., To Coda, Fine, from <sound>
attributes), rehearsal marks, and, per part, the notes and "P" phrase marks
at their musical position (visual <offset>s are ignored).

Accepts plain .musicxml/.xml and compressed .mxl files.
"""
import io
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from fractions import Fraction

from . import ScoreImportError

STEPS = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
JUMP_KEYS = ('segno', 'coda', 'dalsegno', 'dacapo', 'tocoda', 'fine')
PHRASE_MARK = 'P'


@dataclass
class Bar:
    index: int                  # 0-based written position
    number: str                 # the bar number as printed ("1", "12a", ...)
    quarters: Fraction          # length
    time: str                   # time signature in force, e.g. "6/8"
    implicit: bool = False      # pickup bar
    repeat_forward: bool = False
    repeat_backward: int = 0    # times to play (0 = no backward repeat)
    ending_start: list = None   # ending numbers starting here, e.g. [1]
    ending_stop: bool = False
    jumps: dict = field(default_factory=dict)
    rehearsal: list = field(default_factory=list)


@dataclass
class Part:
    id: str
    name: str
    notes: list = field(default_factory=list)          # per bar: [(onset_q Fraction, midi pitch or None)]
    phrase_marks: list = field(default_factory=list)   # [(bar index, position_q Fraction)]


@dataclass
class Score:
    bars: list
    parts: list

    def part(self, part_id):
        return next((p for p in self.parts if p.id == part_id), None)


def load(data, filename=''):
    """Parse MusicXML bytes into a Score. Raises ScoreImportError."""
    try:
        if filename.lower().endswith('.mxl') or data[:2] == b'PK':
            root = _load_mxl(data)
        else:
            root = ET.fromstring(data)
    except (ET.ParseError, zipfile.BadZipFile, KeyError, ValueError):
        raise ScoreImportError("The MusicXML file couldn't be read. Please export it again from Sibelius.")
    if root.tag != 'score-partwise':
        raise ScoreImportError("This MusicXML file isn't in the usual (part-wise) layout. "
                               "Please export it again from Sibelius.")
    return _read(root)


def _load_mxl(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    container = ET.fromstring(z.read('META-INF/container.xml'))
    rootfile = container.find('.//rootfile')
    if rootfile is None:
        raise ValueError('no rootfile')
    return ET.fromstring(z.read(rootfile.get('full-path')))


def _int(text, default=0):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _pitch(note):
    pt = note.find('pitch')
    if pt is None:
        return None
    step = pt.findtext('step')
    if step not in STEPS:
        return None
    return (_int(pt.findtext('octave')) + 1) * 12 + STEPS[step] + round(float(pt.findtext('alter') or 0))


def _read(root):
    names = {sp.get('id'): (sp.findtext('part-name') or '').strip() for sp in root.iter('score-part')}
    xml_parts = root.findall('part')
    if not xml_parts or not xml_parts[0].findall('measure'):
        raise ScoreImportError("The MusicXML file has no bars in it.")

    nbars = len(xml_parts[0].findall('measure'))
    bars = [None] * nbars
    lengths = [Fraction(0)] * nbars
    parts = []

    for xp in xml_parts:
        part = Part(id=xp.get('id'), name=names.get(xp.get('id'), ''))
        divisions, time = 1, '4/4'
        for idx, m in enumerate(xp.findall('measure')):
            if idx >= nbars:
                break
            if bars[idx] is None:
                bars[idx] = Bar(index=idx, number=m.get('number') or str(idx + 1), quarters=Fraction(0),
                                time=time, implicit=m.get('implicit') == 'yes')
            bar = bars[idx]

            pos = longest = 0
            last_start = 0
            notes = []
            for el in m:
                tag = el.tag
                if tag == 'attributes':
                    d = el.find('divisions')
                    if d is not None:
                        divisions = max(1, _int(d.text, 1))
                    ts = el.find('time')
                    if ts is not None and ts.findtext('beats'):
                        time = f"{ts.findtext('beats')}/{ts.findtext('beat-type')}"
                elif tag == 'note':
                    if el.find('grace') is not None or el.find('cue') is not None:
                        continue
                    dur = _int(el.findtext('duration'))
                    is_chord = el.find('chord') is not None
                    start = last_start if is_chord else pos
                    ties = {t.get('type') for t in el.findall('tie')}
                    tied_on = 'stop' in ties and 'start' not in ties
                    if el.find('rest') is None and not tied_on:
                        notes.append((Fraction(start, divisions), _pitch(el)))
                    if not is_chord:
                        last_start = pos
                        pos += dur
                elif tag == 'backup':
                    pos -= _int(el.findtext('duration'))
                elif tag == 'forward':
                    pos += _int(el.findtext('duration'))
                elif tag == 'direction':
                    for w in el.iter('words'):
                        if (w.text or '').strip() == PHRASE_MARK:
                            part.phrase_marks.append((idx, Fraction(pos, divisions)))
                    for r in el.iter('rehearsal'):
                        text = (r.text or '').strip()
                        if text and text not in bar.rehearsal:
                            bar.rehearsal.append(text)
                    for w in el.iter('words'):
                        if (w.text or '').strip().lower() == 'fine':
                            bar.jumps.setdefault('fine', 'yes')
                elif tag == 'barline':
                    rep = el.find('repeat')
                    if rep is not None:
                        if rep.get('direction') == 'forward':
                            bar.repeat_forward = True
                        elif rep.get('direction') == 'backward':
                            bar.repeat_backward = max(bar.repeat_backward, _int(rep.get('times'), 2) or 2)
                    end = el.find('ending')
                    if end is not None:
                        if end.get('type') == 'start':
                            bar.ending_start = [_int(x) for x in (end.get('number') or '').replace(' ', '').split(',')
                                                if x.isdigit()]
                        elif end.get('type') in ('stop', 'discontinue'):
                            bar.ending_stop = True
                longest = max(longest, pos)
                # <sound> can sit inside a direction or directly in the bar
                if tag in ('sound', 'direction'):
                    sounds = [el] if tag == 'sound' else el.findall('sound')
                    for s in sounds:
                        for k in JUMP_KEYS:
                            if s.get(k) is not None:
                                bar.jumps[k] = s.get(k)
            part.notes.append(sorted(notes, key=lambda n: (n[0], n[1] or 0)))
            lengths[idx] = max(lengths[idx], Fraction(longest, divisions))
            if xp is xml_parts[0]:
                bar.time = time
        parts.append(part)

    for idx, bar in enumerate(bars):
        if bar is None:
            raise ScoreImportError("The parts in the MusicXML file have different numbers of bars.")
        bar.quarters = lengths[idx] or _time_quarters(bar.time)
    return Score(bars=bars, parts=parts)


def _time_quarters(time):
    try:
        beats, beat_type = time.split('/')
        return Fraction(_int(beats, 4) * 4, _int(beat_type, 4))
    except ValueError:
        return Fraction(4)
