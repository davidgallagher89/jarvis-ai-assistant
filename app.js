        import {
            playSfx,
            playNeuralSpeech,
            createSpeechQueue,
            stopNeuralSpeech,
            isNeuralSpeaking,
            createServerVoiceRecognizer,
            formatSpokenTranscript
        } from './voice.js';

        const {
            profile: currentUser,
            isAdmin,
            localDataRequest,
            askJarvis,
            askJarvisStream,
            speakJarvis,
            transcribeAudio,
            getVoiceDictionary,
            updateVoiceDictionary,
            injectMemory
        } = window.jarvisServices;
        let liveAudioLevel = 0;
        let voiceDictionary = { replacements: {}, vocabulary: [] };
        let lastVoiceProfile = null;
        const FAMILY_BOARD_TTL_MS = 48 * 60 * 60 * 1000;
        const DEFAULT_PERSONALITY = { sarcasmo: 50, loquacita: 50, formalita: 50, ottimismo: 50 };
        let currentSessionId = createSessionId();
        const MAX_HISTORY_MESSAGES = 14;
        let geminiHistory = [];
        let personality = { ...DEFAULT_PERSONALITY };
        let isGeminiRequestActive = false;
        let availableSpeechVoices = window.speechSynthesis ? window.speechSynthesis.getVoices() : [];

        if (window.speechSynthesis) {
            window.speechSynthesis.addEventListener('voiceschanged', () => {
                availableSpeechVoices = window.speechSynthesis.getVoices();
            });
        }

        function selectItalianSpeechVoice(voices) {
            const list = Array.isArray(voices) && voices.length
                ? voices
                : (window.speechSynthesis ? window.speechSynthesis.getVoices() : []);
            const italianVoices = list.filter((voice) => voice && voice.lang && /^it([-_]|$)/i.test(voice.lang));
            if (!italianVoices.length) return null;

            const scoreVoice = (voice) => {
                const name = (voice.name || '').toLowerCase();
                let score = /^it[-_]it$/i.test(voice.lang) ? 20 : 0;
                if (/natural|neural/.test(name)) score += 100;
                if (/alice|luca|federica|paolo|cosimo|elsa|siri/.test(name)) score += 40;
                if (/online|premium/.test(name)) score += 35;
                if (/google/.test(name)) score += 25;
                if (/microsoft/.test(name)) score += 15;
                if (/desktop|compact|e.?speech/.test(name)) score -= 20;
                if (voice.default) score += 5;
                return score;
            };

            return italianVoices.reduce((best, voice) => (
                !best || scoreVoice(voice) > scoreVoice(best) ? voice : best
            ), null);
        }

        function createSessionId() {
            return `session_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
        }

        function setCurrentUserLabel() {
            const label = document.getElementById('currentUserLabel');
            const role = isAdmin ? 'Admin' : 'Utente';
            if (label) { label.textContent = `Utente: ${currentUser}`; }
        }
        
        const chat = document.getElementById('chat');
        const micBtn = document.getElementById('micBtn');
        const chatBtn = document.getElementById('chatBtn');
        const visualizer = document.getElementById('visualizer');
        const cpuContainer = document.getElementById('cpuContainer');
        const cpuBar = document.getElementById('cpuBar');
        const cpuLabel = document.getElementById('cpuLabel');
        const shortMemoryList = document.getElementById('shortMemoryList');
        let cpuInterval;

        // --- SETUP 3D WEBGL (THREE.JS) ---
        const canvas3D = document.getElementById('coreCanvas');
        const scene = new THREE.Scene();
        const camera = new THREE.PerspectiveCamera(48, 1, 0.1, 100);
        camera.position.z = 3.9;
        const renderer = new THREE.WebGLRenderer({ canvas: canvas3D, alpha: true, antialias: true });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

        const hologram = new THREE.Group();
        scene.add(hologram);
        const hologramMaterials = {
            dust: new THREE.PointsMaterial({
                size: 0.048,
                map: createParticleTexture(),
                vertexColors: true,
                transparent: true,
                opacity: 0.84,
                depthWrite: false,
                blending: THREE.AdditiveBlending,
                sizeAttenuation: true
            }),
            sparks: new THREE.PointsMaterial({
                size: 0.085,
                map: createParticleTexture(),
                vertexColors: true,
                transparent: true,
                opacity: 0.96,
                depthWrite: false,
                blending: THREE.AdditiveBlending,
                sizeAttenuation: true
            }),
            core: new THREE.MeshBasicMaterial({
                color: 0xff7412,
                transparent: true,
                opacity: 0.7,
                blending: THREE.AdditiveBlending
            }),
            coreLight: new THREE.MeshBasicMaterial({
                color: 0xffe6a1,
                transparent: true,
                opacity: 0.95,
                blending: THREE.AdditiveBlending
            })
        };

        function createParticleTexture() {
            const textureCanvas = document.createElement('canvas');
            textureCanvas.width = 64;
            textureCanvas.height = 64;
            const context = textureCanvas.getContext('2d');
            const gradient = context.createRadialGradient(32, 32, 0, 32, 32, 32);
            gradient.addColorStop(0, 'rgba(255,255,235,1)');
            gradient.addColorStop(0.12, 'rgba(255,210,120,0.96)');
            gradient.addColorStop(0.42, 'rgba(255,133,24,0.42)');
            gradient.addColorStop(1, 'rgba(255,92,0,0)');
            context.fillStyle = gradient;
            context.fillRect(0, 0, 64, 64);
            return new THREE.CanvasTexture(textureCanvas);
        }

        let particleSeed = 84721;
        function particleRandom() {
            particleSeed = (particleSeed * 16807) % 2147483647;
            return (particleSeed - 1) / 2147483646;
        }

        function createParticleCloud(count, shellBias) {
            const positions = new Float32Array(count * 3);
            const colors = new Float32Array(count * 3);
            const innerColor = new THREE.Color(0xffe7a0);
            const outerColor = new THREE.Color(0xff6908);
            const midColor = new THREE.Color(0xffa323);

            for (let index = 0; index < count; index += 1) {
                const vertical = particleRandom() * 2 - 1;
                const angle = particleRandom() * Math.PI * 2;
                const circleRadius = Math.sqrt(1 - vertical * vertical);
                const shellRadius = shellBias
                    ? 0.82 + (particleRandom() + particleRandom() - 1) * 0.3
                    : 0.18 + Math.pow(particleRandom(), 0.72) * 0.92;
                const distortion = 1
                    + 0.065 * Math.sin(angle * 11 + vertical * 17)
                    + 0.035 * Math.sin(angle * 23 - vertical * 9);
                const radius = shellRadius * distortion;
                const offset = index * 3;
                positions[offset] = Math.cos(angle) * circleRadius * radius * 1.08;
                positions[offset + 1] = vertical * radius;
                positions[offset + 2] = Math.sin(angle) * circleRadius * radius * 0.76;

                const color = new THREE.Color();
                const warmth = shellRadius > 0.78
                    ? color.copy(outerColor).lerp(midColor, particleRandom() * 0.62)
                    : color.copy(innerColor).lerp(midColor, particleRandom() * 0.75);
                const brightness = 0.62 + particleRandom() * 0.98;
                colors[offset] = warmth.r * brightness;
                colors[offset + 1] = warmth.g * brightness * 0.48;
                colors[offset + 2] = warmth.b * brightness * 0.35;
            }

            const geometry = new THREE.BufferGeometry();
            geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
            geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
            geometry.userData.basePositions = positions.slice();
            return new THREE.Points(geometry, shellBias ? hologramMaterials.sparks : hologramMaterials.dust);
        }

        const dustCloud = createParticleCloud(19000, false);
        const shellDust = createParticleCloud(6000, true);
        hologram.add(dustCloud, shellDust);

        const filaments = [];
        for (let index = 0; index < 14; index += 1) {
            const vertical = particleRandom() * 1.5 - 0.75;
            const angle = particleRandom() * Math.PI * 2;
            const radial = Math.sqrt(1 - vertical * vertical);
            const start = new THREE.Vector3(Math.cos(angle) * radial, vertical, Math.sin(angle) * radial).normalize();
            const axis = Math.abs(start.y) > 0.88
                ? new THREE.Vector3(1, 0, 0)
                : new THREE.Vector3(0, 1, 0);
            const tangent = new THREE.Vector3().crossVectors(start, axis).normalize();
            filaments.push({
                kind: 'prominence',
                start,
                tangent,
                arcAngle: 0.28 + particleRandom() * 0.62,
                height: 0.24 + particleRandom() * 0.46,
                phase: particleRandom(),
                speed: 0.18 + particleRandom() * 0.12,
                cubeCount: 24
            });
        }
        for (let trace = 0; trace < 128; trace += 1) {
            filaments.push({
                kind: 'surface',
                startAngle: particleRandom() * Math.PI * 2,
                startHeight: particleRandom() * 1.7 - 0.85,
                arcLength: 0.08 + particleRandom() * 0.68,
                radius: 0.88 + particleRandom() * 0.23,
                slope: (particleRandom() - 0.5) * 0.86,
                phase: particleRandom(),
                speed: 0.14 + particleRandom() * 0.13,
                cubeCount: 14
            });
        }

        const cubesPerFilament = filaments.reduce((total, filament) => total + filament.cubeCount, 0);
        const cubeMaterial = new THREE.MeshBasicMaterial({
            color: 0xffffff,
            transparent: true,
            opacity: 0.86,
            depthWrite: false,
            blending: THREE.AdditiveBlending
        });
        const filamentCubes = new THREE.InstancedMesh(
            new THREE.BoxGeometry(0.014, 0.014, 0.014),
            cubeMaterial,
            cubesPerFilament
        );
        filamentCubes.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
        filamentCubes.frustumCulled = false;
        hologram.add(filamentCubes);

        const warmCube = new THREE.Color(0xff7210);
        const hotCube = new THREE.Color(0xffcf64);
        let cubeIndex = 0;
        for (const filament of filaments) {
            filament.cubeStart = cubeIndex;
            for (let cube = 0; cube < filament.cubeCount; cube += 1) {
                filamentCubes.setColorAt(
                    cubeIndex,
                    warmCube.clone().lerp(hotCube, particleRandom() * 0.55)
                );
                cubeIndex += 1;
            }
        }
        if (filamentCubes.instanceColor) filamentCubes.instanceColor.needsUpdate = true;
        const cubeMatrices = filamentCubes.instanceMatrix.array;

        const centerGlow = new THREE.Mesh(new THREE.SphereGeometry(0.085, 20, 16), hologramMaterials.core);
        const centerPoint = new THREE.Mesh(new THREE.SphereGeometry(0.026, 16, 12), hologramMaterials.coreLight);
        centerGlow.position.z = 0.06;
        centerPoint.position.z = 0.13;
        hologram.add(centerGlow, centerPoint);
        const centerRing = new THREE.Mesh(
            new THREE.TorusGeometry(0.065, 0.005, 5, 48),
            hologramMaterials.coreLight
        );
        centerRing.position.z = 0.12;
        hologram.add(centerRing);

        let currentPulse = 0;
        let lastConvectionUpdate = 0;
        let currentSpeechExpansion = 1;
        function resizeHologram() {
            const bounds = visualizer.getBoundingClientRect();
            const width = Math.max(1, Math.round(bounds.width));
            const height = Math.max(1, Math.round(bounds.height));
            renderer.setSize(width, height, false);
            camera.aspect = width / height;
            camera.updateProjectionMatrix();
        }

        new ResizeObserver(resizeHologram).observe(visualizer);
        resizeHologram();

        function animateParticleCloud(cloud, time, flow) {
            const positionAttribute = cloud.geometry.attributes.position;
            const positions = positionAttribute.array;
            const basePositions = cloud.geometry.userData.basePositions;
            for (let offset = 0; offset < positions.length; offset += 3) {
                const x = basePositions[offset];
                const y = basePositions[offset + 1];
                const z = basePositions[offset + 2];
                const turbulence = Math.sin(x * 13 + time * flow)
                    * Math.cos(y * 11 - z * 5 + time * flow * 0.72);
                const expansion = 1 + turbulence * (cloud === shellDust ? 0.035 : 0.024);
                positions[offset] = x * expansion;
                positions[offset + 1] = y * expansion;
                positions[offset + 2] = z * expansion;
            }
            positionAttribute.needsUpdate = true;
        }

        function animateFilamentCubes(time, isSpeaking) {
            for (const filament of filaments) {
                const speed = filament.speed * (isSpeaking ? 1.8 : 1);
                const pulse = 0.72 + Math.sin(time * 5 + filament.phase * Math.PI * 2) * 0.22;
                for (let cube = 0; cube < filament.cubeCount; cube += 1) {
                    const travel = (cube / filament.cubeCount + time * speed + filament.phase) % 1;
                    let x;
                    let y;
                    let z;
                    if (filament.kind === 'prominence') {
                        const angle = travel * filament.arcAngle;
                        const along = Math.cos(angle);
                        const across = Math.sin(angle);
                        const directionX = filament.start.x * along + filament.tangent.x * across;
                        const directionY = filament.start.y * along + filament.tangent.y * across;
                        const directionZ = filament.start.z * along + filament.tangent.z * across;
                        const lift = Math.sin(travel * Math.PI) * filament.height
                            * (0.82 + Math.sin(time * 0.8 + filament.phase * 6) * 0.18);
                        x = directionX * (1.02 + lift);
                        y = directionY * (1.02 + lift);
                        z = directionZ * (0.76 + lift);
                    } else {
                        const wavePhase = travel * Math.PI * 2 - time * (isSpeaking ? 3.2 : 1.6)
                            + filament.phase * Math.PI * 2;
                        const angle = filament.startAngle + travel * filament.arcLength
                            + Math.sin(wavePhase) * 0.055;
                        const height = THREE.MathUtils.clamp(
                            filament.startHeight + (travel - 0.5) * filament.slope
                                + Math.sin(wavePhase) * (isSpeaking ? 0.11 : 0.045),
                            -0.98,
                            0.98
                        );
                        const waveRadius = 1 + Math.sin(wavePhase * 0.65) * (isSpeaking ? 0.055 : 0.018);
                        const ringRadius = Math.sqrt(1 - height * height) * filament.radius * waveRadius;
                        x = Math.cos(angle) * ringRadius * 1.08;
                        y = height * filament.radius * waveRadius;
                        z = Math.sin(angle) * ringRadius * 0.76;
                    }

                    const size = (0.55 + pulse * 0.45) * (isSpeaking ? 1.08 : 1);
                    const matrixOffset = (filament.cubeStart + cube) * 16;
                    cubeMatrices[matrixOffset] = size;
                    cubeMatrices[matrixOffset + 1] = 0;
                    cubeMatrices[matrixOffset + 2] = 0;
                    cubeMatrices[matrixOffset + 3] = 0;
                    cubeMatrices[matrixOffset + 4] = 0;
                    cubeMatrices[matrixOffset + 5] = size;
                    cubeMatrices[matrixOffset + 6] = 0;
                    cubeMatrices[matrixOffset + 7] = 0;
                    cubeMatrices[matrixOffset + 8] = 0;
                    cubeMatrices[matrixOffset + 9] = 0;
                    cubeMatrices[matrixOffset + 10] = size;
                    cubeMatrices[matrixOffset + 11] = 0;
                    cubeMatrices[matrixOffset + 12] = x;
                    cubeMatrices[matrixOffset + 13] = y;
                    cubeMatrices[matrixOffset + 14] = z;
                    cubeMatrices[matrixOffset + 15] = 1;
                }
            }
            filamentCubes.instanceMatrix.needsUpdate = true;
        }

        function animate3D() {
            requestAnimationFrame(animate3D);
            const isSpeaking = visualizer.classList.contains('speaking');
            const isListening = visualizer.classList.contains('listening');
            const isPulse = !isSpeaking && visualizer.classList.contains('pulse-active');
            if (isPulse) currentPulse = 0.18;
            currentPulse += (0 - currentPulse) * 0.12;
            const time = Date.now() * 0.001;
            const audioBoost = liveAudioLevel > 0.01 ? liveAudioLevel : 0;
            const speechPulse = isSpeaking
                ? (audioBoost > 0 ? audioBoost * 0.24 : Math.sin(time * 4.2) * 0.09)
                : (isListening && audioBoost > 0 ? audioBoost * 0.14 : 0);
            const speechTarget = isSpeaking
                ? 1.12 + audioBoost * 0.18
                : (isListening ? 1.03 + audioBoost * 0.08 : 1);
            currentSpeechExpansion += (speechTarget - currentSpeechExpansion) * (isSpeaking ? 0.06 : 0.035);
            if (time - lastConvectionUpdate > 0.06) {
                animateParticleCloud(dustCloud, time, isSpeaking ? 1.8 + audioBoost * 1.1 : 0.9);
                animateParticleCloud(shellDust, time, isSpeaking ? 2.7 + audioBoost * 1.4 : 1.35);
                lastConvectionUpdate = time;
            }
            const breathing = isSpeaking ? 0 : Math.sin(time * 1.5) * 0.025;
            const scale = currentSpeechExpansion + breathing + speechPulse + currentPulse * 0.35;
            hologram.scale.setScalar(scale);
            hologram.position.y = Math.sin(time * 1.1) * 0.075;
            hologram.position.x = Math.sin(time * 0.7) * 0.018;
            hologram.rotation.y += isSpeaking ? 0.004 : 0.0009;
            hologram.rotation.x = Math.sin(time * 0.32) * 0.08;
            shellDust.rotation.y -= isSpeaking ? 0.012 : 0.003;
            shellDust.rotation.x = Math.sin(time * 0.48) * 0.06;
            dustCloud.rotation.y += isSpeaking ? 0.005 : 0.0014;
            filamentCubes.rotation.y += isSpeaking ? 0.006 : 0.0012;
            filamentCubes.rotation.z = Math.sin(time * (isSpeaking ? 0.8 : 0.22)) * (isSpeaking ? 0.06 : 0.025);
            animateFilamentCubes(time, isSpeaking);
            centerGlow.scale.setScalar(1 + (isSpeaking ? 0.18 + (speechPulse + 0.09) * 2 : currentPulse * 0.6));
            const energy = isSpeaking || isPulse ? 1 : (isListening ? 0.76 + audioBoost * 0.2 : 0.48 + Math.sin(time * 1.8) * 0.12);
            hologramMaterials.dust.opacity = 0.62 + energy * 0.36;
            hologramMaterials.sparks.opacity = 0.74 + Math.sin(time * 7) * 0.1 + energy * 0.16;
            hologramMaterials.core.opacity = 0.28 + energy * 0.58;
            cubeMaterial.opacity = 0.58 + energy * 0.38;
            renderer.render(scene, camera);
        }
        animate3D();

        const muteBtn = document.getElementById('muteBtn');
        let isMuted = false;
        
        muteBtn.addEventListener('click', () => {
            isMuted = !isMuted;
            if (isMuted) {
                muteBtn.innerText = '🔇';
                document.body.classList.add('text-mode');
                stopNeuralSpeech();
                if (window.speechSynthesis && speechSynthesis.speaking) speechSynthesis.cancel();
            } else {
                muteBtn.innerText = '🔊';
                document.body.classList.remove('text-mode');
            }
        });

        const textInput = document.getElementById('textInput');
        
        // UI Pannello e Zen
        const panelBtn = document.getElementById('panelBtn');
        const closePanelBtn = document.getElementById('closePanelBtn');
        const sidePanel = document.getElementById('sidePanel');
        const zenBtn = document.getElementById('zenBtn');
        const sarcSlider = document.getElementById('sarcSlider');
        const verbSlider = document.getElementById('verbSlider');
        const formSlider = document.getElementById('formSlider');
        const optSlider = document.getElementById('optSlider');
        const sarcVal = document.getElementById('sarcVal');
        const verbVal = document.getElementById('verbVal');
        const formVal = document.getElementById('formVal');
        const optVal = document.getElementById('optVal');
        const memoryList = document.getElementById('memoryList');
        const adminMemorySection = document.getElementById('adminMemorySection');
        const memoryTargetProfile = document.getElementById('memoryTargetProfile');
        const adminMemoryText = document.getElementById('adminMemoryText');
        const adminMemorySubmit = document.getElementById('adminMemorySubmit');
        setCurrentUserLabel();
        if (adminMemorySection) { adminMemorySection.hidden = true; }

        document.getElementById('signOutBtn').addEventListener('click', async () => {
            try {
                await window.jarvisServices.signOut();
                window.location.reload();
            } catch (error) {
                console.error('Uscita non riuscita:', error.code || error.message);
                appendMessage('System', 'Non è stato possibile uscire in modo sicuro. Ricarica la pagina.');
            }
        });

        adminMemorySubmit.addEventListener('click', async () => {
            const targetProfile = memoryTargetProfile.value.trim();
            const text = adminMemoryText.value.trim();
            if (!isAdmin || !targetProfile || !text) {
                appendMessage('System', 'Inserisci un profilo valido e il testo del ricordo.');
                return;
            }
            adminMemorySubmit.disabled = true;
            try {
                await injectMemory({ targetProfile, text });
                appendMessage('System', `Ricordo inserito nella memoria del profilo ${targetProfile}.`);
                adminMemoryText.value = '';
                if (targetProfile === currentUser) await renderMemoryList();
            } catch (error) {
                console.error('Inserimento ricordo admin non riuscito:', error.code || error.message);
                appendMessage('System', 'Non è stato possibile inserire il ricordo. Verifica i permessi admin.');
            } finally {
                adminMemorySubmit.disabled = false;
            }
        });

        zenBtn.addEventListener('click', () => document.body.classList.toggle('zen-mode'));
        if (panelBtn && panelBtn.tagName !== 'A') {
            panelBtn.addEventListener('click', () => { 
                sidePanel.classList.add('open'); 
                sidePanel.setAttribute('aria-hidden', 'false');
                renderMemoryList(); 
                renderShortMemory();
                renderVoiceDictionaryList();
            });
        }
        if (closePanelBtn) {
            closePanelBtn.addEventListener('click', () => {
                sidePanel.classList.remove('open');
                sidePanel.setAttribute('aria-hidden', 'true');
            });
        }

        sarcSlider.addEventListener('input', (e) => {
            sarcVal.innerText = e.target.value;
            personality.sarcasmo = parseInt(e.target.value);
        });
        sarcSlider.addEventListener('change', async (e) => {
            personality.sarcasmo = parseInt(e.target.value);
            if (await savePersonality()) appendMessage('System', 'Sarcasmo aggiornato a ' + personality.sarcasmo + '%');
        });
        
        verbSlider.addEventListener('input', (e) => {
            verbVal.innerText = e.target.value;
            personality.loquacita = parseInt(e.target.value);
        });
        verbSlider.addEventListener('change', async (e) => {
            personality.loquacita = parseInt(e.target.value);
            if (await savePersonality()) appendMessage('System', 'Loquacità aggiornata a ' + personality.loquacita + '%');
        });
        
        formSlider.addEventListener('input', (e) => {
            formVal.innerText = e.target.value;
            personality.formalita = parseInt(e.target.value);
        });
        formSlider.addEventListener('change', async (e) => {
            personality.formalita = parseInt(e.target.value);
            if (await savePersonality()) appendMessage('System', 'Formalità aggiornata a ' + personality.formalita + '%');
        });
        
        optSlider.addEventListener('input', (e) => {
            optVal.innerText = e.target.value;
            personality.ottimismo = parseInt(e.target.value);
        });
        optSlider.addEventListener('change', async (e) => {
            personality.ottimismo = parseInt(e.target.value);
            if (await savePersonality()) appendMessage('System', 'Ottimismo aggiornato a ' + personality.ottimismo + '%');
        });

        function setMemoryListMessage(message) {
            const item = document.createElement('li');
            item.textContent = message;
            memoryList.replaceChildren(item);
        }

        async function renderMemoryList() {
            setMemoryListMessage('Caricamento...');
            try {
                const data = await localDataRequest(`memories/${encodeURIComponent(currentUser)}/items`);
                memoryList.replaceChildren();
                if (!data) {
                    setMemoryListMessage('Nessun ricordo.');
                    return;
                }
                for (const [key, mem] of Object.entries(data)) {
                    if (!mem || typeof mem.text !== 'string') continue;
                    const li = document.createElement('li');
                    const text = document.createElement('span');
                    text.textContent = mem.text;
                    const deleteButton = document.createElement('button');
                    deleteButton.className = 'del-mem-btn';
                    deleteButton.type = 'button';
                    deleteButton.dataset.key = key;
                    deleteButton.setAttribute('aria-label', 'Elimina ricordo');
                    deleteButton.textContent = 'X';
                    li.append(text, deleteButton);
                    memoryList.appendChild(li);
                }
            } catch(e) {
                console.error('Errore caricamento ricordi personali:', e);
                setMemoryListMessage('Errore di rete.');
            }
        }

        memoryList.addEventListener('click', async (event) => {
            if (!(event.target instanceof Element)) return;
            const deleteButton = event.target.closest('.del-mem-btn');
            if (!deleteButton) return;
            try {
                await localDataRequest(`memories/${encodeURIComponent(currentUser)}/items/${encodeURIComponent(deleteButton.dataset.key)}`, { method: 'DELETE' });
                await renderMemoryList();
            } catch (error) {
                console.error('Errore eliminazione ricordo:', error);
                appendMessage('System', 'Non è stato possibile eliminare il ricordo.');
            }
        });

        const newMemoryInput = document.getElementById('newMemoryInput');
        const addMemoryBtn = document.getElementById('addMemoryBtn');
        async function addManualMemory() {
            if (!newMemoryInput) return;
            const text = newMemoryInput.value.trim();
            if (!text) return;
            if (addMemoryBtn) addMemoryBtn.disabled = true;
            try {
                await localDataRequest(`memories/${encodeURIComponent(currentUser)}/items`, {
                    method: 'POST',
                    body: JSON.stringify({ text, timestamp: Date.now() })
                });
                newMemoryInput.value = '';
                await renderMemoryList();
            } catch (error) {
                console.error('Errore salvataggio ricordo manuale:', error);
                appendMessage('System', 'Non è stato possibile salvare il ricordo.');
            } finally {
                if (addMemoryBtn) addMemoryBtn.disabled = false;
            }
        }
        if (addMemoryBtn) addMemoryBtn.addEventListener('click', addManualMemory);
        if (newMemoryInput) {
            newMemoryInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    addManualMemory();
                }
            });
        }

        const voiceDictList = document.getElementById('voiceDictList');
        const voiceDictWrongInput = document.getElementById('voiceDictWrongInput');
        const voiceDictRightInput = document.getElementById('voiceDictRightInput');
        const addVoiceDictBtn = document.getElementById('addVoiceDictBtn');

        async function loadVoiceDictionary() {
            if (typeof getVoiceDictionary !== 'function') return voiceDictionary;
            try {
                const res = await getVoiceDictionary();
                if (res && typeof res === 'object') {
                    voiceDictionary = {
                        replacements: (res.replacements && typeof res.replacements === 'object') ? res.replacements : {},
                        vocabulary: Array.isArray(res.vocabulary) ? res.vocabulary : []
                    };
                }
            } catch (err) {
                console.warn('Dizionario vocale non raggiungibile:', err.message);
            }
            return voiceDictionary;
        }

        async function renderVoiceDictionaryList() {
            if (!voiceDictList) return;
            await loadVoiceDictionary();
            voiceDictList.replaceChildren();
            const entries = Object.entries(voiceDictionary.replacements || {});
            if (!entries.length) {
                const li = document.createElement('li');
                li.textContent = 'Nessuna correzione salvata.';
                voiceDictList.appendChild(li);
                return;
            }
            for (const [wrong, right] of entries) {
                const li = document.createElement('li');
                const span = document.createElement('span');
                span.textContent = `"${wrong}" → "${right}"`;
                const delBtn = document.createElement('button');
                delBtn.className = 'del-dict-btn';
                delBtn.type = 'button';
                delBtn.dataset.wrong = wrong;
                delBtn.setAttribute('aria-label', 'Elimina correzione vocale');
                delBtn.textContent = 'X';
                li.append(span, delBtn);
                voiceDictList.appendChild(li);
            }
        }

        async function addManualVoiceCorrection() {
            if (!voiceDictWrongInput || !voiceDictRightInput || typeof updateVoiceDictionary !== 'function') return;
            const wrong = voiceDictWrongInput.value.trim();
            const right = voiceDictRightInput.value.trim();
            if (!wrong || !right) return;
            if (addVoiceDictBtn) addVoiceDictBtn.disabled = true;
            try {
                const res = await updateVoiceDictionary({ action: 'add', wrong, right });
                if (res && res.replacements) {
                    voiceDictionary = {
                        replacements: res.replacements,
                        vocabulary: Array.isArray(res.vocabulary) ? res.vocabulary : voiceDictionary.vocabulary
                    };
                }
                voiceDictWrongInput.value = '';
                voiceDictRightInput.value = '';
                await renderVoiceDictionaryList();
            } catch (err) {
                console.error('Errore salvataggio correzione vocale:', err);
                appendMessage('System', 'Non è stato possibile salvare la correzione nel dizionario vocale.');
            } finally {
                if (addVoiceDictBtn) addVoiceDictBtn.disabled = false;
            }
        }

        if (addVoiceDictBtn) addVoiceDictBtn.addEventListener('click', addManualVoiceCorrection);
        if (voiceDictRightInput) {
            voiceDictRightInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    addManualVoiceCorrection();
                }
            });
        }
        if (voiceDictList) {
            voiceDictList.addEventListener('click', async (event) => {
                if (!(event.target instanceof Element)) return;
                const btn = event.target.closest('.del-dict-btn');
                if (!btn || typeof updateVoiceDictionary !== 'function') return;
                try {
                    await updateVoiceDictionary({ action: 'delete', wrong: btn.dataset.wrong });
                    await renderVoiceDictionaryList();
                } catch (err) {
                    console.error('Errore eliminazione correzione vocale:', err);
                }
            });
        }
        
        textInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter' && textInput.value.trim() !== '') {
                const text = textInput.value.trim();
                textInput.value = '';
                // Se J.A.R.V.I.S. sta parlando, lo zittiamo (Barge-in testuale)
                if (isNeuralSpeaking() || (window.speechSynthesis && speechSynthesis.speaking)) {
                    stopNeuralSpeech();
                    if (window.speechSynthesis) speechSynthesis.cancel();
                    if (window.resumeMic) window.resumeMic();
                }
                askGemini(text);
            }
        });

        // --- CARICAMENTO RAPIDO PDF IN CASSAFORTE LOCALE ---
        const pdfChatBtn = document.getElementById('pdfChatBtn');
        const pdfChatInput = document.getElementById('pdfChatInput');
        const activePdfBanner = document.getElementById('activePdfBanner');

        async function apiGet(path) {
            if (window.jarvisServices && typeof window.jarvisServices.apiGet === 'function') {
                return window.jarvisServices.apiGet(path);
            }
            const response = await fetch(path);
            const result = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(result.error || `Server locale: HTTP ${response.status}`);
            }
            return result;
        }

        async function apiPost(path, payload) {
            if (window.jarvisServices && typeof window.jarvisServices.apiPost === 'function') {
                return window.jarvisServices.apiPost(path, payload);
            }
            const response = await fetch(path, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(result.error || `Server locale: HTTP ${response.status}`);
            }
            return result;
        }

        async function refreshActivePdfBanner() {
            if (!activePdfBanner) return;
            try {
                const data = await apiGet('/api/pdfs');
                const docs = Array.isArray(data.documents) ? data.documents : [];
                const activeDoc = docs.find(d => d.id === data.activeId) || docs[0];
                if (!activeDoc) {
                    activePdfBanner.hidden = true;
                    activePdfBanner.innerHTML = '';
                    return;
                }
                activePdfBanner.hidden = false;
                activePdfBanner.innerHTML = '';
                const label = document.createElement('span');
                label.className = 'active-pdf-label';
                label.textContent = `📄 PDF attivo in cassaforte: ${activeDoc.filename} (${docs.length} in archivio)`;
                const manageLink = document.createElement('a');
                manageLink.href = '/settings.html';
                manageLink.className = 'active-pdf-link';
                manageLink.textContent = 'Gestisci ⚙️';
                activePdfBanner.appendChild(label);
                activePdfBanner.appendChild(manageLink);
            } catch (e) {
                console.warn('Impossibile verificare archivio PDF locale:', e);
            }
        }

        function readPdfAsBase64(file) {
            return new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => {
                    const result = String(reader.result || '');
                    const commaIdx = result.indexOf(',');
                    resolve(commaIdx >= 0 ? result.slice(commaIdx + 1) : result);
                };
                reader.onerror = () => reject(new Error('Impossibile leggere il file PDF'));
                reader.readAsDataURL(file);
            });
        }

        if (pdfChatBtn && pdfChatInput) {
            pdfChatBtn.addEventListener('click', () => {
                pdfChatInput.click();
            });
            pdfChatInput.addEventListener('change', async () => {
                const file = pdfChatInput.files && pdfChatInput.files[0];
                if (!file) return;
                if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
                    appendMessage('System', 'Seleziona un file PDF valido (.pdf).');
                    pdfChatInput.value = '';
                    return;
                }
                if (file.size > 12 * 1024 * 1024) {
                    appendMessage('System', 'Il PDF supera il limite massimo di 12 MB.');
                    pdfChatInput.value = '';
                    return;
                }
                const origLabel = pdfChatBtn.textContent;
                pdfChatBtn.disabled = true;
                pdfChatBtn.textContent = '⏳...';
                appendMessage('System', `📄 Salvataggio di "${file.name}" nella cassaforte locale del Mac mini e indicizzazione in corso...`);
                try {
                    const dataBase64 = await readPdfAsBase64(file);
                    const res = await apiPost('/api/pdfs', {
                        action: 'upload',
                        filename: file.name,
                        profile: currentUser,
                        dataBase64
                    });
                    const doc = res && res.document ? res.document : { filename: file.name };
                    await refreshActivePdfBanner();
                    appendMessage('System', `✅ PDF "${doc.filename}" salvato in cassaforte locale! Ora puoi chiedere a J.A.R.V.I.S. qualsiasi cosa sul documento.`);
                } catch (err) {
                    console.error('Errore upload PDF:', err);
                    appendMessage('System', `Errore caricamento PDF: ${err.message || err}`);
                } finally {
                    pdfChatBtn.disabled = false;
                    pdfChatBtn.textContent = origLabel;
                    pdfChatInput.value = '';
                }
            });
        }
        
        
        // --- FILTRI VOCE & FORMATTAZIONE CODICE ---
                function autoCloseCodeBlocks(text) {
            if (!text) return '';
            const matches = text.match(/```/g);
            if (matches && matches.length % 2 !== 0) {
                return text + '\n```';
            }
            return text;
        }

        function cleanTextForSpeech(text) {
            if (!text) return '';
            let s = text;
            s = s.replace(/```[\s\S]*?```/g, ' Ho inserito il codice a schermo. ');
            s = s.replace(/`([^`]+)`/g, '$1');
            s = s.replace(/[*_#~>]/g, ' ');
            s = s.replace(/https?:\/\/\S+/g, 'al link indicato');
            s = s.replace(/(\d+)\s*€/g, '$1 euro');
            s = s.replace(/€\s*(\d+)/g, '$1 euro');
            s = s.replace(/(\d+)\s*%/g, '$1 per cento');
            s = s.replace(/&/g, ' e ');
            s = s.replace(/\s+/g, ' ').trim();
            return s || 'Ho inserito le informazioni a schermo.';
        }

        function formatMessageContent(container, rawText) {
            if (!rawText) return;
            const text = autoCloseCodeBlocks(rawText);
            if (!text) return;
            const blockRegex = /```([a-zA-Z0-9_\-+.]*)\n?([\s\S]*?)```/g;
            let lastIdx = 0;
            let m;
            while ((m = blockRegex.exec(text)) !== null) {
                if (m.index > lastIdx) {
                    const chunk = text.slice(lastIdx, m.index);
                    if (chunk.trim() || chunk === '\n') {
                        const el = document.createElement('div');
                        el.className = 'text-content';
                        el.textContent = chunk;
                        container.appendChild(el);
                    }
                }
                const lang = (m[1] || 'CODICE').trim().toUpperCase();
                const code = m[2].replace(/\n+$/, '');
                const box = document.createElement('div');
                box.className = 'code-block-container';
                const hdr = document.createElement('div');
                hdr.className = 'code-block-header';
                const badge = document.createElement('span');
                badge.className = 'code-lang-label';
                badge.textContent = lang;
                const btn = document.createElement('button');
                btn.className = 'copy-code-btn';
                btn.type = 'button';
                btn.textContent = '📋 Copia';
                btn.addEventListener('click', async () => {
                    let ok = false;
                    try {
                        if (navigator.clipboard && navigator.clipboard.writeText) {
                            await navigator.clipboard.writeText(code);
                            ok = true;
                        }
                    } catch(e) {}
                    if (!ok) {
                        try {
                            const ta = document.createElement('textarea');
                            ta.value = code;
                            ta.style.position = 'fixed';
                            ta.style.opacity = '0';
                            document.body.appendChild(ta);
                            ta.focus();
                            ta.select();
                            ok = document.execCommand('copy');
                            document.body.removeChild(ta);
                        } catch(e) {}
                    }
                    btn.textContent = ok ? '✅ Copiato!' : '❌ Errore';
                    setTimeout(() => { btn.textContent = '📋 Copia'; }, 2000);
                });
                hdr.append(badge, btn);
                const pre = document.createElement('pre');
                const cEl = document.createElement('code');
                cEl.textContent = code;
                pre.appendChild(cEl);
                box.append(hdr, pre);
                container.appendChild(box);
                lastIdx = blockRegex.lastIndex;
            }
            if (lastIdx < text.length) {
                const chunk = text.slice(lastIdx);
                if (chunk.trim() || chunk === '\n') {
                    const el = document.createElement('div');
                    el.className = 'text-content';
                    el.textContent = chunk;
                    container.appendChild(el);
                }
            }
        }

        function appendMessage(sender, text) {
            const div = document.createElement('div');
            const senderClass = sender === 'J.A.R.V.I.S.' ? 'jarvis' : sender.toLowerCase();
            div.className = `message ${senderClass}`;
            if (typeof text === 'string' && text.includes('```')) {
                formatMessageContent(div, text);
            } else {
                div.textContent = text;
            }
            chat.appendChild(div);
            chat.scrollTop = chat.scrollHeight;
        }

        // --- RENDERING RAM (Breve Termine) ---
        function renderShortMemory() {
            shortMemoryList.replaceChildren();
            if (geminiHistory.length === 0) {
                const emptyMessage = document.createElement('li');
                emptyMessage.textContent = '[ RAM VUOTA ]';
                shortMemoryList.appendChild(emptyMessage);
                return;
            }
            geminiHistory.forEach(msg => {
                const roleClass = msg.role === 'user' ? 'role-user' : 'role-jarvis';
                const roleName = msg.role === 'user' ? 'USER' : 'J.A.R.V.I.S.';
                const li = document.createElement('li');
                const roleTag = document.createElement('span');
                roleTag.className = `role-tag ${roleClass}`;
                roleTag.textContent = `[${roleName}]`;
                li.append(roleTag, document.createTextNode(` ${msg.parts[0].text}`));
                shortMemoryList.appendChild(li);
            });
            shortMemoryList.scrollTop = shortMemoryList.scrollHeight;
        }

        function rememberMessage(role, text) {
            geminiHistory.push({ role, parts: [{ text }] });
            if (geminiHistory.length > MAX_HISTORY_MESSAGES) {
                geminiHistory.splice(0, geminiHistory.length - MAX_HISTORY_MESSAGES);
            }
        }

        // --- SIMULATORE CARICO CPU ---
        function startCPUTracking() {
            cpuContainer.classList.add('active');
            cpuLabel.innerText = "COMPUTING PAYLOAD...";
            let progress = 0;
            const baseLoad = Math.min(geminiHistory.length * 4, 50); 
            
            cpuInterval = setInterval(() => {
                progress = baseLoad + Math.random() * 40;
                if(progress > 95) progress = 95; 
                cpuBar.style.width = progress + "%";
            }, 80);
        }

        function stopCPUTracking() {
            clearInterval(cpuInterval);
            cpuInterval = null;
            cpuBar.style.width = "100%";
            cpuLabel.innerText = "RESPONSE RENDERED";
            setTimeout(() => {
                cpuContainer.classList.remove('active');
                setTimeout(() => { cpuBar.style.width = "0%"; }, 300);
            }, 1000);
        }

                async function saveToSession(role, text) {
            try {
                const msgId = `msg_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
                await localDataRequest(`sessions/${encodeURIComponent(currentUser)}/${encodeURIComponent(currentSessionId)}/${msgId}`, {
                    method: 'PUT',
                    body: JSON.stringify({ role: role, text: text, timestamp: Date.now() })
                });
            } catch(e) {
                console.warn("Avviso salvataggio log sessione:", e);
            }
        }

        function syncPersonalityControls() {
            sarcSlider.value = personality.sarcasmo;
            sarcVal.innerText = personality.sarcasmo;
            verbSlider.value = personality.loquacita;
            verbVal.innerText = personality.loquacita;
            formSlider.value = personality.formalita;
            formVal.innerText = personality.formalita;
            optSlider.value = personality.ottimismo;
            optVal.innerText = personality.ottimismo;
        }

        async function loadPersonalityForCurrentUser() {
            const requestedUser = currentUser;
            const data = await localDataRequest(`memories/${encodeURIComponent(requestedUser)}/personality`);
            personality = { ...DEFAULT_PERSONALITY, ...(data || {}) };
            syncPersonalityControls();
        }

        async function loadFamilyBoard() {
            const records = await localDataRequest('family_board');
            if (!records) return [];

            const now = Date.now();
            const visibleEntries = [];
            const expiredKeys = [];
            for (const [key, record] of Object.entries(records)) {
                const timestamp = Number(record?.timestamp);
                if (!Number.isFinite(timestamp)) continue;
                if (now - timestamp > FAMILY_BOARD_TTL_MS) {
                    expiredKeys.push(key);
                    continue;
                }
                if (typeof record.text === 'string') {
                    const date = new Date(timestamp).toLocaleString('it-IT');
                    visibleEntries.push(`- [${date}] ${record.text}`);
                }
            }

            const cleanupResults = isAdmin
                ? await Promise.allSettled(expiredKeys.map(key =>
                    localDataRequest(`family_board/${encodeURIComponent(key)}`, { method: 'DELETE' })
                ))
                : [];
            if (cleanupResults.some(result => result.status === 'rejected')) {
                console.error('Pulizia bacheca incompleta: non tutte le note scadute sono state eliminate.');
                appendMessage('System', 'Alcune note scadute della bacheca non sono state eliminate.');
            }
            return visibleEntries;
        }

        async function savePersonality() {
            try {
                await localDataRequest(`memories/${encodeURIComponent(currentUser)}/personality`, {
                    method: 'PUT',
                    body: JSON.stringify(personality)
                });
                return true;
            } catch(error) {
                console.error('Errore salvataggio personalità:', error);
                appendMessage('System', 'Non è stato possibile salvare le preferenze personali.');
                return false;
            }
        }

        async function askGemini(userText, wpm = 130, options = {}) {
            if (isGeminiRequestActive) {
                appendMessage('System', 'Attendi la risposta in corso prima di inviare un altro messaggio.');
                return;
            }

            const injectedMemory = userText.match(/^\s*ricorda\s+a\s+([A-Za-z][A-Za-z0-9]{0,39})\s+(?:di|che)\s+(.+?)\s*[.!?]*\s*$/i);
            if (injectedMemory) {
                if (!isAdmin) {
                    appendMessage('System', 'Solo l’amministratore può inserire ricordi nei profili altrui.');
                    return;
                }
                const targetProfile = injectedMemory[1];
                const instruction = injectedMemory[2].trim();
                if (!instruction) {
                    appendMessage('System', 'Specifica il contenuto del ricordo da inserire.');
                    return;
                }
                isGeminiRequestActive = true;
                appendMessage('User', `"${userText}"`);
                rememberMessage('user', userText);
                renderShortMemory();
                try {
                    await injectMemory({
                        targetProfile,
                        text: `Promemoria per ${targetProfile}: ${instruction}`
                    });
                    const confirmation = `Ricordo inserito nella memoria personale di ${targetProfile}.`;
                    appendMessage('System', confirmation);
                    rememberMessage('model', confirmation);
                    await saveToSession('user', userText);
                    await saveToSession('model', confirmation);
                    renderShortMemory();
                } catch (error) {
                    console.error('Inserimento ricordo admin non riuscito:', error.code || error.message);
                    appendMessage('System', 'Non è stato possibile inserire il ricordo. Verifica i permessi admin.');
                } finally {
                    isGeminiRequestActive = false;
                }
                return;
            }

            isGeminiRequestActive = true;
            let speechDispatched = false;
            if (window.pauseMic) window.pauseMic();
            appendMessage('User', `"${userText}"`);
            await saveToSession('user', userText);
            const requestHistory = geminiHistory.slice(-MAX_HISTORY_MESSAGES);
            rememberMessage('user', userText);
            renderShortMemory();

            // --- Voce in streaming: le frasi complete partono mentre Gemini scrive ancora ---
            let speechQueue = null;
            let spokenChars = 0;
            const onSpeechStart = () => {
                visualizer.className = "jarvis-core speaking";
                if (window.pauseMic) window.pauseMic();
            };
            const onSpeechEnd = () => {
                liveAudioLevel = 0;
                if (window.resumeMic) window.resumeMic();
                else visualizer.className = "jarvis-core";
            };
            const speakWithBrowserFallback = (textToSpeak) => {
                if (!window.speechSynthesis) {
                    onSpeechEnd();
                    return;
                }
                const utterance = new SpeechSynthesisUtterance(textToSpeak);
                utterance.lang = 'it-IT';
                const voices = (availableSpeechVoices && availableSpeechVoices.length)
                    ? availableSpeechVoices
                    : (window.speechSynthesis.getVoices() || []);
                const italianVoice = selectItalianSpeechVoice(voices);
                if (!italianVoice) {
                    console.warn("Nessuna voce italiana disponibile nel browser per fallback TTS.");
                    onSpeechEnd();
                    return;
                }
                utterance.voice = italianVoice;
                utterance.lang = italianVoice.lang;
                utterance.rate = 1;
                utterance.pitch = 0.96;
                utterance.volume = 1;
                utterance.onstart = onSpeechStart;
                utterance.onend = onSpeechEnd;
                utterance.onerror = onSpeechEnd;
                speechSynthesis.speak(utterance);
            };
            const ensureSpeechQueue = () => {
                if (!speechQueue) {
                    speechQueue = createSpeechQueue({
                        speakJarvis,
                        fallbackSpeak: speakWithBrowserFallback,
                        onStart: onSpeechStart,
                        onEnd: onSpeechEnd,
                        onLevel: (lvl) => { liveAudioLevel = lvl; }
                    });
                }
                return speechQueue;
            };
            const hasSpeakableText = (value) => /[\p{L}\p{N}]/u.test(value || '');
            const pushSpeechChunk = (rawChunk) => {
                if (!hasSpeakableText(rawChunk)) return;
                const cleaned = cleanTextForSpeech(rawChunk);
                // Un singolo invio a /api/tts non può superare 450 caratteri: spezza a fine frase/parola.
                let rest = cleaned;
                while (rest.length > 0) {
                    let piece = rest;
                    if (rest.length > 420) {
                        const head = rest.slice(0, 420);
                        const cutAt = Math.max(head.lastIndexOf('. '), head.lastIndexOf('! '), head.lastIndexOf('? '), head.lastIndexOf(', '), head.lastIndexOf(' '));
                        piece = rest.slice(0, cutAt > 120 ? cutAt + 1 : 420);
                    }
                    ensureSpeechQueue().push(piece);
                    speechDispatched = true;
                    rest = rest.slice(piece.length).trim();
                }
            };
            const feedStreamingSpeech = (fullText) => {
                if (isMuted) return;
                // Prima frase quasi subito (>= 40 caratteri), le successive in blocchi più lunghi
                // (>= 140) per ridurre il numero di richieste TTS e rendere l'intonazione più naturale.
                for (;;) {
                    const pending = fullText.slice(spokenChars);
                    if (!pending.trim() || pending.includes('```')) return;
                    const minLen = spokenChars === 0 ? 40 : 140;
                    const boundary = /[.!?…]+["')\]]*(?=\s)|\n+/g;
                    let cut = -1;
                    let match;
                    while ((match = boundary.exec(pending)) !== null) {
                        const end = match.index + match[0].length;
                        if (end >= minLen) { cut = end; break; }
                    }
                    if (cut < 0) return;
                    pushSpeechChunk(pending.slice(0, cut));
                    spokenChars += cut;
                }
            };
            const flushSpeech = (fullText) => {
                if (isMuted) {
                    visualizer.className = "jarvis-core";
                    return;
                }
                pushSpeechChunk(fullText.slice(spokenChars));
                spokenChars = fullText.length;
                if (speechQueue) {
                    speechQueue.finish();
                } else {
                    visualizer.className = "jarvis-core";
                }
            };

            try {
                const lowerText = userText.toLowerCase();
                let systemNote = "";
                const boardEntryMatch = userText.match(/^\s*(?:aggiungi|metti)\s+(?:alla|in)\s+bacheca\s*:?\s*(.+)$/i);

                // 1. Gestione Memoria (Ricorda / Dimentica)
                if (boardEntryMatch) {
                    if (!isAdmin) {
                        appendMessage('System', 'Solo l’amministratore può modificare la bacheca condivisa.');
                        return;
                    }
                    const entryText = boardEntryMatch[1].trim();
                    await localDataRequest('family_board', {
                        method: 'POST',
                        body: JSON.stringify({ text: entryText, timestamp: Date.now(), createdBy: currentUser })
                    });
                    appendMessage('System', 'Nota aggiunta alla bacheca familiare condivisa.');
                } else if (lowerText.includes("dimentica")) {
                    if (lowerText.includes("tutto")) {
                        await localDataRequest(`memories/${encodeURIComponent(currentUser)}/items`, { method: 'DELETE' });
                        appendMessage('System', `Memoria personale di ${currentUser} azzerata.`);
                        systemNote += `\n\n[NOTA DI SISTEMA: Hai appena svuotato tutta la tua memoria permanente su richiesta dell'utente. Confermaglielo.]`;
                    } else {
                        const target = lowerText.replace(/.*dimentica\s*(che\s*|di\s*)?/i, '').trim();
                        const targetWords = target.split(' ').filter(w => w.length > 3);
                        const data = await localDataRequest(`memories/${encodeURIComponent(currentUser)}/items`);
                        
                        if (data) {
                            let bestKey = null; let maxHits = 0; let latestKey = null; let maxTime = 0;
                            for (const [key, mem] of Object.entries(data)) {
                                if (!mem || typeof mem.text !== 'string') continue;
                                if (mem.timestamp > maxTime) { maxTime = mem.timestamp; latestKey = key; }
                                let hits = 0;
                                targetWords.forEach(w => { if(mem.text.toLowerCase().includes(w)) hits++; });
                                if (hits > maxHits) { maxHits = hits; bestKey = key; }
                            }
                            if (lowerText.includes("ultima cosa") || lowerText.includes("ultimo ricordo")) {
                                bestKey = latestKey; maxHits = 1;
                            }
                            if (bestKey && maxHits > 0) {
                                await localDataRequest(`memories/${encodeURIComponent(currentUser)}/items/${encodeURIComponent(bestKey)}`, { method: 'DELETE' });
                                appendMessage('System', 'Ricordo specifico rimosso dal database.');
                                systemNote += `\n\n[NOTA DI SISTEMA: Il database ha appena cancellato un ricordo specifico su richiesta dell'utente. Confermagli di averlo dimenticato.]`;
                            } else {
                                appendMessage('System', 'Nessun ricordo esatto trovato. Prova con "Dimentica tutto" o "Dimentica l\'ultima cosa".');
                            }
                        }
                    }
                } else if (lowerText.includes("ricorda")) {
                    await localDataRequest(`memories/${encodeURIComponent(currentUser)}/items`, {
                        method: 'POST',
                        body: JSON.stringify({ text: userText, timestamp: Date.now() })
                    });
                    appendMessage('System', 'Memoria permanente aggiornata.');
                }
                // --- NUOVO BLOCCO: RICERCA IN ARCHIVIO STORICO ---
                else if (lowerText.includes("cerca in archivio") || lowerText.includes("quando abbiamo parlato di")) {
                    const match = lowerText.match(/(?:cerca in archivio|quando abbiamo parlato di)\s*(?:su|di|che)?\s*(.+)/i);
                    const searchTerm = match ? match[1].trim() : "";
                    
                    if (searchTerm) {
                        appendMessage('System', `Ricerca in archivio per: "${searchTerm}"...`);
                        const data = await localDataRequest(`sessions/${encodeURIComponent(currentUser)}`);
                        let foundLogs = [];
                        
                        if (data) {
                            for (const sessionKey in data) {
                                if (!data[sessionKey]) continue;
                                for (const msgKey in data[sessionKey]) {
                                    const msg = data[sessionKey][msgKey];
                                    if (typeof msg?.text === 'string' && msg.text.toLowerCase().includes(searchTerm)) {
                                        const dateStr = new Date(msg.timestamp).toLocaleDateString('it-IT');
                                        foundLogs.push(`[${dateStr}] ${msg.role}: ${msg.text}`);
                                    }
                                }
                            }
                        }
                        
                        if (foundLogs.length > 0) {
                            const recentFound = foundLogs.slice(-10); // Limite 10 log per non saturare l'API
                            systemNote += `\n\n[NOTA DI SISTEMA: L'utente ha chiesto di cercare nell'archivio storico l'argomento "${searchTerm}". Ecco gli estratti passati trovati nel DB:\n${recentFound.join('\n')}\nRiassumi in modo naturale queste vecchie conversazioni per rispondere all'utente indicando cosa vi eravate detti.]`;
                        } else {
                            systemNote += `\n\n[NOTA DI SISTEMA: L'utente ha chiesto di cercare l'argomento "${searchTerm}" nell'archivio, ma non c'è traccia nel database. Comunicaglielo in modo diretto.]`;
                        }
                    }
                }
                // --- FINE NUOVO BLOCCO ---

                // 2. Intercettazione e Aggiornamento Personalità (solo su richiesta esplicita dell'utente)
                const persMatch = userText.match(/\b(imposta|metti|porta|setta)\b[^.!?\n]{0,30}?\b(sarcasmo|loquacit[aà]|formalit[aà]|ottimismo|simpatia|empatia|ironia)\b\D{0,20}?(\d{1,3})\b/i)
                    || userText.match(/\b(sarcasmo|loquacit[aà]|formalit[aà]|ottimismo|simpatia|empatia|ironia)\b\s*(?:a|al|allo)?\s*(\d{1,3})\s*%?/i);
                if (persMatch) {
                    const hasVerb = persMatch.length === 4;
                    const tratto = (hasVerb ? persMatch[2] : persMatch[1]).toLowerCase();
                    const valore = parseInt(hasVerb ? persMatch[3] : persMatch[2]);
                    if (valore >= 0 && valore <= 100) {
                        if (tratto === 'simpatia') personality.simpatia = valore;
                        else if (tratto === 'empatia') personality.empatia = valore;
                        else if (tratto.startsWith('loquacit')) personality.loquacita = valore;
                        else if (tratto.startsWith('formalit')) personality.formalita = valore;
                        else if (tratto === 'ottimismo') personality.ottimismo = valore;
                        else personality.sarcasmo = valore;
                        syncPersonalityControls();
                        await savePersonality();
                        appendMessage('System', `Parametro ${tratto} aggiornato al ${valore}%.`);
                        systemNote += `\n\n[NOTA DI SISTEMA: L'utente ha appena aggiornato manualmente il tuo parametro di ${tratto} al ${valore}%. Conferma la modifica assumendo immediatamente il nuovo tono nel rispondere.]`;
                    }
                }

                startCPUTracking();
                playSfx('send');
                const payload = {
                    text: userText,
                    history: requestHistory,
                    wpm,
                    context: systemNote,
                    voice: Boolean(options.voice)
                };

                let streamDiv = null;
                let streamedSoFar = '';
                let result;
                if (typeof askJarvisStream === 'function') {
                    try {
                        result = await askJarvisStream(payload, {
                            onDelta: (delta) => {
                                streamedSoFar += delta;
                                if (!streamDiv) {
                                    streamDiv = document.createElement('div');
                                    streamDiv.className = 'message jarvis';
                                    chat.appendChild(streamDiv);
                                }
                                streamDiv.textContent = streamedSoFar;
                                chat.scrollTop = chat.scrollHeight;
                                feedStreamingSpeech(streamedSoFar);
                            }
                        });
                    } catch (streamErr) {
                        if (!streamedSoFar) {
                            result = await askJarvis(payload);
                        } else {
                            throw streamErr;
                        }
                    }
                } else {
                    result = await askJarvis(payload);
                }
                stopCPUTracking();
                playSfx('receive');
                let jarvisText = result.data.text;
                let usage = result.data.usage || {};
                
                // Aggiorna contatore token
                const tokenCounter = document.getElementById('tokenCounter');
                if (tokenCounter && usage.totalTokenCount !== undefined) {
                    let prevTotal = parseInt(tokenCounter.dataset.total || '0');
                    let newTotal = prevTotal + usage.totalTokenCount;
                    tokenCounter.dataset.total = newTotal;
                    tokenCounter.textContent = `Tokens: ${usage.totalTokenCount} / ${newTotal}`;
                }
                
                // Rimuovi eventuali tag [SET_MOOD: ...] residui SENZA sovrascrivere gli slider manuali dell'utente
                const moodMatch = jarvisText.match(/\[SET_MOOD:\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\]/i);
                if (moodMatch) {
                    jarvisText = jarvisText.replace(moodMatch[0], '').trim();
                }

                if (streamDiv) {
                    streamDiv.replaceChildren();
                    if (typeof jarvisText === 'string' && jarvisText.includes('```')) {
                        formatMessageContent(streamDiv, jarvisText);
                    } else {
                        streamDiv.textContent = jarvisText;
                    }
                    chat.scrollTop = chat.scrollHeight;
                } else {
                    appendMessage('J.A.R.V.I.S.', jarvisText);
                }
                rememberMessage('model', jarvisText);
                renderShortMemory();

                // SALVA LA RISPOSTA DI JARVIS SU FIREBASE (Questa è la riga che mancava)
                saveToSession('model', jarvisText);

                // Sincronizza dizionario vocale (eventuali correzioni apprese nella conversazione)
                loadVoiceDictionary().then(() => {
                    if (sidePanel && sidePanel.classList.contains('open')) {
                        renderVoiceDictionaryList();
                        renderMemoryList();
                    }
                }).catch(() => {});

                // Sintesi vocale: le frasi complete sono già partite in streaming (feedStreamingSpeech);
                // qui si accoda solo il resto e si chiude la coda.
                flushSpeech(streamedSoFar || jarvisText);

            } catch (err) {
                if (speechQueue) {
                    speechQueue.cancel();
                    speechQueue = null;
                    speechDispatched = false;
                }
                if (cpuInterval) stopCPUTracking();
                playSfx('error');
                console.error('Errore durante la richiesta a J.A.R.V.I.S.:', err);
                appendMessage('System', `Errore di connessione: ${err.message}`);
            } finally {
                isGeminiRequestActive = false;
                if (!speechDispatched && window.resumeMic) {
                    window.resumeMic();
                }
            }
        }

        // --- SCREEN WAKE LOCK (Mantiene lo schermo attivo su smartphone) ---
        let wakeLockSentinel = null;
        let isManualWakeLockActive = false;
        let isVoiceWakeLockActive = false;
        const wakeLockBtn = document.getElementById('wakeLockBtn');

        function updateWakeLockUi() {
            if (!wakeLockBtn) return;
            const isLocked = Boolean(wakeLockSentinel && !wakeLockSentinel.released);
            if (isLocked) {
                wakeLockBtn.classList.add('wake-active');
                wakeLockBtn.setAttribute('title', 'Schermo sempre attivo: ATTIVO (Tocca per disattivare)');
                wakeLockBtn.setAttribute('aria-label', 'Schermo sempre attivo abilitato');
            } else {
                wakeLockBtn.classList.remove('wake-active');
                wakeLockBtn.setAttribute('title', 'Schermo sempre attivo: DISATTIVATO (Tocca per attivare)');
                wakeLockBtn.setAttribute('aria-label', 'Schermo sempre attivo disabilitato');
            }
        }

        async function acquireWakeLock() {
            if (!('wakeLock' in navigator)) return false;
            try {
                if (!wakeLockSentinel || wakeLockSentinel.released) {
                    wakeLockSentinel = await navigator.wakeLock.request('screen');
                    wakeLockSentinel.addEventListener('release', () => {
                        wakeLockSentinel = null;
                        updateWakeLockUi();
                    });
                }
                updateWakeLockUi();
                return true;
            } catch (err) {
                console.warn('Screen Wake Lock non consentito o errore:', err.message);
                wakeLockSentinel = null;
                updateWakeLockUi();
                return false;
            }
        }

        async function releaseWakeLock(force = false) {
            if (isManualWakeLockActive && !force) return;
            if (wakeLockSentinel) {
                try {
                    await wakeLockSentinel.release();
                } catch (_) {}
                wakeLockSentinel = null;
            }
            updateWakeLockUi();
        }

        async function setVoiceWakeLock(active) {
            isVoiceWakeLockActive = active;
            if (active) {
                await acquireWakeLock();
            } else if (!isManualWakeLockActive) {
                await releaseWakeLock(false);
            }
        }

        if (wakeLockBtn) {
            wakeLockBtn.addEventListener('click', async () => {
                if (!('wakeLock' in navigator)) {
                    appendMessage('System', 'L’API Screen Wake Lock non è supportata da questo browser. Usa le impostazioni del telefono per mantenere lo schermo acceso.');
                    return;
                }
                if (wakeLockSentinel && !wakeLockSentinel.released) {
                    isManualWakeLockActive = false;
                    isVoiceWakeLockActive = false;
                    await releaseWakeLock(true);
                    appendMessage('System', '📱 Schermo sempre attivo: disattivato.');
                } else {
                    const ok = await acquireWakeLock();
                    if (ok) {
                        isManualWakeLockActive = true;
                        appendMessage('System', '📱 Schermo sempre attivo: attivato (lo schermo del telefono rimarrà acceso).');
                    } else {
                        appendMessage('System', 'Impossibile attivare il blocco schermo sul dispositivo.');
                    }
                }
            });
        }

        document.addEventListener('visibilitychange', async () => {
            if (document.visibilityState === 'visible') {
                if (isManualWakeLockActive || isVoiceWakeLockActive) {
                    await acquireWakeLock();
                }
            }
        });

        window.addEventListener('pagehide', () => {
            releaseWakeLock(true);
        });

        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        {
            const recognition = SpeechRecognition ? new SpeechRecognition() : null;
            if (recognition) {
                recognition.lang = 'it-IT';
                recognition.continuous = true;
                recognition.interimResults = false;
            }

            let activeMicMode = null; // 'WAKE' o 'CONT'
            let state = 'PASSIVE';
            let silenceTimer = null;
            let commandBuffer = "";
            let speechStartTime = 0;
            let isMicPaused = false;
            let isRecognitionActive = false;
            let isRecognitionStarting = false;
            let micCommandGeneration = 0;
            let useServerStt = typeof transcribeAudio === 'function' || !recognition;

            function updateMicButtonsUi() {
                if (activeMicMode === 'WAKE') {
                    micBtn.classList.add('recording');
                    micBtn.innerText = "Standby (Stop)";
                    chatBtn.classList.remove('recording');
                    chatBtn.innerText = "Conversazione Libera";
                } else if (activeMicMode === 'CONT') {
                    chatBtn.classList.add('recording');
                    chatBtn.innerText = "Ascolto (Stop)";
                    micBtn.classList.remove('recording');
                    micBtn.innerText = "Modalità J.A.R.V.I.S.";
                    if (!isMicPaused) visualizer.className = "jarvis-core listening";
                } else {
                    micBtn.classList.remove('recording');
                    micBtn.innerText = "Modalità J.A.R.V.I.S.";
                    chatBtn.classList.remove('recording');
                    chatBtn.innerText = "Conversazione Libera";
                    if (!isNeuralSpeaking() && !(window.speechSynthesis && speechSynthesis.speaking)) {
                        visualizer.className = "jarvis-core";
                    }
                }
            }

            function handleIncomingTranscript(transcript, customDurationSec = null, voiceProfile = null) {
                if (isMicPaused) return;
                const cleaned = (transcript || '').trim();
                if (!cleaned) return;
                if (voiceProfile) lastVoiceProfile = voiceProfile;
                const lowerTranscript = cleaned.toLowerCase();

                if (activeMicMode === 'WAKE' && state === 'PASSIVE') {
                    if (lowerTranscript.includes("jarvis")) {
                        state = 'ACTIVE';
                        playSfx('wake');
                        visualizer.className = "jarvis-core listening";

                        commandBuffer = cleaned;
                        speechStartTime = Date.now() - (customDurationSec ? customDurationSec * 1000 : 0);
                        clearTimeout(silenceTimer);
                        const words = cleaned.split(/\s+/).length;
                        const wakeWait = useServerStt ? (words > 2 ? 80 : 3200) : 5000;
                        silenceTimer = setTimeout(finalizeCommand, wakeWait);
                    }
                } else if (state === 'ACTIVE') {
                    if (commandBuffer.length === 0) {
                        speechStartTime = Date.now() - (customDurationSec ? customDurationSec * 1000 : 0);
                    }
                    commandBuffer += " " + cleaned;
                    clearTimeout(silenceTimer);
                    const timeout = useServerStt ? 80 : (activeMicMode === 'CONT' ? 3000 : 5000);
                    silenceTimer = setTimeout(finalizeCommand, timeout);
                }
            }

            function reportMicError(errorCode) {
                playSfx('error');
                const messages = {
                    'not-allowed': 'Accesso al microfono negato. Su Chrome tocca l’icona del lucchetto (o delle impostazioni sito) accanto all’indirizzo in alto → Autorizzazioni → Microfono → Consenti, poi ricarica la pagina.',
                    'service-not-allowed': 'Il servizio di riconoscimento vocale non è autorizzato.',
                    'audio-capture': 'Nessun microfono disponibile o accessibile su questo dispositivo.',
                    'network': 'Il riconoscimento vocale richiede una connessione o un servizio di rete.',
                    'language-not-supported': 'Il riconoscimento vocale in italiano non è disponibile.'
                };
                activeMicMode = null;
                state = 'PASSIVE';
                clearTimeout(silenceTimer);
                setVoiceWakeLock(false);
                updateMicButtonsUi();
                appendMessage('System', messages[errorCode] || 'Il riconoscimento vocale si è interrotto. Controlla il microfono e riprova.');
            }

            const serverRecognizer = createServerVoiceRecognizer({
                transcribeAudio,
                onTranscript: (text, durationSec, voiceProfile) => handleIncomingTranscript(text, durationSec, voiceProfile),
                onError: (code) => {
                    if (code === 'audio-capture' && recognition && useServerStt) {
                        useServerStt = false;
                        startRecognition();
                        return;
                    }
                    reportMicError(code);
                },
                onStart: () => updateMicButtonsUi(),
                onEnd: () => updateMicButtonsUi(),
                onLevel: (lvl) => { liveAudioLevel = lvl; },
                onTranscribing: (active) => {
                    if (!cpuContainer || !cpuLabel || !cpuBar) return;
                    if (active) {
                        cpuContainer.classList.add('active');
                        cpuLabel.innerText = 'TRASCRIZIONE VOCALE...';
                        cpuBar.style.width = '45%';
                    } else if (!isGeminiRequestActive) {
                        cpuContainer.classList.remove('active');
                        cpuBar.style.width = '0%';
                    }
                }
            });

            function finalizeCommand() {
                if (commandBuffer.trim().length > 0) {
                    let durationSeconds = (Date.now() - speechStartTime) / 1000;
                    let wordsCount = commandBuffer.trim().split(/\s+/).length;
                    let wpm = durationSeconds > 0 ? (wordsCount / durationSeconds) * 60 : 130;
                    const formattedCommand = formatSpokenTranscript(
                        commandBuffer.trim(),
                        voiceDictionary ? voiceDictionary.replacements : {}
                    );
                    lastVoiceProfile = null;
                    askGemini(formattedCommand || commandBuffer.trim(), wpm, {
                        voice: true
                    });
                }
                commandBuffer = "";
                
                if (activeMicMode === 'WAKE') {
                    state = 'PASSIVE';
                    if (!isNeuralSpeaking() && !(window.speechSynthesis && speechSynthesis.speaking)) {
                        visualizer.className = "jarvis-core";
                    }
                } else if (activeMicMode === 'CONT') {
                    state = 'ACTIVE';
                }
            }

            window.pauseMic = () => {
                isMicPaused = true;
                if (useServerStt) {
                    serverRecognizer.setPaused(true);
                } else if (recognition && (isRecognitionActive || isRecognitionStarting)) {
                    try {
                        recognition.abort();
                    } catch (error) {
                        console.error('Pausa microfono non riuscita:', error.message);
                    }
                }
            };
            
            window.resumeMic = () => {
                isMicPaused = false;
                if (activeMicMode === 'CONT') visualizer.className = "jarvis-core listening";
                else visualizer.className = "jarvis-core";
                if (useServerStt) {
                    serverRecognizer.setPaused(false);
                } else {
                    startRecognition();
                }
            };

            if (recognition) {
                recognition.onstart = () => {
                    isRecognitionActive = true;
                    isRecognitionStarting = false;
                    updateMicButtonsUi();
                };

                recognition.onend = () => {
                    isRecognitionActive = false;
                    isRecognitionStarting = false;
                    if (activeMicMode && !isMicPaused && !useServerStt) {
                        window.setTimeout(startRecognition, 200);
                    } else if (!activeMicMode) {
                        updateMicButtonsUi();
                    }
                };

                recognition.onerror = (event) => {
                    isRecognitionStarting = false;
                    if (event.error === 'no-speech' || event.error === 'aborted') return;
                    if (
                        (event.error === 'network' || event.error === 'service-not-allowed' || event.error === 'language-not-supported')
                        && typeof transcribeAudio === 'function'
                    ) {
                        useServerStt = true;
                        try { recognition.abort(); } catch {}
                        appendMessage('System', 'Riconoscimento vocale del browser non disponibile: attivo la trascrizione vocale diretta tramite il server J.A.R.V.I.S.');
                        serverRecognizer.start();
                        return;
                    }
                    if (isRecognitionActive) {
                        try { recognition.abort(); } catch {}
                    }
                    reportMicError(event.error);
                };

                recognition.onresult = (event) => {
                    const current = event.resultIndex;
                    const transcript = event.results[current][0].transcript.trim();
                    handleIncomingTranscript(transcript);
                };
            }

            function startRecognition() {
                if (!activeMicMode || isMicPaused) return;
                if (useServerStt) {
                    serverRecognizer.start();
                    return;
                }
                if (isRecognitionActive || isRecognitionStarting) return;
                isRecognitionStarting = true;
                try {
                    recognition.start();
                } catch (error) {
                    isRecognitionStarting = false;
                    if (typeof transcribeAudio === 'function') {
                        useServerStt = true;
                        serverRecognizer.start();
                        return;
                    }
                    reportMicError('audio-capture');
                }
            }

            function stopMic() {
                micCommandGeneration++;
                activeMicMode = null;
                state = 'PASSIVE';
                isMicPaused = false;
                clearTimeout(silenceTimer);
                setVoiceWakeLock(false);
                serverRecognizer.stop();
                if (recognition && (isRecognitionActive || isRecognitionStarting)) {
                    try {
                        recognition.stop();
                    } catch (error) {
                        isRecognitionActive = false;
                        isRecognitionStarting = false;
                        console.error('Arresto microfono non riuscito:', error.message);
                    }
                }
                updateMicButtonsUi();
            }

            function toggleMicMode(mode) {
                if (activeMicMode === mode) {
                    stopMic();
                    return;
                }
                stopMic();
                activeMicMode = mode;
                state = mode === 'CONT' ? 'ACTIVE' : 'PASSIVE';
                playSfx('wake');
                setVoiceWakeLock(true);
                startRecognition();
            }

            micBtn.addEventListener('click', () => {
                toggleMicMode('WAKE');
            });

            chatBtn.addEventListener('click', () => {
                toggleMicMode('CONT');
            });

            // Barge-in cliccando sull'ologramma
            visualizer.addEventListener('click', () => {
                if (isNeuralSpeaking() || (window.speechSynthesis && speechSynthesis.speaking)) {
                    stopNeuralSpeech();
                    if (window.speechSynthesis) speechSynthesis.cancel();
                    appendMessage('System', '[Barge-in] Hai interrotto J.A.R.V.I.S..');
                    if (window.resumeMic) window.resumeMic();
                }
            });
        }

        // --- RECUPERO STORICO RECENTE ---
        async function loadRecentHistory() {
            const requestedUser = currentUser;
            try {
                const data = await localDataRequest(`sessions/${encodeURIComponent(requestedUser)}`);
                if (!data) return;

                let allMessages = [];
                for (const sessionKey in data) {
                    const session = data[sessionKey];
                    for (const msgKey in session) {
                        const message = session[msgKey];
                        if (message && typeof message.text === 'string' &&
                            (message.role === 'user' || message.role === 'model')) {
                            allMessages.push(message);
                        }
                    }
                }

                allMessages.sort((a, b) => a.timestamp - b.timestamp);
                const recentMessages = allMessages.slice(-MAX_HISTORY_MESSAGES);
                recentMessages.forEach(msg => {
                    rememberMessage(msg.role, msg.text);
                });
                
                renderShortMemory();
                console.log('Memoria a breve termine sincronizzata.');
            } catch (e) {
                console.error("Errore caricamento storico:", e);
                appendMessage('System', 'Impossibile sincronizzare la cronologia di questo profilo.');
            }
        }
        
        async function initializeProfile() {
            try {
                await Promise.all([loadPersonalityForCurrentUser(), loadFamilyBoard(), loadVoiceDictionary(), refreshActivePdfBanner()]);
                await loadRecentHistory();
            } catch (error) {
                console.error('Errore inizializzazione profilo:', error);
                appendMessage('System', 'Non è stato possibile caricare i dati del profilo.');
            }
        }

        if (document.readyState === 'complete') {
            initializeProfile();
        } else {
            window.addEventListener('load', initializeProfile, { once: true });
        }
