"""
Standard MIDI file reader: tempo map, time signatures, track names and
note-ons. Ported from the 2 December 2026 test scripts.

Times are kept in ticks; `Midi.seconds(quarters)` converts through the tempo
map. When several tempo events share a tick (Sibelius writes a rit. as many
small steps), the last one in track then file order wins.
"""
import struct
from bisect import bisect_right
from dataclasses import dataclass, field

from . import ScoreImportError

DEFAULT_TEMPO = 500000  # microseconds per quarter (120 bpm)


@dataclass
class Track:
    name: str
    notes: list = field(default_factory=list)  # (tick, pitch)


@dataclass
class Midi:
    ppq: int
    tracks: list
    tempos: list            # [(tick, us_per_quarter)], sorted, first at tick 0
    time_signatures: list   # [(tick, numerator, denominator)]
    last_tick: int

    def __post_init__(self):
        # Seconds at each tempo change, for fast lookups
        self._tempo_ticks = [t for t, _ in self.tempos]
        self._tempo_secs = []
        sec, prev_tick, prev_us = 0.0, 0, self.tempos[0][1]
        for t, us in self.tempos:
            sec += (t - prev_tick) * prev_us / self.ppq / 1e6
            self._tempo_secs.append(sec)
            prev_tick, prev_us = t, us

    @property
    def length_quarters(self):
        return self.last_tick / self.ppq

    def tick_to_seconds(self, tick):
        i = max(0, bisect_right(self._tempo_ticks, tick) - 1)
        t0, us = self.tempos[i]
        return self._tempo_secs[i] + (tick - t0) * us / self.ppq / 1e6

    def seconds(self, quarters):
        return self.tick_to_seconds(quarters * self.ppq)

    def bpm_at(self, quarters):
        i = max(0, bisect_right(self._tempo_ticks, quarters * self.ppq) - 1)
        return 60e6 / self.tempos[i][1]

    def track_named(self, name):
        """The track whose name matches a MusicXML part name, or None."""
        want = (name or '').strip().lower()
        if not want:
            return None
        for tr in self.tracks:
            if tr.name.strip().lower() == want:
                return tr
        for tr in self.tracks:
            if tr.name and (want in tr.name.lower() or tr.name.lower() in want):
                return tr
        return None


def _read_vlq(data, pos):
    val = 0
    while True:
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not b & 0x80:
            return val, pos


def parse(data):
    """Parse MIDI bytes. Raises ScoreImportError for files we can't read."""
    try:
        return _parse(data)
    except ScoreImportError:
        raise
    except (IndexError, struct.error, ValueError):
        raise ScoreImportError("The MIDI file couldn't be read. Please export it again from Sibelius.")


def _parse(data):
    if data[:4] != b'MThd':
        raise ScoreImportError("This isn't a MIDI file.")
    hlen = struct.unpack('>I', data[4:8])[0]
    _fmt, ntrk, div = struct.unpack('>HHH', data[8:14])
    if div & 0x8000:
        raise ScoreImportError("This MIDI file uses SMPTE timing, which isn't supported.")
    pos = 8 + hlen
    tracks, tempo_events, sigs, last_tick = [], [], [], 0
    for ti in range(ntrk):
        if data[pos:pos + 4] != b'MTrk':
            break
        tlen = struct.unpack('>I', data[pos + 4:pos + 8])[0]
        end = pos + 8 + tlen
        p, tick, status = pos + 8, 0, 0
        track = Track(name='')
        k = 0
        while p < end:
            dt, p = _read_vlq(data, p)
            tick += dt
            b = data[p]
            if b == 0xFF:
                mtype = data[p + 1]
                ln, p = _read_vlq(data, p + 2)
                payload = data[p:p + ln]
                p += ln
                if mtype == 0x51 and ln == 3:
                    tempo_events.append((tick, ti, k, int.from_bytes(payload, 'big')))
                elif mtype == 0x58 and ln >= 2:
                    sigs.append((tick, payload[0], 2 ** payload[1]))
                elif mtype == 0x03 and not track.name:
                    track.name = payload.decode('latin-1').strip()
            elif b in (0xF0, 0xF7):
                ln, p = _read_vlq(data, p + 1)
                p += ln
            else:
                if b & 0x80:
                    status = b
                    p += 1
                hi = status & 0xF0
                nbytes = 1 if hi in (0xC0, 0xD0) else 2
                args = data[p:p + nbytes]
                p += nbytes
                if hi == 0x90 and args[1] > 0:
                    track.notes.append((tick, args[0]))
            last_tick = max(last_tick, tick)
            k += 1
        tracks.append(track)
        pos = end

    tempo_events.sort()  # tick, then track, then file order
    tempos = []
    for t, _, _, us in tempo_events:
        if tempos and tempos[-1][0] == t:
            tempos[-1] = (t, us)
        else:
            tempos.append((t, us))
    if not tempos or tempos[0][0] > 0:
        tempos.insert(0, (0, DEFAULT_TEMPO))
    sigs.sort()
    return Midi(ppq=div, tracks=tracks, tempos=tempos, time_signatures=sigs, last_tick=last_tick)
