"""
Unfolds a score's repeats and jumps into playing order.

Handles repeat barlines (with "times"), 1st/2nd-time endings, D.S. / D.C.,
To Coda and Fine. As Sibelius does, repeats are not taken again after a D.S.
or D.C. (verified on 2 December 2026; D.C. al Fine still to be confirmed).
"""
from . import ScoreImportError

MAX_PLAYED_BARS = 5000


def play_order(bars, repeats_after_jump=False):
    """Return the written bar indexes in the order they are played."""
    segnos = {b.jumps['segno']: b.index for b in bars if 'segno' in b.jumps}
    codas = {b.jumps['coda']: b.index for b in bars if 'coda' in b.jumps and b.index != 0}
    first_segno = min(segnos.values()) if segnos else None
    first_coda = min(codas.values()) if codas else None

    order = []
    i, jumped = 0, False
    start, pass_no, taken, active = 0, 1, {}, None
    while i < len(bars):
        if len(order) > MAX_PLAYED_BARS:
            raise ScoreImportError("The repeats and jumps in the score never reach the end. "
                                   "Please check the repeat barlines and D.S./D.C. marks.")
        b = bars[i]
        if b.repeat_forward and start != i:
            start, pass_no = i, 1
        if b.ending_start:
            active = b.ending_start
        skip = active is not None and pass_no not in active
        if not skip:
            order.append(i)
        if b.ending_stop:
            active = None
        if skip:
            i += 1
            continue

        j = b.jumps
        if jumped and 'fine' in j:
            break
        if jumped and 'tocoda' in j and codas:
            i = codas.get(j['tocoda'], first_coda)
            continue
        if b.repeat_backward and (repeats_after_jump or not jumped):
            done = taken.get(i, 1)
            if done < b.repeat_backward:
                taken[i] = done + 1
                pass_no += 1
                i = start
                continue
            taken[i] = 1
        if not jumped and 'dalsegno' in j and segnos:
            target = segnos.get(j['dalsegno'], first_segno)
            jumped, i, start, pass_no, taken = True, target, target, 1, {}
            continue
        if not jumped and 'dacapo' in j:
            jumped, i, start, pass_no, taken = True, 0, 0, 1, {}
            continue
        i += 1
    return order
