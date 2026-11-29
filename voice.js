// Modulo vocale e sonoro di J.A.R.V.I.S. 2.0:
// 1. Effetti sonori procedurali (Web Audio API, nessun file esterno)
// 2. Sintesi vocale neurale server-side (/api/tts) con analisi spettro/volume reale per la sfera 3D
// 3. Riconoscimento vocale di emergenza server-side (/api/transcribe) quando la Web Speech API
//    del browser fallisce con errore di rete ("network" / "service-not-allowed") o non esiste.

let sharedAudioCtx = null;
let activeSource = null;
let activeRaf = 0;
let activeAbort = null;
let neuralSpeaking = false;
let activeQueue = null;

function getAudioContext() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!sharedAudioCtx || sharedAudioCtx.state === 'closed') {
        sharedAudioCtx = new Ctx();
    }
    if (sharedAudioCtx.state === 'suspended') {
        sharedAudioCtx.resume().catch(() => {});
    }
    return sharedAudioCtx;
}

export function playSfx(kind = 'wake') {
    try {
        const ctx = getAudioContext();
        if (!ctx) return;
        const now = ctx.currentTime;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.connect(gain);
        gain.connect(ctx.destination);

        if (kind === 'wake') {
            osc.type = 'sine';
            osc.frequency.setValueAtTime(587.33, now);
            osc.frequency.exponentialRampToValueAtTime(880, now + 0.14);
            gain.gain.setValueAtTime(0.08, now);
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.28);
            osc.start(now);
            osc.stop(now + 0.29);
        } else if (kind === 'send') {
            osc.type = 'triangle';
            osc.frequency.setValueAtTime(440, now);
            osc.frequency.exponentialRampToValueAtTime(660, now + 0.1);
            gain.gain.setValueAtTime(0.05, now);
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.12);
            osc.start(now);
            osc.stop(now + 0.13);
        } else if (kind === 'receive') {
            osc.type = 'sine';
            osc.frequency.setValueAtTime(740, now);
            osc.frequency.exponentialRampToValueAtTime(987.77, now + 0.15);
            gain.gain.setValueAtTime(0.06, now);
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.18);
            osc.start(now);
            osc.stop(now + 0.19);
        } else if (kind === 'error') {
            osc.type = 'sawtooth';
            osc.frequency.setValueAtTime(220, now);
            osc.frequency.setValueAtTime(165, now + 0.12);
            gain.gain.setValueAtTime(0.06, now);
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.26);
            osc.start(now);
            osc.stop(now + 0.27);
        }
    } catch {
        // Ignora se l'audio è bloccato dall'autoplay policy
    }
}

export function isNeuralSpeaking() {
    return neuralSpeaking;
}

export function stopNeuralSpeech() {
    if (activeQueue) {
        const queue = activeQueue;
        activeQueue = null;
        queue.cancel();
    }
    if (activeAbort) {
        activeAbort.cancelled = true;
        activeAbort = null;
    }
    if (activeRaf) {
        cancelAnimationFrame(activeRaf);
        activeRaf = 0;
    }
    if (activeSource) {
        try {
            activeSource.onended = null;
            activeSource.stop();
        } catch {}
        activeSource = null;
    }
    neuralSpeaking = false;
}

export async function playNeuralSpeech(text, {
    speakJarvis,
    fallbackSpeak,
    onStart,
    onEnd,
    onLevel
} = {}) {
    stopNeuralSpeech();
    if (!speakJarvis || !text || !text.trim()) {
        if (fallbackSpeak) fallbackSpeak();
        return;
    }
    const token = { cancelled: false };
    activeAbort = token;
    const clipped = text.trim().slice(0, 440);

    try {
        const wavBuffer = await speakJarvis(clipped);
        if (token.cancelled) return;
        const ctx = getAudioContext();
        if (!ctx) {
            if (fallbackSpeak) fallbackSpeak();
            return;
        }
        const audioBuffer = await ctx.decodeAudioData(wavBuffer.slice(0));
        if (token.cancelled) return;

        const source = ctx.createBufferSource();
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        const timeData = new Uint8Array(analyser.fftSize);

        source.buffer = audioBuffer;
        source.connect(analyser);
        analyser.connect(ctx.destination);

        activeSource = source;
        neuralSpeaking = true;
        if (onStart) onStart();

        const updateMeter = () => {
            if (!neuralSpeaking || token.cancelled) return;
            analyser.getByteTimeDomainData(timeData);
            let sumSq = 0;
            for (let i = 0; i < timeData.length; i += 1) {
                const centered = (timeData[i] - 128) / 128;
                sumSq += centered * centered;
            }
            const rms = Math.sqrt(sumSq / timeData.length);
            const normalized = Math.min(1, rms * 3.8);
            if (onLevel) onLevel(normalized);
            activeRaf = requestAnimationFrame(updateMeter);
        };
        activeRaf = requestAnimationFrame(updateMeter);

        source.onended = () => {
            if (activeRaf) {
                cancelAnimationFrame(activeRaf);
                activeRaf = 0;
            }
            activeSource = null;
            neuralSpeaking = false;
            if (onLevel) onLevel(0);
            if (!token.cancelled && onEnd) onEnd();
        };

        source.start(0);
    } catch (error) {
        if (token.cancelled) return;
        console.warn('TTS neurale non disponibile, passo alla voce di sistema:', error.message);
        neuralSpeaking = false;
        if (onLevel) onLevel(0);
        if (fallbackSpeak) fallbackSpeak();
    }
}

// Coda di sintesi vocale a frasi. Ogni frase viene inviata a /api/tts appena è
// completa, mentre la precedente è già in riproduzione: la voce parte dopo la
// prima frase invece che dopo l'intera risposta. Se la sintesi neurale fallisce,
// il testo rimanente viene letto alla fine con la voce di sistema (fallbackSpeak).
export function createSpeechQueue({
    speakJarvis,
    fallbackSpeak,
    onStart,
    onEnd,
    onLevel
} = {}) {
    stopNeuralSpeech();
    const items = [];
    let cursor = 0;
    let playing = false;
    let finished = false;
    let cancelled = false;
    let started = false;
    let ended = false;
    let failed = false;
    const fallbackTexts = [];
    let currentSource = null;
    let raf = 0;

    function fetchAudio(text) {
        const ctx = getAudioContext();
        if (!ctx || !speakJarvis) return Promise.resolve(null);
        return Promise.resolve()
            .then(() => speakJarvis(text.slice(0, 440)))
            .then((wav) => ctx.decodeAudioData(wav.slice(0)))
            .catch((error) => {
                console.warn('TTS neurale non disponibile per una frase:', error && error.message);
                return null;
            });
    }

    function complete() {
        if (ended || cancelled) return;
        ended = true;
        neuralSpeaking = false;
        if (onLevel) onLevel(0);
        if (activeQueue === queue) activeQueue = null;
        if (fallbackTexts.length && fallbackSpeak) {
            fallbackSpeak(fallbackTexts.join(' '));
            return;
        }
        if (onEnd) onEnd();
    }

    async function pump() {
        if (playing || cancelled) return;
        if (cursor >= items.length) {
            if (finished) complete();
            return;
        }
        playing = true;
        const item = items[cursor];
        cursor += 1;
        const buffer = await item.ready;
        if (cancelled) return;
        const ctx = getAudioContext();
        if (failed || !buffer || !ctx) {
            // Dopo il primo errore il resto va alla voce di sistema per non mescolare voci.
            failed = true;
            fallbackTexts.push(item.text);
            playing = false;
            pump();
            return;
        }

        const source = ctx.createBufferSource();
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        const timeData = new Uint8Array(analyser.fftSize);
        source.buffer = buffer;
        source.connect(analyser);
        analyser.connect(ctx.destination);
        currentSource = source;
        neuralSpeaking = true;
        if (!started) {
            started = true;
            if (onStart) onStart();
        }

        const updateMeter = () => {
            if (cancelled || currentSource !== source) return;
            analyser.getByteTimeDomainData(timeData);
            let sumSq = 0;
            for (let i = 0; i < timeData.length; i += 1) {
                const centered = (timeData[i] - 128) / 128;
                sumSq += centered * centered;
            }
            if (onLevel) onLevel(Math.min(1, Math.sqrt(sumSq / timeData.length) * 3.8));
            raf = requestAnimationFrame(updateMeter);
        };
        raf = requestAnimationFrame(updateMeter);

        source.onended = () => {
            if (raf) {
                cancelAnimationFrame(raf);
                raf = 0;
            }
            if (currentSource === source) currentSource = null;
            playing = false;
            if (cancelled) return;
            pump();
        };
        source.start(0);
    }

    const queue = {
        push(text) {
            const clean = (text || '').trim();
            if (!clean || cancelled || finished) return;
            items.push({ text: clean, ready: fetchAudio(clean) });
            pump();
        },
        finish() {
            if (cancelled || finished) return;
            finished = true;
            pump();
        },
        cancel() {
            cancelled = true;
            if (raf) {
                cancelAnimationFrame(raf);
                raf = 0;
            }
            if (currentSource) {
                try {
                    currentSource.onended = null;
                    currentSource.stop();
                } catch {}
                currentSource = null;
            }
            neuralSpeaking = false;
            if (activeQueue === queue) activeQueue = null;
            if (onLevel) onLevel(0);
        },
        hasContent: () => items.length > 0
    };
    activeQueue = queue;
    return queue;
}

function downsampleTo16k(float32Input, inputSampleRate) {
    if (inputSampleRate === 16000) {
        const out = new Int16Array(float32Input.length);
        for (let i = 0; i < float32Input.length; i += 1) {
            const s = Math.max(-1, Math.min(1, float32Input[i]));
            out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }
        return out;
    }
    const ratio = inputSampleRate / 16000;
    const outLength = Math.floor(float32Input.length / ratio);
    const out = new Int16Array(outLength);
    for (let i = 0; i < outLength; i += 1) {
        const start = Math.floor(i * ratio);
        const end = Math.min(float32Input.length, Math.floor((i + 1) * ratio));
        let acc = 0;
        let count = 0;
        for (let j = start; j < end; j += 1) {
            acc += float32Input[j];
            count += 1;
        }
        const sample = count > 0 ? acc / count : float32Input[start] || 0;
        const clamped = Math.max(-1, Math.min(1, sample));
        out[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    }
    return out;
}

function encodeWav16kMono(int16Chunks) {
    let totalSamples = 0;
    for (const chunk of int16Chunks) totalSamples += chunk.length;
    const dataBytes = totalSamples * 2;
    const buffer = new ArrayBuffer(44 + dataBytes);
    const view = new DataView(buffer);

    const writeAscii = (offset, str) => {
        for (let i = 0; i < str.length; i += 1) {
            view.setUint8(offset + i, str.charCodeAt(i));
        }
    };

    writeAscii(0, 'RIFF');
    view.setUint32(4, 36 + dataBytes, true);
    writeAscii(8, 'WAVE');
    writeAscii(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, 16000, true);
    view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeAscii(36, 'data');
    view.setUint32(40, dataBytes, true);

    const target = new Int16Array(buffer, 44, totalSamples);
    let offset = 0;
    for (const chunk of int16Chunks) {
        target.set(chunk, offset);
        offset += chunk.length;
    }
    return buffer;
}

const ITALIAN_QUESTION_STARTERS = new Set([
    'chi', 'che', 'cosa', 'cos', 'come', 'quando', 'dove', 'perché', 'perche',
    'quale', 'quali', 'quanto', 'quanta', 'quanti', 'quante', 'quand', 'com', 'dov'
]);

const ITALIAN_QUESTION_PREFIXES = [
    'sai ', 'puoi ', 'potresti ', 'potrei ', 'riesci ', 'avresti ', 'hai ', 'avete ', 'siete ', 'sei ',
    'è ', 'e ', 'sono ', 'c\'è ', 'c è ', 'ci sono ', 'mi dici ', 'mi sai ', 'mi puoi ', 'mi spieghi ',
    'ti ricordi ', 'ricordi ', 'secondo te ', 'vero che ', 'non è che ', 'per caso ',
    'dimmi se ', 'controlla se ', 'vedi se ', 'sapresti ', 'saprei ', 'conosci ', 'riconosci ',
    'esiste ', 'esistono ', 'funziona ', 'stai ', 'sta ', 'stanno ', 'va ', 'vanno ', 'vuoi ',
    'volete ', 'vorresti ', 'devo ', 'dobbiamo ', 'posso ', 'possiamo ', 'andrò ', 'andiamo ',
    'faremo ', 'farai ', 'fa ', 'pensi che ', 'credi che ', 'sai chi '
];

const ITALIAN_QUESTION_CLAUSES = [
    ' dove ', ' quando ', ' come mai ', ' perché ', ' perche ', ' quanto ', ' quanta ',
    ' quanti ', ' quante ', ' quale ', ' quali ', ' a che ora ', ' che ore ', ' che giorno ',
    ' che tempo ', ' se puoi ', ' se riesci ', ' vero', ' giusto', ' o no', ' la mia voce',
    ' chi sono', ' chi sono io', ' chi ha cambiato la lingua', ' secondo te'
];

export function formatSpokenTranscript(rawText, dictionaryReplacements = {}) {
    if (!rawText || typeof rawText !== 'string') return '';
    let s = rawText.trim().replace(/\s+/g, ' ');
    if (!s) return '';

    if (dictionaryReplacements && typeof dictionaryReplacements === 'object') {
        const entries = Object.entries(dictionaryReplacements)
            .filter(([w, r]) => w && r)
            .sort((a, b) => b[0].length - a[0].length);
        for (const [wrong, right] of entries) {
            const escaped = wrong.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            const pattern = new RegExp(`(?<!\\w)${escaped}(?!\\w)`, 'gi');
            s = s.replace(pattern, right);
        }
    }

    s = s.charAt(0).toUpperCase() + s.slice(1);
    if (/[.!?…]$/.test(s)) return s;

    const lower = s.toLowerCase();
    const cleaned = lower.replace(/^(?:ehi\s+|hey\s+|ciao\s+|scusa\s+|senti\s+|allora\s+|ascolta\s+)?(?:jarvis[\s,:-]*)+/i, '').trim() || lower;
    const words = cleaned.match(/[\wÀ-ÿ']+/g) || [];
    if (!words.length) return s;

    const firstWord = words[0].replace(/^l'/i, '');
    let isQuestion = false;
    if (ITALIAN_QUESTION_STARTERS.has(firstWord)) {
        isQuestion = true;
    } else if (/^(?:che|cosa|chi|come|quando|dove|perch[eé]|qual[ei]?|quant[oaei])\b/i.test(cleaned)) {
        isQuestion = true;
    } else if (ITALIAN_QUESTION_PREFIXES.some((p) => cleaned.startsWith(p))) {
        isQuestion = true;
    } else if (ITALIAN_QUESTION_CLAUSES.some((c) => (` ${cleaned}`).includes(c))) {
        isQuestion = true;
    }

    if (isQuestion) return `${s}?`;
    if (words.length <= 6 && /^(?:che\s+bello|ottimo|perfetto|grande|bravissimo|bravo|fantastico|evvai|benissimo|buongiorno|buonasera|buonanotte|grazie\s+mille|forza\s+\w+|aiuto|ferma\s+tutto|stop)\b/i.test(cleaned)) {
        return `${s}!`;
    }
    return s;
}

export function createServerVoiceRecognizer({
    transcribeAudio,
    onTranscript,
    onError,
    onStart,
    onEnd,
    onLevel,
    onTranscribing
} = {}) {
    let stream = null;
    let processor = null;
    let sourceNode = null;
    let silenceGain = null;
    let running = false;
    let paused = false;
    let speaking = false;
    let speechStartedAt = 0;
    let lastVoiceAt = 0;
    let voiceFrameCount = 0;
    let peakRms = 0;
    let onsetStreak = 0;
    let resumeCooldownUntil = 0;
    let preRoll = [];
    let chunks = [];
    let busyTranscribing = false;

    const VOICE_RMS_THRESHOLD = 0.018;
    const VOICE_ONSET_STRONG_RMS = 0.028;
    const MIN_PEAK_RMS = 0.024;
    const MIN_VOICE_FRAMES = 3;
    const SILENCE_HOLD_MS = 950;
    const MAX_UTTERANCE_MS = 11500;
    const MIN_UTTERANCE_MS = 420;
    const POST_TTS_COOLDOWN_MS = 450;

    function resetUtteranceState() {
        speaking = false;
        speechStartedAt = 0;
        lastVoiceAt = 0;
        voiceFrameCount = 0;
        peakRms = 0;
        onsetStreak = 0;
        chunks = [];
    }

    async function flushUtterance() {
        if (!chunks.length || busyTranscribing) {
            resetUtteranceState();
            return;
        }
        const captured = chunks;
        const activeFrames = voiceFrameCount;
        const maxRms = peakRms;
        const activeSpanMs = Math.max(0, lastVoiceAt - speechStartedAt);
        const durationSec = Math.max(0.35, (Date.now() - speechStartedAt) / 1000);
        resetUtteranceState();

        // Scarta falsi inneschi (colpi sul tavolo, fruscii brevi o un singolo frame rumoroso)
        if (
            activeFrames < MIN_VOICE_FRAMES ||
            maxRms < MIN_PEAK_RMS ||
            durationSec * 1000 < MIN_UTTERANCE_MS ||
            activeSpanMs < 160
        ) {
            return;
        }

        busyTranscribing = true;
        if (onTranscribing) onTranscribing(true);
        try {
            const wavBuffer = encodeWav16kMono(captured);
            const result = await transcribeAudio(wavBuffer);
            if (paused) return;
            const text = typeof result === 'string' ? result : (result && typeof result.text === 'string' ? result.text : '');
            const voiceProfile = result && typeof result === 'object' ? (result.voiceProfile || null) : null;
            if (text && text.trim() && onTranscript) {
                onTranscript(text.trim(), durationSec, voiceProfile);
            }
        } catch (error) {
            console.warn('Errore trascrizione server:', error.message);
        } finally {
            busyTranscribing = false;
            if (onTranscribing) onTranscribing(false);
        }
    }

    async function start() {
        if (running) return;
        const ctx = getAudioContext();
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            if (onError) onError('audio-capture');
            return;
        }
        try {
            stream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true
                }
            });
        } catch (err) {
            const name = (err && err.name) || '';
            if (name === 'NotAllowedError' || name === 'PermissionDeniedError' || name === 'SecurityError') {
                if (onError) onError('not-allowed');
            } else {
                if (onError) onError('audio-capture');
            }
            return;
        }

        if (!ctx) {
            if (onError) onError('audio-capture');
            return;
        }
        if (ctx.state === 'suspended') {
            try { await ctx.resume(); } catch {}
        }

        sourceNode = ctx.createMediaStreamSource(stream);
        processor = ctx.createScriptProcessor(4096, 1, 1);
        silenceGain = ctx.createGain();
        silenceGain.gain.value = 0;

        processor.onaudioprocess = (event) => {
            const now = Date.now();
            if (!running || paused || busyTranscribing || now < resumeCooldownUntil) {
                if (onLevel) onLevel(0);
                return;
            }
            const input = event.inputBuffer.getChannelData(0);
            let sumSq = 0;
            for (let i = 0; i < input.length; i += 1) {
                sumSq += input[i] * input[i];
            }
            const rms = Math.sqrt(sumSq / input.length);
            if (onLevel) onLevel(Math.min(1, rms * 4.2));

            const pcm16 = downsampleTo16k(input, ctx.sampleRate);

            if (rms >= VOICE_RMS_THRESHOLD) {
                onsetStreak += 1;
                if (!speaking) {
                    if (onsetStreak >= 2 || rms >= VOICE_ONSET_STRONG_RMS) {
                        speaking = true;
                        speechStartedAt = now;
                        voiceFrameCount = onsetStreak;
                        peakRms = rms;
                        chunks = preRoll.slice(-3);
                        preRoll = [];
                    } else {
                        preRoll.push(pcm16);
                        if (preRoll.length > 3) preRoll.shift();
                        return;
                    }
                } else {
                    voiceFrameCount += 1;
                    if (rms > peakRms) peakRms = rms;
                }
                lastVoiceAt = now;
                chunks.push(pcm16);
                if (now - speechStartedAt >= MAX_UTTERANCE_MS) {
                    flushUtterance();
                }
            } else if (speaking) {
                onsetStreak = 0;
                chunks.push(pcm16);
                if (now - lastVoiceAt >= SILENCE_HOLD_MS) {
                    flushUtterance();
                }
            } else {
                onsetStreak = 0;
                preRoll.push(pcm16);
                if (preRoll.length > 3) preRoll.shift();
            }
        };

        sourceNode.connect(processor);
        processor.connect(silenceGain);
        silenceGain.connect(ctx.destination);

        running = true;
        paused = false;
        if (onStart) onStart();
    }

    function stop() {
        running = false;
        paused = false;
        preRoll = [];
        resetUtteranceState();
        if (onLevel) onLevel(0);
        if (processor) {
            try {
                processor.onaudioprocess = null;
                processor.disconnect();
            } catch {}
            processor = null;
        }
        if (sourceNode) {
            try { sourceNode.disconnect(); } catch {}
            sourceNode = null;
        }
        if (silenceGain) {
            try { silenceGain.disconnect(); } catch {}
            silenceGain = null;
        }
        if (stream) {
            try {
                stream.getTracks().forEach((t) => t.stop());
            } catch {}
            stream = null;
        }
        if (onEnd) onEnd();
    }

    function setPaused(value) {
        const nextPaused = Boolean(value);
        if (nextPaused) {
            paused = true;
            preRoll = [];
            resetUtteranceState();
            if (onLevel) onLevel(0);
        } else {
            if (paused) {
                resumeCooldownUntil = Date.now() + POST_TTS_COOLDOWN_MS;
            }
            paused = false;
            preRoll = [];
            resetUtteranceState();
        }
    }

    return {
        start,
        stop,
        setPaused,
        isRunning: () => running
    };
}

