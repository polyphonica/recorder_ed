/*
 * Aural training: live pitch from the microphone.
 * Audio is analysed in the browser only - nothing is recorded or uploaded.
 * Uses pitchy (McLeod pitch method). Exposes window.AuralPitch.
 */
(function () {
    'use strict';

    const PITCHY_URL = 'https://cdn.jsdelivr.net/npm/pitchy@4.1.0/+esm';
    const MIN_CLARITY = 0.9;
    const MIN_HZ = 70;     // below a low male voice
    const MAX_HZ = 1100;   // above a child's top notes
    const MIN_LEVEL = 0.01;  // RMS below this is treated as silence

    let stream = null;
    let audioCtx = null;
    let rafId = null;

    // Mic access needs a secure page (HTTPS or localhost).
    function isSupported() {
        return !!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    }

    function isRunning() {
        return stream !== null;
    }

    /*
     * Ask for the mic and start calling onFrame({midi, clarity, time}) about
     * 60 times a second. midi is null when there's no clear pitch.
     * Throws if permission is refused.
     */
    async function start(onFrame) {
        stop();
        const { PitchDetector } = await import(PITCHY_URL);
        stream = await navigator.mediaDevices.getUserMedia({
            audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
        });
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        if (audioCtx.state === 'suspended') await audioCtx.resume();
        const source = audioCtx.createMediaStreamSource(stream);
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 2048;
        source.connect(analyser);

        const detector = PitchDetector.forFloat32Array(analyser.fftSize);
        const input = new Float32Array(detector.inputLength);
        const toMidi = window.AuralCore.frequencyToMidi;

        const tick = () => {
            analyser.getFloatTimeDomainData(input);
            let sum = 0;
            for (let i = 0; i < input.length; i++) sum += input[i] * input[i];
            const level = Math.sqrt(sum / input.length);

            let midi = null;
            let clarity = 0;
            if (level >= MIN_LEVEL) {
                const [hz, c] = detector.findPitch(input, audioCtx.sampleRate);
                clarity = c;
                if (c >= MIN_CLARITY && hz >= MIN_HZ && hz <= MAX_HZ) midi = toMidi(hz);
            }
            onFrame({ midi, clarity, level, time: performance.now() });
            rafId = requestAnimationFrame(tick);
        };
        tick();
    }

    function stop() {
        if (rafId) cancelAnimationFrame(rafId);
        rafId = null;
        if (stream) stream.getTracks().forEach(t => t.stop());
        stream = null;
        if (audioCtx) audioCtx.close();
        audioCtx = null;
    }

    window.addEventListener('pagehide', stop);
    window.AuralPitch = { isSupported, isRunning, start, stop };
})();
