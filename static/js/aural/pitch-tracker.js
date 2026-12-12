/*
 * Aural training: live pitch from the microphone.
 * Audio is analysed in the browser only - nothing is recorded or uploaded.
 * Uses pitchy (McLeod pitch method). Exposes window.AuralPitch.
 *
 * The browser can quietly stop the mic (after the tab sits in the background,
 * the screen locks, headphones change or another app takes the sound): its
 * light stays on but only silence comes through, and its audio clock stops. wake() checks the mic and
 * restarts it - call it from a tap, so the browser lets the sound start - and
 * onStopped() hears about it when the page notices on its own.
 */
(function () {
    'use strict';

    const PITCHY_URL = 'https://cdn.jsdelivr.net/npm/pitchy@4.1.0/+esm';
    const MIN_CLARITY = 0.9;
    const MIN_HZ = 70;     // below a low male voice
    const MAX_HZ = 1100;   // above a child's top notes
    const MIN_LEVEL = 0.01;  // RMS below this is treated as silence
    const STALL_MS = 1500;   // the mic's audio clock not moving for this long means it has stopped
    const RESUME_WAIT_MS = 1000;
    const SETTLE_MS = 300;

    let stream = null;
    let audioCtx = null;
    let rafId = null;
    let frameHandler = null;
    let range = { minHz: MIN_HZ, maxHz: MAX_HZ };
    let stalledSince = null;
    let stalled = false;
    let lastClock = null;
    let stoppedHandler = null;
    let stoppedReported = false;

    const wait = (ms) => new Promise(r => setTimeout(r, ms));

    // Mic access needs a secure page (HTTPS or localhost).
    function isSupported() {
        return !!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    }

    function isRunning() {
        return stream !== null;
    }

    // A muted track (the system or another app has taken the mic) gives only silence.
    function trackLive() {
        return !!stream && stream.getAudioTracks().some(t => t.readyState === 'live' && !t.muted);
    }

    // Is sound really coming in from the mic?
    function healthy() {
        return trackLive() && !!audioCtx && audioCtx.state === 'running' && !stalled;
    }

    function reportStopped() {
        if (stoppedReported || !stream) return;
        stoppedReported = true;
        if (stoppedHandler) stoppedHandler();
    }

    /*
     * Ask for the mic and start calling onFrame({midi, clarity, time}) about
     * 60 times a second. midi is null when there's no clear pitch.
     * Throws if permission is refused.
     * options.minHz / maxHz widen the pitch range, e.g. for instruments
     * (Melodies: Play mode); the default suits voices.
     */
    async function start(onFrame, options) {
        stop();
        frameHandler = onFrame;
        if (options) range = { minHz: options.minHz || MIN_HZ, maxHz: options.maxHz || MAX_HZ };
        const { PitchDetector } = await import(PITCHY_URL);
        stream = await navigator.mediaDevices.getUserMedia({
            audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
        });
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        audioCtx = ctx;
        // A browser that won't start the sound leaves resume() waiting for ever.
        if (ctx.state === 'suspended') await Promise.race([ctx.resume().catch(() => {}), wait(RESUME_WAIT_MS)]);
        ctx.addEventListener('statechange', () => {
            if (ctx === audioCtx && ctx.state !== 'running') reportStopped();
        });
        stream.getAudioTracks().forEach(t => {
            t.addEventListener('ended', reportStopped);
            t.addEventListener('mute', reportStopped);
        });
        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 2048;
        source.connect(analyser);

        const detector = PitchDetector.forFloat32Array(analyser.fftSize);
        const input = new Float32Array(detector.inputLength);
        const toMidi = window.AuralCore.frequencyToMidi;
        stalledSince = null;
        stalled = false;
        lastClock = null;
        stoppedReported = false;

        const tick = () => {
            analyser.getFloatTimeDomainData(input);
            let sum = 0;
            for (let i = 0; i < input.length; i++) sum += input[i] * input[i];
            const level = Math.sqrt(sum / input.length);

            // A stopped mic's audio clock stands still (a quiet room doesn't: silence still ticks).
            const now = performance.now();
            if (ctx.currentTime === lastClock) {
                if (stalledSince === null) stalledSince = now;
                else if (!stalled && now - stalledSince > STALL_MS) stalled = true;
            } else {
                stalledSince = null;
                stalled = false;
                if (ctx.state === 'running' && trackLive()) stoppedReported = false;
            }
            lastClock = ctx.currentTime;
            if (stalled || !trackLive() || ctx.state !== 'running') reportStopped();

            let midi = null;
            let clarity = 0;
            if (level >= MIN_LEVEL) {
                const [hz, c] = detector.findPitch(input, ctx.sampleRate);
                clarity = c;
                if (c >= MIN_CLARITY && hz >= range.minHz && hz <= range.maxHz) midi = toMidi(hz);
            }
            onFrame({ midi, clarity, level, time: now });
            rafId = requestAnimationFrame(tick);
        };
        tick();
    }

    /*
     * Make sure the mic is really listening; restart it if not. Call from a
     * tap. Resolves true when sound is coming in. Does nothing (false) if the
     * mic was never started.
     */
    async function wake() {
        if (!stream || !frameHandler) return false;
        if (healthy()) return true;
        if (trackLive() && audioCtx && audioCtx.state !== 'closed' && audioCtx.state !== 'running') {
            await Promise.race([audioCtx.resume().catch(() => {}), wait(RESUME_WAIT_MS)]);
            await wait(SETTLE_MS);
            if (healthy()) return true;
        }
        // Stuck: start again with a fresh mic and sound context.
        try {
            await start(frameHandler);
        } catch (e) {
            console.error(e);
            return false;
        }
        await wait(SETTLE_MS);
        return healthy();
    }

    // Call `fn` when the mic stops on its own (once each time it stops).
    function onStopped(fn) {
        stoppedHandler = fn;
    }

    // Change the pitch range while the mic is on (Sing / Play switch).
    function setRange(options) {
        range = { minHz: (options && options.minHz) || MIN_HZ, maxHz: (options && options.maxHz) || MAX_HZ };
    }

    function stop() {
        if (rafId) cancelAnimationFrame(rafId);
        rafId = null;
        if (stream) stream.getTracks().forEach(t => t.stop());
        stream = null;
        const ctx = audioCtx;
        audioCtx = null;
        if (ctx) ctx.close();
    }

    window.addEventListener('pagehide', stop);
    window.AuralPitch = { isSupported, isRunning, start, stop, wake, onStopped, setRange };
})();
