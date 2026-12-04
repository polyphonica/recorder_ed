/*
 * Memory Trainer player.
 *
 * Plays a piece from separate part files with Web Audio and carries out a
 * run plan from the server (apps/memory_trainer/runplan.py): which stretch
 * plays, where the pupil's part is silenced, the count-in and the metronome.
 * All parts start together on the audio clock and every gain change is
 * scheduled ahead on it, so parts can't drift and gaps are sample-exact.
 *
 * MemoriserEngine: the audio. memoriserPlayer(config): an Alpine component
 * around it with the on-screen display (landmark, "Your turn", countdown).
 *
 * Times in a plan are score times (the MIDI timeline). Audio file time =
 * score time + plan.audio_offset + this device's decoder delay, measured
 * from the click part against structure.click_first_onset (milestone 1:
 * 0 ms for AAC on every browser tested; kept as a safety net).
 */
(function () {
    'use strict';

    const FADE = 0.015;          // 15 ms gain ramps at every gap edge
    const LOOKAHEAD = 0.15;      // seconds between pressing play and the first sound
    const MAX_DEVICE_DELAY = 0.08;
    const MIN_DEVICE_DELAY = 0.012;   // the detector works in 10 ms windows: less is noise

    function decode(ctx, data) {
        // The callback form: older Safari has no promise form
        return new Promise((resolve, reject) => ctx.decodeAudioData(data, resolve, reject));
    }

    /* First attack near `expected`, measured like the server does
       (apps/memory_trainer/audio.py): 10 ms windows, 20% of the peak. */
    function findOnset(buffer, expected) {
        const data = buffer.getChannelData(0);
        const rate = buffer.sampleRate;
        const win = Math.round(rate * 0.01);
        let peak = 0;
        for (let i = 0; i < data.length; i += 1) {
            const v = Math.abs(data[i]);
            if (v > peak) peak = v;
        }
        if (!peak) return null;
        const from = Math.max(0, Math.floor((expected - 0.1) * rate / win) * win);
        const to = Math.min(data.length, Math.ceil((expected + 0.1) * rate));
        for (let w = from; w < to; w += win) {
            let max = 0;
            for (let i = w; i < Math.min(w + win, data.length); i += 1) {
                const v = Math.abs(data[i]);
                if (v > max) max = v;
            }
            if (max >= peak * 0.2) return w / rate;
        }
        return null;
    }

    /* Merge [from, to] intervals and clip them to [lo, hi]. */
    function merge(intervals, lo, hi) {
        const sorted = intervals
            .map(([a, b]) => [Math.max(a, lo), Math.min(b, hi)])
            .filter(([a, b]) => b > a)
            .sort((x, y) => x[0] - y[0]);
        const out = [];
        for (const iv of sorted) {
            const last = out[out.length - 1];
            if (last && iv[0] <= last[1] + 1e-6) last[1] = Math.max(last[1], iv[1]);
            else out.push(iv.slice());
        }
        return out;
    }

    class MemoriserEngine {
        /* parts: [{name, role: 'pupil'|'accompaniment'|'click', url}] */
        constructor(parts, clickFirstOnset) {
            this.parts = parts.map(p => ({ ...p, buffer: null, userGain: null, on: true }));
            this.clickFirstOnset = clickFirstOnset;
            this.ctx = null;
            this.deviceDelay = 0;
            this.ready = null;
            this.nodes = [];
            this.run = null;   // {plan, t0, startScore}
        }

        /* Call straight from a click, before any await: browsers (Safari
           most strictly) only let audio start inside the user's gesture. */
        unlock() {
            if (!this.ctx) {
                // iPhone: play even with the silent switch on
                if (navigator.audioSession) {
                    try { navigator.audioSession.type = 'playback'; } catch (e) { /* not supported */ }
                }
                const Ctx = window.AudioContext || window.webkitAudioContext;
                this.ctx = new Ctx();
                this.master = this.ctx.createGain();
                this.master.connect(this.ctx.destination);
            }
            if (this.ctx.state === 'suspended') this.ctx.resume();
        }

        prepare() {
            if (!this.ready) {
                this.ready = this._prepare().catch(err => { this.ready = null; throw err; });
            }
            return this.ready;
        }

        async _prepare() {
            this.unlock();
            // Decode in parallel: Safari on an Intel Mac takes ~1.3 s a part
            await Promise.all(this.parts.map(async part => {
                const res = await fetch(part.url, { credentials: 'same-origin' });
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                part.buffer = await decode(this.ctx, await res.arrayBuffer());
                part.userGain = this.ctx.createGain();
                part.userGain.connect(this.master);
            }));
            const click = this.parts.find(p => p.role === 'click');
            if (click && typeof this.clickFirstOnset === 'number') {
                const found = findOnset(click.buffer, this.clickFirstOnset);
                const delay = found === null ? 0 : found - this.clickFirstOnset;
                if (Math.abs(delay) >= MIN_DEVICE_DELAY && Math.abs(delay) <= MAX_DEVICE_DELAY) {
                    this.deviceDelay = delay;
                }
            }
        }

        setPartOn(index, on) {
            const part = this.parts[index];
            part.on = on;
            if (part.userGain) part.userGain.gain.setTargetAtTime(on ? 1 : 0, this.ctx.currentTime, 0.01);
        }

        /* When each role is heard, as merged [from, to] score-time intervals. */
        static audibleIntervals(plan, role) {
            const lo = plan.play_from;
            const hi = plan.play_to;
            const gaps = plan.gaps.map(g => [g.from, g.to]);
            const countIn = plan.count_in && !plan.count_in.synthetic ? [[plan.count_in.from, plan.count_in.to]] : [];
            const afterCountIn = countIn.length ? countIn[0][1] : lo;
            if (role === 'click') {
                if (plan.metronome === 'off') return merge(countIn, lo, hi);
                if (plan.metronome === 'gaps') return merge(countIn.concat(gaps), lo, hi);
                return [[lo, hi]];
            }
            if (role === 'pupil') {
                // Heard everywhere except the count-in and the gaps
                const silent = merge(countIn.concat(gaps), lo, hi);
                const out = [];
                let at = lo;
                for (const [a, b] of silent) {
                    if (a > at) out.push([at, a]);
                    at = Math.max(at, b);
                }
                if (at < hi) out.push([at, hi]);
                return out;
            }
            return merge([[afterCountIn, hi]], lo, hi);   // accompaniment: always, after any count-in
        }

        /* Gain automation from intervals: ramps finish exactly on each edge,
           so a gap's first note is silent and the rejoining note is full. */
        static schedule(param, intervals, lo, hi, at) {
            const onAt = t => intervals.some(([a, b]) => t >= a - 1e-6 && t < b - 1e-6);
            param.setValueAtTime(onAt(lo) ? 1 : 0, at(lo));
            for (const [a, b] of intervals) {
                if (a > lo + 1e-6) {
                    param.setValueAtTime(0, Math.max(at(lo), at(a) - FADE));
                    param.linearRampToValueAtTime(1, at(a));
                }
                if (b < hi - 1e-6) {
                    param.setValueAtTime(1, Math.max(at(lo), at(b) - FADE));
                    param.linearRampToValueAtTime(0, at(b));
                }
            }
        }

        async play(plan) {
            await this.prepare();
            this.stop();
            if (this.ctx.state !== 'running') {
                throw new Error('Audio is blocked by the browser. Press Play again.');
            }
            const ctx = this.ctx;
            const synthetic = plan.count_in && plan.count_in.synthetic;
            const startScore = synthetic ? plan.count_in.from : plan.play_from;
            const t0 = ctx.currentTime + LOOKAHEAD;
            const at = s => t0 + (s - startScore);
            const shift = plan.audio_offset + this.deviceDelay;

            this.master.gain.cancelScheduledValues(0);
            this.master.gain.setValueAtTime(1, t0);
            this.master.gain.setValueAtTime(1, at(plan.play_to) - FADE);
            this.master.gain.linearRampToValueAtTime(0, at(plan.play_to));

            for (const part of this.parts) {
                const src = ctx.createBufferSource();
                src.buffer = part.buffer;
                const gain = ctx.createGain();
                src.connect(gain);
                gain.connect(part.userGain);
                MemoriserEngine.schedule(gain.gain, MemoriserEngine.audibleIntervals(plan, part.role),
                                         plan.play_from, plan.play_to, at);
                // Start every part at the same instant and offset
                let offset = plan.play_from + shift;
                let when = at(plan.play_from);
                if (offset < 0) { when -= offset; offset = 0; }
                src.start(when, offset);
                src.stop(at(plan.play_to) + 0.05);
                this.nodes.push(src, gain);
            }
            if (synthetic) {
                plan.count_in.beats.forEach((beat, i) => this._blip(at(beat), i === 0));
            }
            this.run = { plan, t0, startScore };
        }

        _blip(when, accent) {
            const osc = this.ctx.createOscillator();
            const env = this.ctx.createGain();
            osc.frequency.value = accent ? 1760 : 1320;
            env.gain.setValueAtTime(0, when);
            env.gain.linearRampToValueAtTime(0.5, when + 0.002);
            env.gain.exponentialRampToValueAtTime(0.001, when + 0.06);
            osc.connect(env);
            env.connect(this.master);
            osc.start(when);
            osc.stop(when + 0.08);
            this.nodes.push(osc, env);
        }

        /* Score time now playing, or null when stopped. */
        now() {
            if (!this.run) return null;
            return this.run.startScore + (this.ctx.currentTime - this.run.t0);
        }

        stop() {
            for (const node of this.nodes) {
                try { if (node.stop) node.stop(); } catch (e) { /* not started */ }
                try { node.disconnect(); } catch (e) { /* already */ }
            }
            this.nodes = [];
            this.run = null;
        }
    }

    window.MemoriserEngine = MemoriserEngine;

    function csrfToken() {
        const input = document.querySelector('[name=csrfmiddlewaretoken]');
        if (input) return input.value;
        const match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function post(url, data) {
        return fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'X-CSRFToken': csrfToken() },
            body: new URLSearchParams(data || {}),
        });
    }

    /*
     * Alpine component. config: {parts, clickFirstOnset, duration} and either
     *   planUrl   (teacher preview: GET, nothing logged), or
     *   startUrl  (pupil: POST, logs a run and returns its plan with run_id
     *              and rate_url) plus metronomeUrl to save the metronome.
     * Used on the teacher's check page and the pupil's player.
     */
    window.memoriserPlayer = function (config) {
        const engine = new MemoriserEngine(config.parts, config.clickFirstOnset);
        let frame = null;
        let wakeLock = null;

        return {
            parts: config.parts.map(p => ({ name: p.name, role: p.role, on: true })),
            loading: false,
            error: '',
            plan: null,
            playing: null,        // what is playing: 'stage' or a "Play from here" key
            stage: config.defaultStage || 1,
            start: '',
            metronome: config.metronome || 'throughout',
            // the last logged run, once it has ended or been stopped (pupil)
            lastRun: null,
            rated: '',
            // after a rating (pupil): where the next run starts now, and any stage suggestion
            spanGrew: null,
            suggestion: null,
            answerUrl: config.answerUrl || '',
            showBars: true,
            lead: 0,
            // display
            now: 0,
            landmark: '',
            inGap: false,
            barsLeft: 0,
            countBeat: 0,
            bar: null,

            async prepare() {
                this.error = '';
                this.loading = true;
                try {
                    await engine.prepare();
                } catch (e) {
                    this.error = "The audio couldn't be loaded. Reload the page and try again.";
                    throw e;
                } finally {
                    this.loading = false;
                }
            },

            togglePart(i) {
                engine.setPartOn(i, this.parts[i].on);
            },

            async playStage() {
                engine.unlock();
                const key = 'stage';
                if (this.playing === key) this._endRun(false);
                this.playing = key;
                this.error = '';
                this.lastRun = null;
                this.rated = '';
                this.spanGrew = null;
                this.suggestion = null;
                let request;
                if (config.startUrl) {
                    // The plan uses the saved metronome setting
                    request = Promise.resolve(this._metronomeSave).then(() => post(config.startUrl));
                } else {
                    const params = new URLSearchParams({ stage: this.stage, metronome: this.metronome });
                    if (this.start) params.set('start', this.start);
                    request = fetch(`${config.planUrl}?${params}`, { credentials: 'same-origin' });
                }
                try {
                    const [res] = await Promise.all([request, this.prepare()]);
                    const plan = await res.json();
                    if (!res.ok) throw new Error(plan.error || 'plan');
                    if (this.playing !== key) return;
                    await this._play(plan, key);
                } catch (e) {
                    if (!this.error) this.error = e.message && e.message !== 'plan' ? e.message : "Couldn't make a run.";
                    this._stopped();
                }
            },

            /* "Play from here": all parts, no gaps, from a score time. */
            async listen(key, time) {
                engine.unlock();
                this.playing = key;
                this.error = '';
                const from = Math.max(0, time - this.lead);
                const plan = {
                    play_from: from, play_to: config.duration, start: from, end: config.duration,
                    gaps: [], count_in: null, lead_in: null, metronome: 'throughout',
                    audio_offset: config.audioOffset || 0, landmarks: config.landmarks || [],
                    bars: config.bars || [], share: 0, listen: true,
                };
                try {
                    await this.prepare();
                    if (this.playing !== key) return;
                    await this._play(plan, key);
                } catch (e) {
                    if (!this.error) this.error = e.message || "The audio couldn't be played.";
                    this._stopped();
                }
            },

            async _play(plan, key) {
                await engine.play(plan);
                this.plan = plan;
                this.playing = key;
                this._wake(true);
                cancelAnimationFrame(frame);
                const tick = () => {
                    const t = engine.now();
                    if (t === null || t >= plan.play_to) {
                        this._endRun(true);
                        engine.stop();
                        this._stopped();
                        return;
                    }
                    this._show(t);
                    frame = requestAnimationFrame(tick);
                };
                frame = requestAnimationFrame(tick);
            },

            _show(t) {
                const plan = this.plan;
                this.now = t;
                let label = '';
                for (const [time, name] of plan.landmarks) {
                    if (time <= t + 0.02) label = name; else break;
                }
                this.landmark = label || 'Beginning';
                const gap = plan.gaps.find(g => t >= g.from && t < g.to);
                this.inGap = !!gap;
                this.barsLeft = gap ? 1 + gap.bar_starts.filter(s => s > t).length : 0;
                const ci = plan.count_in;
                if (ci && t >= ci.from - 0.05 && t < ci.to) {
                    this.countBeat = ci.beats.filter(b => b <= t + 0.02).length || 0;
                } else {
                    this.countBeat = 0;
                }
                if (plan.bars) {
                    let bar = null;
                    for (const b of plan.bars) {
                        if (b[0] <= t + 0.02) bar = b; else break;
                    }
                    this.bar = bar && t >= 0 ? { n: bar[1], written: bar[2] } : null;
                }
            },

            /* Where the playhead and the gaps sit on the strip, in percent. */
            pct(t) {
                if (!this.plan) return 0;
                const lo = this.plan.count_in && this.plan.count_in.synthetic ? this.plan.count_in.from : this.plan.play_from;
                return Math.max(0, Math.min(100, (t - lo) / (this.plan.play_to - lo) * 100));
            },

            stop() {
                if (this.playing === 'stage') this._endRun(false);
                engine.stop();
                this._stopped();
            },

            /* A logged run is over: offer the rating (R25). */
            _endRun(finished) {
                if (this.plan && this.plan.run_id && !this.plan.listen) {
                    this.lastRun = { id: this.plan.run_id, rateUrl: this.plan.rate_url, finished };
                }
            },

            async rate(rating) {
                if (!this.lastRun) return;
                try {
                    const res = await post(this.lastRun.rateUrl, { rating });
                    if (!res.ok) throw new Error('rate');
                    const data = await res.json();
                    this.spanGrew = data.span_grew || null;
                    this.suggestion = data.suggestion || null;
                    this.rated = rating;
                    if (this.onRated) this.onRated(rating);
                } catch (e) {
                    this.error = "Your rating couldn't be saved. Please try again.";
                }
            },

            saveMetronome() {
                if (!config.metronomeUrl) return;
                this._metronomeSave = post(config.metronomeUrl, { metronome: this.metronome })
                    .catch(() => { this.error = "The metronome setting couldn't be saved."; });
            },

            _stopped() {
                cancelAnimationFrame(frame);
                this.playing = null;
                this.inGap = false;
                this.countBeat = 0;
                this._wake(false);
            },

            async _wake(on) {
                // Keep phones awake mid-run (HTTPS only; fails quietly elsewhere)
                try {
                    if (on && !wakeLock && navigator.wakeLock) {
                        wakeLock = await navigator.wakeLock.request('screen');
                    } else if (!on && wakeLock) {
                        await wakeLock.release();
                        wakeLock = null;
                    }
                } catch (e) { wakeLock = null; }
            },
        };
    };
}());
