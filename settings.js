const statusBanner = document.getElementById('statusBanner');
const profileBadge = document.getElementById('profileBadge');

const pdfUploadInput = document.getElementById('pdfUploadInput');
const pdfUploadStatus = document.getElementById('pdfUploadStatus');
const pdfList = document.getElementById('pdfList');

const sarcSlider = document.getElementById('sarcSlider');
const verbSlider = document.getElementById('verbSlider');
const formSlider = document.getElementById('formSlider');
const optSlider = document.getElementById('optSlider');
const sarcVal = document.getElementById('sarcVal');
const verbVal = document.getElementById('verbVal');
const formVal = document.getElementById('formVal');
const optVal = document.getElementById('optVal');
const persSavedStatus = document.getElementById('persSavedStatus');

const voiceDictForm = document.getElementById('voiceDictForm');
const voiceDictWrongInput = document.getElementById('voiceDictWrongInput');
const voiceDictRightInput = document.getElementById('voiceDictRightInput');
const voiceDictList = document.getElementById('voiceDictList');

const memoryForm = document.getElementById('memoryForm');
const newMemoryInput = document.getElementById('newMemoryInput');
const memoryList = document.getElementById('memoryList');
const shortMemoryList = document.getElementById('shortMemoryList');

let currentProfile = 'David';

async function apiJson(url, options = {}) {
    const response = await fetch(url, {
        credentials: 'same-origin',
        cache: 'no-store',
        ...options,
        headers: {
            Accept: 'application/json',
            ...(options.body && typeof options.body === 'string' ? { 'Content-Type': 'application/json' } : {}),
            ...(options.headers || {})
        }
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.error || `Errore HTTP ${response.status}`);
    }
    return data;
}

async function localDataRequest(path, method = 'GET', body = undefined) {
    const result = await apiJson('/api/data', {
        method: 'POST',
        body: JSON.stringify({ path, method, body })
    });
    return result.data;
}

function formatBytes(bytes) {
    if (!bytes || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDate(ms) {
    if (!ms) return '';
    try {
        return new Date(ms).toLocaleString('it-IT', {
            day: '2-digit',
            month: '2-digit',
            year: 'numeric',
            hour: '2-digit',
            minute: '2-digit'
        });
    } catch {
        return '';
    }
}

// --- 1. CASSAFORTE PDF ---
function renderPdfs(payload) {
    pdfList.replaceChildren();
    const docs = (payload && Array.isArray(payload.documents)) ? payload.documents : [];
    if (!docs.length) {
        const empty = document.createElement('p');
        empty.className = 'muted';
        empty.textContent = 'Nessun PDF salvato nella cassaforte locale. Tocca "+ Carica PDF" per aggiungere il primo documento.';
        pdfList.append(empty);
        return;
    }

    for (const doc of docs) {
        const card = document.createElement('article');
        card.className = `pdf-card${doc.active ? ' active-pdf' : ''}`;

        const topRow = document.createElement('div');
        topRow.className = 'pdf-top-row';

        const title = document.createElement('span');
        title.className = 'pdf-title';
        title.textContent = `📄 ${doc.filename}${doc.active ? ' · [ATTIVO IN CHAT]' : ''}`;

        const meta = document.createElement('span');
        meta.className = 'pdf-meta';
        meta.textContent = `${formatBytes(doc.sizeBytes)} · ${formatDate(doc.uploadedAt)}`;

        topRow.append(title, meta);

        const summary = document.createElement('p');
        summary.className = 'pdf-summary';
        summary.textContent = doc.summary || doc.preview || 'Documento salvato in locale.';

        const actions = document.createElement('div');
        actions.className = 'pdf-actions';

        const toggleBtn = document.createElement('button');
        toggleBtn.type = 'button';
        toggleBtn.className = `btn btn-small${doc.active ? ' btn-primary' : ''}`;
        toggleBtn.textContent = doc.active ? '✓ Attivo per le domande' : 'Usa come PDF attivo';
        toggleBtn.addEventListener('click', async () => {
            try {
                const updated = await apiJson('/api/pdfs', {
                    method: 'POST',
                    body: JSON.stringify({
                        action: 'set_active',
                        id: doc.active ? '' : doc.id
                    })
                });
                renderPdfs(updated);
            } catch (err) {
                statusBanner.textContent = `Errore PDF: ${err.message}`;
            }
        });

        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'btn btn-danger';
        delBtn.textContent = 'Elimina';
        delBtn.addEventListener('click', async () => {
            try {
                const updated = await apiJson('/api/pdfs', {
                    method: 'POST',
                    body: JSON.stringify({ action: 'delete', id: doc.id })
                });
                renderPdfs(updated);
            } catch (err) {
                statusBanner.textContent = `Errore eliminazione PDF: ${err.message}`;
            }
        });

        actions.append(toggleBtn, delBtn);
        card.append(topRow, summary, actions);
        pdfList.append(card);
    }
}

pdfUploadInput.addEventListener('change', async () => {
    const file = pdfUploadInput.files && pdfUploadInput.files[0];
    if (!file) return;
    pdfUploadStatus.hidden = false;
    pdfUploadStatus.textContent = `⏳ Salvataggio e analisi locale di "${file.name}" in corso sul Mac mini…`;
    try {
        const buffer = await file.arrayBuffer();
        const updated = await apiJson('/api/pdfs', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/pdf',
                'X-Filename': encodeURIComponent(file.name)
            },
            body: buffer
        });
        renderPdfs(updated);
        pdfUploadStatus.textContent = `✅ "${file.name}" salvato nella cassaforte locale del Mac mini e pronto per J.A.R.V.I.S.!`;
    } catch (err) {
        pdfUploadStatus.textContent = `❌ Impossibile caricare il PDF: ${err.message}`;
    } finally {
        pdfUploadInput.value = '';
    }
});

// --- 2. PERSONALITÀ ---
function syncSliderLabels() {
    sarcVal.textContent = sarcSlider.value;
    verbVal.textContent = verbSlider.value;
    formVal.textContent = formSlider.value;
    optVal.textContent = optSlider.value;
}

let storedPersonality = {};

async function savePersonality() {
    syncSliderLabels();
    try {
        storedPersonality = {
            ...storedPersonality,
            sarcasmo: parseInt(sarcSlider.value, 10),
            loquacita: parseInt(verbSlider.value, 10),
            formalita: parseInt(formSlider.value, 10),
            ottimismo: parseInt(optSlider.value, 10)
        };
        await localDataRequest(`memories/${encodeURIComponent(currentProfile)}/personality`, 'PUT', storedPersonality);
        persSavedStatus.textContent = '✓ Preferenze personalità salvate sul Mac mini.';
    } catch (err) {
        persSavedStatus.textContent = `Errore salvataggio: ${err.message}`;
    }
}

[sarcSlider, verbSlider, formSlider, optSlider].forEach((slider) => {
    slider.addEventListener('input', syncSliderLabels);
    slider.addEventListener('change', savePersonality);
});

// --- 3. DIZIONARIO VOCALE ---
function renderVoiceDict(dict) {
    voiceDictList.replaceChildren();
    const replacements = (dict && dict.replacements) ? dict.replacements : {};
    const entries = Object.entries(replacements);
    if (!entries.length) {
        const li = document.createElement('li');
        li.textContent = 'Nessuna correzione personalizzata.';
        voiceDictList.append(li);
        return;
    }
    for (const [wrong, right] of entries) {
        const li = document.createElement('li');
        const span = document.createElement('span');
        span.textContent = `"${wrong}" ➔ "${right}"`;
        const del = document.createElement('button');
        del.type = 'button';
        del.className = 'btn btn-danger';
        del.textContent = 'X';
        del.addEventListener('click', async () => {
            const updated = await apiJson('/api/voice-dictionary', {
                method: 'POST',
                body: JSON.stringify({ action: 'delete', wrong })
            });
            renderVoiceDict(updated);
        });
        li.append(span, del);
        voiceDictList.append(li);
    }
}

voiceDictForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const wrong = voiceDictWrongInput.value.trim();
    const right = voiceDictRightInput.value.trim();
    if (!wrong || !right) return;
    try {
        const updated = await apiJson('/api/voice-dictionary', {
            method: 'POST',
            body: JSON.stringify({ action: 'add', wrong, right })
        });
        voiceDictWrongInput.value = '';
        voiceDictRightInput.value = '';
        renderVoiceDict(updated);
    } catch (err) {
        statusBanner.textContent = `Errore dizionario vocale: ${err.message}`;
    }
});

// --- 4. CASSETTO MEMORIA ---
function renderMemories(itemsObj) {
    memoryList.replaceChildren();
    const entries = Object.entries(itemsObj || {}).sort(
        (a, b) => ((b[1] && b[1].timestamp) || 0) - ((a[1] && a[1].timestamp) || 0)
    );
    if (!entries.length) {
        const li = document.createElement('li');
        li.textContent = 'Nessun ricordo permanente salvato.';
        memoryList.append(li);
        return;
    }
    for (const [key, item] of entries) {
        if (!item || typeof item.text !== 'string') continue;
        const li = document.createElement('li');
        const span = document.createElement('span');
        span.textContent = item.text;
        const del = document.createElement('button');
        del.type = 'button';
        del.className = 'btn btn-danger';
        del.textContent = 'X';
        del.addEventListener('click', async () => {
            await localDataRequest(`memories/${encodeURIComponent(currentProfile)}/items/${encodeURIComponent(key)}`, 'DELETE');
            const refreshed = await localDataRequest(`memories/${encodeURIComponent(currentProfile)}/items`);
            renderMemories(refreshed);
        });
        li.append(span, del);
        memoryList.append(li);
    }
}

memoryForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = newMemoryInput.value.trim();
    if (!text) return;
    try {
        await localDataRequest(`memories/${encodeURIComponent(currentProfile)}/items`, 'POST', {
            text,
            timestamp: Date.now()
        });
        newMemoryInput.value = '';
        const refreshed = await localDataRequest(`memories/${encodeURIComponent(currentProfile)}/items`);
        renderMemories(refreshed);
    } catch (err) {
        statusBanner.textContent = `Errore salvataggio ricordo: ${err.message}`;
    }
});

// --- 5. MEMORIA BREVE ---
function renderShortMemory(sessionsObj) {
    shortMemoryList.replaceChildren();
    const all = [];
    for (const sKey in (sessionsObj || {})) {
        const sess = sessionsObj[sKey];
        for (const mKey in (sess || {})) {
            const msg = sess[mKey];
            if (msg && typeof msg.text === 'string') {
                all.push(msg);
            }
        }
    }
    all.sort((a, b) => (a.timestamp || 0) - (b.timestamp || 0));
    const recent = all.slice(-10);
    if (!recent.length) {
        const li = document.createElement('li');
        li.textContent = 'Nessuno scambio recente.';
        shortMemoryList.append(li);
        return;
    }
    for (const msg of recent) {
        const li = document.createElement('li');
        const who = msg.role === 'user' ? 'Tu' : 'Jarvis';
        li.textContent = `${who}: ${msg.text.slice(0, 140)}${msg.text.length > 140 ? '…' : ''}`;
        shortMemoryList.append(li);
    }
}

async function initSettingsPage() {
    try {
        const status = await apiJson('/api/status');
        if (!status.profile) {
            window.location.href = '/';
            return;
        }
        currentProfile = status.profile;
        profileBadge.textContent = `Profilo: ${currentProfile}`;

        const [pdfs, dict, pers, mems, sessions] = await Promise.all([
            apiJson('/api/pdfs'),
            apiJson('/api/voice-dictionary'),
            localDataRequest(`memories/${encodeURIComponent(currentProfile)}/personality`),
            localDataRequest(`memories/${encodeURIComponent(currentProfile)}/items`),
            localDataRequest(`sessions/${encodeURIComponent(currentProfile)}`)
        ]);

        renderPdfs(pdfs);
        renderVoiceDict(dict);
        if (pers && typeof pers === 'object') {
            storedPersonality = { ...pers };
            sarcSlider.value = pers.sarcasmo ?? 50;
            verbSlider.value = pers.loquacita ?? 50;
            formSlider.value = pers.formalita ?? 50;
            optSlider.value = pers.ottimismo ?? 50;
            syncSliderLabels();
        }
        renderMemories(mems);
        renderShortMemory(sessions);
        statusBanner.textContent = 'Pannello sincronizzato con il Mac mini.';
    } catch (err) {
        statusBanner.textContent = `Impossibile caricare il pannello: ${err.message}`;
    }
}

initSettingsPage();
