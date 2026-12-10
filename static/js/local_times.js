/*
 * Show students their own local time next to a teacher's lesson time.
 *
 * Lesson times are the teacher's clock time (e.g. "2026-12-15T18:00" in
 * Europe/London). When the student's device is in a zone whose clock differs
 * at that moment, we show what the time is for them; otherwise nothing.
 *
 * Pages: <span class="js-local-time" data-tz="Europe/London"
 *              data-at="2026-12-15T18:00" hidden></span>
 *        becomes "(1:00 PM your time)" and is unhidden.
 * Scripts: window.LocalTimes.localLabel(at, tz) -> "1:00 PM", "Wed 2:00 AM" or null.
 */
(function () {
    'use strict';

    var formatters = {};

    function studentZone() {
        try {
            return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
        } catch (e) {
            return null;
        }
    }

    function formatterFor(tz) {
        if (!formatters[tz]) {
            formatters[tz] = new Intl.DateTimeFormat('en-US', {
                timeZone: tz, hourCycle: 'h23',
                year: 'numeric', month: 'numeric', day: 'numeric',
                hour: 'numeric', minute: 'numeric'
            });
        }
        return formatters[tz];
    }

    // How far the clock in tz is ahead of UTC at the instant ms, in ms
    function offsetMs(tz, ms) {
        var p = {};
        formatterFor(tz).formatToParts(new Date(ms)).forEach(function (part) {
            p[part.type] = part.value;
        });
        var asUtc = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour % 24, +p.minute);
        return asUtc - Math.floor(ms / 60000) * 60000;
    }

    // "YYYY-MM-DDTHH:MM[:SS]" on the clock in tz -> the instant, in ms
    function wallToInstant(at, tz) {
        var halves = String(at).split('T');
        var d = halves[0].split('-').map(Number);
        var t = (halves[1] || '00:00').split(':').map(Number);
        var guess = Date.UTC(d[0], d[1] - 1, d[2], t[0], t[1]);
        var instant = guess - offsetMs(tz, guess);
        return guess - offsetMs(tz, instant);  // second pass settles DST changes
    }

    // The student's clock time for a teacher time, or null if it's the same
    function localLabel(at, tz) {
        var mine = studentZone();
        if (!mine || !tz || !at) return null;
        try {
            var instant = wallToInstant(at, tz);
            if (offsetMs(tz, instant) === offsetMs(mine, instant)) return null;
            var date = new Date(instant);
            var time = date.toLocaleTimeString('en-US', {
                timeZone: mine, hour: 'numeric', minute: '2-digit'
            });
            var localDay = date.toLocaleDateString('en-CA', { timeZone: mine });  // YYYY-MM-DD
            if (localDay !== String(at).split('T')[0]) {
                time = date.toLocaleDateString('en-US', { timeZone: mine, weekday: 'short' }) + ' ' + time;
            }
            return time;
        } catch (e) {
            return null;  // unknown zone or no Intl time zone support: show nothing
        }
    }

    // Whether the student's clock ever differs from tz (checked now and in six months, for DST)
    function zoneDiffers(tz) {
        var mine = studentZone();
        if (!mine || !tz) return false;
        try {
            var now = Date.now(), later = now + 182 * 24 * 3600 * 1000;
            return offsetMs(tz, now) !== offsetMs(mine, now) ||
                   offsetMs(tz, later) !== offsetMs(mine, later);
        } catch (e) {
            return false;
        }
    }

    function fillHints(root) {
        (root || document).querySelectorAll('.js-local-time').forEach(function (el) {
            var label = localLabel(el.dataset.at, el.dataset.tz);
            if (label) {
                el.textContent = '(' + label + ' your time)';
                el.hidden = false;
            }
        });
    }

    window.LocalTimes = {
        studentZone: studentZone,
        localLabel: localLabel,
        zoneDiffers: zoneDiffers,
        fillHints: fillHints
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () { fillHints(); });
    } else {
        fillHints();
    }
})();
