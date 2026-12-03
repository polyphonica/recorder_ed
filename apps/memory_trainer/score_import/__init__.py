"""
Reading a piece's Sibelius exports (MIDI + MusicXML) into the structure the
Memory Trainer plays from. Pure Python, no music library.

  midi.py      tempo map, time signatures, notes per track
  musicxml.py  written bars, repeats and jumps, rehearsal marks, "P" marks, notes
  order.py     unfolds repeats and jumps into playing order
  build.py     combines them, cross-checks, and returns the structure + report
"""


class ScoreImportError(Exception):
    """A problem that stops the import. The message is shown to the teacher."""
