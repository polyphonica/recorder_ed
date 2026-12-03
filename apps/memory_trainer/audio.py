"""
Audio checks for Memory Trainer parts. Conversion and probing reuse the
practice-clip helpers (mono AAC 96 kbps .m4a, chosen in milestone 1).
"""
import array
import subprocess
import sys

from apps.practice.audio import AudioError, convert_to_m4a, probe  # noqa: F401

ANALYSIS_RATE = 8000
WINDOW = 80            # 10 ms at 8 kHz
DECODE_TIMEOUT = 120


def _envelope(path):
    """Peak level per 10 ms window."""
    try:
        result = subprocess.run(
            ['ffmpeg', '-v', 'error', '-i', path, '-ac', '1', '-ar', str(ANALYSIS_RATE),
             '-f', 's16le', '-'],
            capture_output=True, timeout=DECODE_TIMEOUT, check=False,
        )
    except subprocess.TimeoutExpired:
        raise AudioError("The click part took too long to analyse.")
    if result.returncode != 0:
        raise AudioError("The click part couldn't be analysed.")
    raw = result.stdout
    samples = array.array('h')
    samples.frombytes(raw[: len(raw) // 2 * 2])
    if sys.byteorder == 'big':
        samples.byteswap()
    peaks = []
    for i in range(0, len(samples), WINDOW):
        chunk = samples[i:i + WINDOW]
        peaks.append(max(max(chunk), -min(chunk)) if chunk else 0)
    return peaks


def onsets(path, threshold=0.2, min_gap=0.08):
    """Times (seconds) of the attacks in a click part.

    The same detector as the 2 December 2026 tests: an attack is a window
    louder than `threshold` x the peak, after the level has dropped back.
    """
    env = _envelope(path)
    peak = max(env, default=0)
    if peak == 0:
        return []
    hi, lo = peak * threshold, peak * threshold * 0.4
    found, armed, last = [], True, -1.0
    for i, v in enumerate(env):
        t = i * WINDOW / ANALYSIS_RATE
        if armed and v >= hi and t - last >= min_gap:
            found.append(t)
            last = t
            armed = False
        elif not armed and v < lo:
            armed = True
    return found
