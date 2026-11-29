const gate = document.getElementById('authGate');
const appRoot = document.getElementById('appRoot');
const status = document.getElementById('authStatus');
const signInForm = document.getElementById('signInForm');
const setupForm = document.getElementById('setupForm');
const signInButton = document.getElementById('signInButton');

function showStatus(message) {
  status.textContent = message;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...options.headers,
      ...(options.body ? { 'Content-Type': 'application/json' } : {})
    }
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(result.error || `Server locale: HTTP ${response.status}`);
  }
  return result;
}

function showLogin() {
  appRoot.hidden = true;
  gate.hidden = false;
  setupForm.hidden = true;
  signInForm.hidden = false;
}

function openApp(profile) {
  gate.hidden = true;
  appRoot.hidden = false;

  const localDataRequest = async (path, options = {}) => {
    const result = await api('/api/data', {
      method: 'POST',
      body: JSON.stringify({
        path,
        method: options.method || 'GET',
        body: options.body ? JSON.parse(options.body) : undefined
      })
    });
    return result.data;
  };

  const askJarvis = (data) => api('/api/ask', {
    method: 'POST',
    body: JSON.stringify(data)
  }).then((data) => ({ data }));

  const askJarvisStream = async (data, { onDelta } = {}) => {
    const response = await fetch('/api/ask-stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!response.ok) {
      const errJson = await response.json().catch(() => ({}));
      throw new Error(errJson.error || `Server locale: HTTP ${response.status}`);
    }
    if (!response.body || typeof response.body.getReader !== 'function') {
      return askJarvis(data);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalPayload = null;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let sepIndex;
      while ((sepIndex = buffer.indexOf('\n\n')) !== -1) {
        const rawBlock = buffer.slice(0, sepIndex);
        buffer = buffer.slice(sepIndex + 2);
        let eventName = 'message';
        let dataLine = '';
        for (const line of rawBlock.split('\n')) {
          if (line.startsWith('event:')) eventName = line.slice(6).trim();
          else if (line.startsWith('data:')) dataLine += line.slice(5).trim();
        }
        if (!dataLine) continue;
        let parsed;
        try {
          parsed = JSON.parse(dataLine);
        } catch {
          continue;
        }
        if (eventName === 'delta' && typeof parsed.text === 'string' && onDelta) {
          onDelta(parsed.text);
        } else if (eventName === 'done') {
          finalPayload = parsed;
        } else if (eventName === 'error') {
          throw new Error(parsed.error || 'Errore durante lo streaming della risposta.');
        }
      }
    }
    if (!finalPayload) {
      throw new Error('Risposta incompleta dal server locale.');
    }
    return { data: finalPayload };
  };

  const speakJarvis = async (text) => {
    const response = await fetch('/api/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text })
    });
    if (!response.ok) {
      const errJson = await response.json().catch(() => ({}));
      throw new Error(errJson.error || `TTS HTTP ${response.status}`);
    }
    return response.arrayBuffer();
  };

  const transcribeAudio = async (wavBuffer) => {
    const response = await fetch('/api/transcribe', {
      method: 'POST',
      headers: { 'Content-Type': 'audio/wav' },
      body: wavBuffer
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(result.error || `Trascrizione HTTP ${response.status}`);
    }
    return {
      text: typeof result.text === 'string' ? result.text : '',
      voiceProfile: result.voiceProfile || null
    };
  };

  window.jarvisServices = Object.freeze({
    profile,
    isAdmin: true,
    localDataRequest,
    askJarvis,
    askJarvisStream,
    speakJarvis,
    transcribeAudio,
    apiGet: (path) => api(path),
    apiPost: (path, payload) => api(path, {
      method: 'POST',
      body: JSON.stringify(payload)
    }),
    getPdfs: () => api('/api/pdfs'),
    updatePdfs: (payload) => api('/api/pdfs', {
      method: 'POST',
      body: JSON.stringify(payload)
    }),
    getVoiceDictionary: () => api('/api/voice-dictionary'),
    updateVoiceDictionary: (payload) => api('/api/voice-dictionary', {
      method: 'POST',
      body: JSON.stringify(payload)
    }),
    injectMemory: ({ targetProfile, text }) => api('/api/inject-memory', {
      method: 'POST',
      body: JSON.stringify({ targetProfile, text })
    }),
    signOut: () => api('/api/logout', { method: 'POST' })
  });

  import('./app.js?v=2.4').catch((error) => {
    console.error('Avvio interfaccia non riuscito:', error.message);
    showLogin();
    showStatus('Impossibile avviare l’interfaccia. Ricarica la pagina e riprova.');
  });
}

async function initialize() {
  try {
    const state = await api('/api/status');
    if (state.profile) {
      openApp(state.profile);
      return;
    }
    showLogin();
    if (!state.initialized) {
      signInForm.hidden = true;
      setupForm.hidden = false;
      showStatus('Prima configurazione: crea l’account amministratore locale.');
    } else {
      signInForm.hidden = false;
      showStatus('Accedi al database locale di J.A.R.V.I.S.');
    }
  } catch (error) {
    showLogin();
    showStatus('Server locale non raggiungibile. Avvia J.A.R.V.I.S. con Start-Jarvis.ps1.');
    console.error('Collegamento al server locale non riuscito:', error.message);
  }
}

signInForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  signInButton.disabled = true;
  showStatus('Verifica dell’account locale...');
  try {
    const email = document.getElementById('emailInput').value.trim();
    const password = document.getElementById('passwordInput').value;
    const result = await api('/api/login', {
      method: 'POST',
      body: JSON.stringify({ email, password })
    });
    document.getElementById('passwordInput').value = '';
    openApp(result.profile);
  } catch (error) {
    document.getElementById('passwordInput').value = '';
    showStatus(error.message);
  } finally {
    signInButton.disabled = false;
  }
});

setupForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const submit = document.getElementById('setupButton');
  const password = document.getElementById('setupPassword').value;
  const confirmation = document.getElementById('setupPasswordConfirm').value;
  if (password !== confirmation) {
    showStatus('Le due password non coincidono.');
    return;
  }
  submit.disabled = true;
  showStatus('Creazione dell’account amministratore...');
  try {
    const result = await api('/api/setup', {
      method: 'POST',
      body: JSON.stringify({
        email: document.getElementById('setupEmail').value.trim(),
        profile: document.getElementById('setupProfile').value.trim(),
        password
      })
    });
    document.getElementById('setupPassword').value = '';
    document.getElementById('setupPasswordConfirm').value = '';
    openApp(result.profile);
  } catch (error) {
    showStatus(error.message);
  } finally {
    submit.disabled = false;
  }
});

document.getElementById('mfaBtn').hidden = true;
initialize();
