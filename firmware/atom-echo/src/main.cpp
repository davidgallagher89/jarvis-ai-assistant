// ============================================================================
// J.A.R.V.I.S. 2.0 — Firmware satellite vocale per M5Stack ATOM Echo
// Hardware: ESP32-PICO-D4, Microfono PDM SPM1423, Speaker I2S NS4168,
//           Pulsante GPIO39, LED RGB SK6812 GPIO27.
//
// Funzionalità rete:
// - Multi-WiFi automatico: prova in autonomia tutte le reti salvate in NVS
//   (Preferences) più le reti predefinite in config.h (Casa + Hotspot).
// - Portale Captive Wi-Fi integrato ("JARVIS-ATOM-SETUP" su 192.168.4.1):
//   * Attivabile tenendo premuto il pulsante per 3s all'accensione (o mentre
//     il LED blu cerca il Wi-Fi), oppure con 3 clic rapidi da pronto!
//   * Si apre anche in automatico se nessuna rete nota risponde entro 22s.
// - Auto-discovery server J.A.R.V.I.S.: cerca prima il Mac mini (a casa),
//   poi il MacBook Pro (fuori casa su hotspot), oppure un host custom salvato
//   dal portale web.
//
// NOTA HARDWARE FONDAMENTALE:
// Sul M5Stack ATOM Echo il pin GPIO33 (LRCK/CLK) è condiviso fisicamente tra
// il microfono PDM (SPM1423) e l'amplificatore I2S dello speaker (NS4168).
// Perciò il driver I2S_NUM_0 viene disinstallato e reinstallato ad ogni
// cambio di direzione (registrazione PDM RX 16 kHz <-> riproduzione TX 24 kHz).
// ============================================================================

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Adafruit_NeoPixel.h>
#include <driver/i2s.h>

#if __has_include("config.h")
#include "config.h"
#else
#include "config.example.h"
#endif

#ifndef WIFI_SSID_2
#define WIFI_SSID_2 ""
#endif
#ifndef WIFI_PASSWORD_2
#define WIFI_PASSWORD_2 ""
#endif
#ifndef JARVIS_MDNS_NAME
#define JARVIS_MDNS_NAME ""
#endif
#ifndef JARVIS_FALLBACK_MDNS_NAME
#define JARVIS_FALLBACK_MDNS_NAME ""
#endif
#ifndef JARVIS_FALLBACK_HOST
#define JARVIS_FALLBACK_HOST ""
#endif

// Pinout ufficiale M5Stack ATOM Echo
static constexpr int PIN_BTN          = 39; // Pulsante frontale (attivo BASSO)
static constexpr int PIN_LED          = 27; // LED RGB SK6812
static constexpr int PIN_I2S_BCK      = 19; // Bit Clock speaker NS4168
static constexpr int PIN_I2S_LRCK_CLK = 33; // Word Select speaker / Clock mic PDM (condiviso)
static constexpr int PIN_I2S_DOUT     = 22; // Data Out speaker NS4168
static constexpr int PIN_PDM_DIN      = 23; // Data In microfono SPM1423

// Parametri audio secondo contratto API J.A.R.V.I.S.
static constexpr uint32_t MIC_SAMPLE_RATE = 16000;
static constexpr uint32_t SPK_SAMPLE_RATE = 24000;
static constexpr size_t   CHUNK_SAMPLES   = 1024;
static constexpr size_t   CHUNK_BYTES     = CHUNK_SAMPLES * sizeof(int16_t);
static constexpr uint32_t MIN_PRESS_MS    = 300;
static constexpr uint32_t MAX_RECORD_MS   = 12000;
static constexpr size_t   PREROLL_CHUNKS  = 6; // ~0.38s a 16 kHz

// Parametri Multi-WiFi e Portale Setup
static constexpr size_t      MAX_NVS_NETWORKS       = 6;
static constexpr size_t      MAX_TOTAL_NETWORKS     = 8;
static constexpr const char* SETUP_AP_SSID          = "JARVIS-ATOM-SETUP";
static constexpr const char* NVS_NAMESPACE          = "jarvis_wifi";
static constexpr uint32_t    PORTAL_MANUAL_TIMEOUT  = 300000; // 5 minuti
static constexpr uint32_t    PORTAL_AUTO_TIMEOUT    = 180000; // 3 minuti poi ritenta reti note
static constexpr uint32_t    TRIPLE_TAP_WINDOW_MS   = 1800;

struct WifiCred {
    String ssid;
    String pass;
    bool fromNvs;
};

enum class JarvisState {
    WIFI_CONNECTING,
    SETUP_PORTAL,
    READY,
    RECORDING,
    PROCESSING,
    SPEAKING,
    ERROR_STATE
};

enum class AudioMode {
    NONE,
    MIC_RX_PDM,
    SPK_TX_I2S
};

static Adafruit_NeoPixel led(1, PIN_LED, NEO_GRB + NEO_KHZ800);
static JarvisState currentState = JarvisState::WIFI_CONNECTING;
static AudioMode currentAudioMode = AudioMode::NONE;

static int16_t preRollBuffer[PREROLL_CHUNKS][CHUNK_SAMPLES];
static int16_t ioSamples[CHUNK_SAMPLES];
static int16_t stereoFrame[CHUNK_SAMPLES * 2];

// Gestione triplo clic rapido per aprire il portale Wi-Fi anche da connesso
static uint8_t  quickTapCount = 0;
static uint32_t firstQuickTapAt = 0;

// Indirizzo server J.A.R.V.I.S. risolto
static IPAddress jarvisIp;
static bool jarvisIpValid = false;
static bool mdnsStarted = false;
static String activeHostLabel = "";

static void setLedColor(uint8_t r, uint8_t g, uint8_t b) {
    led.setPixelColor(0, led.Color(r, g, b));
    led.show();
}

static void updateLedAnimation(float audioLevel = 0.0f) {
    uint32_t now = millis();
    switch (currentState) {
        case JarvisState::WIFI_CONNECTING: {
            bool on = ((now / 300) % 2) == 0;
            setLedColor(0, on ? 25 : 0, on ? 90 : 5);
            break;
        }
        case JarvisState::SETUP_PORTAL: {
            // Viola/magenta pulsante: portale Wi-Fi JARVIS-ATOM-SETUP attivo
            float wave = 0.5f + 0.5f * sinf(now * 0.005f);
            uint8_t r = static_cast<uint8_t>(45 + wave * 125);
            uint8_t b = static_cast<uint8_t>(65 + wave * 145);
            setLedColor(r, 0, b);
            break;
        }
        case JarvisState::READY:
            // Ambra tenue stile J.A.R.V.I.S. (pronto: premi il pulsante per parlare)
            setLedColor(45, 20, 0);
            break;
        case JarvisState::RECORDING:
            // Rosso fisso mentre tieni premuto il pulsante
            setLedColor(140, 10, 0);
            break;
        case JarvisState::PROCESSING: {
            // Ambra pulsante durante l'elaborazione
            float wave = 0.5f + 0.5f * sinf(now * 0.008f);
            uint8_t r = static_cast<uint8_t>(30 + wave * 150);
            uint8_t g = static_cast<uint8_t>(12 + wave * 65);
            setLedColor(r, g, 0);
            break;
        }
        case JarvisState::SPEAKING: {
            float lvl = constrain(audioLevel, 0.0f, 1.0f);
            uint8_t r = static_cast<uint8_t>(40 + lvl * 200);
            uint8_t g = static_cast<uint8_t>(18 + lvl * 95);
            uint8_t b = static_cast<uint8_t>(lvl * 20);
            setLedColor(r, g, b);
            break;
        }
        case JarvisState::ERROR_STATE:
            setLedColor(180, 0, 0);
            break;
    }
}

static void stopI2S() {
    if (currentAudioMode != AudioMode::NONE) {
        i2s_driver_uninstall(I2S_NUM_0);
        currentAudioMode = AudioMode::NONE;
        delay(10);
    }
}

static bool initMicPDM() {
    if (currentAudioMode == AudioMode::MIC_RX_PDM) return true;
    stopI2S();

    i2s_config_t cfg = {};
    cfg.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_RX | I2S_MODE_PDM);
    cfg.sample_rate = MIC_SAMPLE_RATE;
    cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    cfg.channel_format = I2S_CHANNEL_FMT_ALL_RIGHT;
    cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    cfg.dma_buf_count = 6;
    cfg.dma_buf_len = 256;
    cfg.use_apll = false;

    if (i2s_driver_install(I2S_NUM_0, &cfg, 0, nullptr) != ESP_OK) {
        Serial.println("[ERRORE] Installazione driver I2S PDM fallita.");
        return false;
    }

    i2s_pin_config_t pins = {};
    pins.bck_io_num = I2S_PIN_NO_CHANGE;
    pins.ws_io_num = PIN_I2S_LRCK_CLK;
    pins.data_out_num = I2S_PIN_NO_CHANGE;
    pins.data_in_num = PIN_PDM_DIN;

    if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) {
        Serial.println("[ERRORE] Configurazione pin microfono PDM fallita.");
        i2s_driver_uninstall(I2S_NUM_0);
        return false;
    }
    i2s_set_clk(I2S_NUM_0, MIC_SAMPLE_RATE, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_MONO);
    currentAudioMode = AudioMode::MIC_RX_PDM;
    return true;
}

static bool initSpeakerI2S(uint32_t sampleRate = SPK_SAMPLE_RATE) {
    stopI2S();

    i2s_config_t cfg = {};
    cfg.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_TX);
    cfg.sample_rate = sampleRate;
    cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    cfg.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
    cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
    cfg.dma_buf_count = 8;
    cfg.dma_buf_len = 256;
    cfg.use_apll = false;
    cfg.tx_desc_auto_clear = true;

    if (i2s_driver_install(I2S_NUM_0, &cfg, 0, nullptr) != ESP_OK) {
        Serial.println("[ERRORE] Installazione driver I2S speaker fallita.");
        return false;
    }

    i2s_pin_config_t pins = {};
    pins.bck_io_num = PIN_I2S_BCK;
    pins.ws_io_num = PIN_I2S_LRCK_CLK;
    pins.data_out_num = PIN_I2S_DOUT;
    pins.data_in_num = I2S_PIN_NO_CHANGE;

    if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) {
        Serial.println("[ERRORE] Configurazione pin speaker I2S fallita.");
        i2s_driver_uninstall(I2S_NUM_0);
        return false;
    }
    i2s_zero_dma_buffer(I2S_NUM_0);
    currentAudioMode = AudioMode::SPK_TX_I2S;
    return true;
}

static void writeMonoToSpeaker(const int16_t* monoSamples, size_t count, float* outRms = nullptr) {
    double sumSq = 0.0;
    for (size_t i = 0; i < count; ++i) {
        int16_t s = monoSamples[i];
        stereoFrame[2 * i]     = s;
        stereoFrame[2 * i + 1] = s;
        sumSq += static_cast<double>(s) * static_cast<double>(s);
    }
    if (outRms && count > 0) {
        double rms = sqrt(sumSq / static_cast<double>(count)) / 32768.0;
        *outRms = static_cast<float>(rms * 3.5);
    }
    size_t written = 0;
    i2s_write(I2S_NUM_0, stereoFrame, count * 2 * sizeof(int16_t), &written, portMAX_DELAY);
}

static void playTone(float freqHz, uint32_t durationMs, float amp = 4500.0f) {
    if (!initSpeakerI2S(SPK_SAMPLE_RATE)) return;
    size_t remaining = (SPK_SAMPLE_RATE * durationMs) / 1000;
    float phase = 0.0f;
    const float step = 2.0f * PI * freqHz / static_cast<float>(SPK_SAMPLE_RATE);
    while (remaining > 0) {
        size_t batch = min(remaining, CHUNK_SAMPLES);
        for (size_t i = 0; i < batch; ++i) {
            ioSamples[i] = static_cast<int16_t>(sinf(phase) * amp);
            phase += step;
        }
        writeMonoToSpeaker(ioSamples, batch);
        remaining -= batch;
    }
    i2s_zero_dma_buffer(I2S_NUM_0);
    stopI2S();
}

static void playPortalChime() {
    setLedColor(140, 0, 180);
    playTone(587.0f, 90, 4200.0f);
    delay(40);
    playTone(880.0f, 120, 4200.0f);
}

static void playErrorBeep() {
    currentState = JarvisState::ERROR_STATE;
    if (initSpeakerI2S(SPK_SAMPLE_RATE)) {
        const size_t toneSamples = SPK_SAMPLE_RATE / 8; // 125 ms
        for (int pulse = 0; pulse < 2; ++pulse) {
            setLedColor(180, 0, 0);
            size_t remaining = toneSamples;
            float phase = 0.0f;
            const float freq = (pulse == 0) ? 520.0f : 360.0f;
            const float step = 2.0f * PI * freq / static_cast<float>(SPK_SAMPLE_RATE);
            while (remaining > 0) {
                size_t batch = min(remaining, CHUNK_SAMPLES);
                for (size_t i = 0; i < batch; ++i) {
                    ioSamples[i] = static_cast<int16_t>(sinf(phase) * 5500.0f);
                    phase += step;
                }
                writeMonoToSpeaker(ioSamples, batch);
                remaining -= batch;
            }
            i2s_zero_dma_buffer(I2S_NUM_0);
            setLedColor(0, 0, 0);
            delay(100);
        }
        stopI2S();
    } else {
        for (int i = 0; i < 2; ++i) {
            setLedColor(180, 0, 0);
            delay(150);
            setLedColor(0, 0, 0);
            delay(120);
        }
    }
    currentState = JarvisState::READY;
    updateLedAnimation();
}

// ============================================================================
// Gestione reti Wi-Fi persistenti (NVS Preferences) + predefinite config.h
// ============================================================================

static size_t loadNvsNetworks(WifiCred* outList, size_t maxCount) {
    Preferences prefs;
    if (!prefs.begin(NVS_NAMESPACE, true)) return 0;
    size_t count = prefs.getUInt("cnt", 0);
    if (count > MAX_NVS_NETWORKS) count = MAX_NVS_NETWORKS;
    size_t loaded = 0;
    for (size_t i = 0; i < count && loaded < maxCount; ++i) {
        char sk[8], pk[8];
        snprintf(sk, sizeof(sk), "s%u", static_cast<unsigned int>(i));
        snprintf(pk, sizeof(pk), "p%u", static_cast<unsigned int>(i));
        String s = prefs.getString(sk, "");
        String p = prefs.getString(pk, "");
        if (s.length() > 0) {
            outList[loaded++] = {s, p, true};
        }
    }
    prefs.end();
    return loaded;
}

static void saveNvsNetworks(const WifiCred* list, size_t count) {
    if (count > MAX_NVS_NETWORKS) count = MAX_NVS_NETWORKS;
    Preferences prefs;
    if (!prefs.begin(NVS_NAMESPACE, false)) return;
    prefs.putUInt("cnt", static_cast<uint32_t>(count));
    for (size_t i = 0; i < MAX_NVS_NETWORKS; ++i) {
        char sk[8], pk[8];
        snprintf(sk, sizeof(sk), "s%u", static_cast<unsigned int>(i));
        snprintf(pk, sizeof(pk), "p%u", static_cast<unsigned int>(i));
        if (i < count) {
            prefs.putString(sk, list[i].ssid);
            prefs.putString(pk, list[i].pass);
        } else {
            prefs.remove(sk);
            prefs.remove(pk);
        }
    }
    prefs.end();
}

static void upsertNvsNetwork(const String& ssid, const String& pass) {
    if (ssid.length() == 0) return;
    WifiCred existing[MAX_NVS_NETWORKS];
    size_t oldCount = loadNvsNetworks(existing, MAX_NVS_NETWORKS);

    WifiCred updated[MAX_NVS_NETWORKS];
    size_t newCount = 0;
    // La rete appena aggiunta/aggiornata va in cima (massima priorità)
    updated[newCount++] = {ssid, pass, true};
    for (size_t i = 0; i < oldCount && newCount < MAX_NVS_NETWORKS; ++i) {
        if (existing[i].ssid != ssid) {
            updated[newCount++] = existing[i];
        }
    }
    saveNvsNetworks(updated, newCount);
}

static void deleteNvsNetwork(const String& ssid) {
    WifiCred existing[MAX_NVS_NETWORKS];
    size_t oldCount = loadNvsNetworks(existing, MAX_NVS_NETWORKS);
    WifiCred updated[MAX_NVS_NETWORKS];
    size_t newCount = 0;
    for (size_t i = 0; i < oldCount; ++i) {
        if (existing[i].ssid != ssid) {
            updated[newCount++] = existing[i];
        }
    }
    saveNvsNetworks(updated, newCount);
}

static String loadCustomHost() {
    Preferences prefs;
    if (!prefs.begin(NVS_NAMESPACE, true)) return "";
    String h = prefs.getString("host", "");
    prefs.end();
    h.trim();
    return h;
}

static void saveCustomHost(const String& host) {
    String h = host;
    h.trim();
    Preferences prefs;
    if (!prefs.begin(NVS_NAMESPACE, false)) return;
    if (h.length() > 0) prefs.putString("host", h);
    else prefs.remove("host");
    prefs.end();
}

static String loadLastWorkingIp() {
    Preferences prefs;
    if (!prefs.begin(NVS_NAMESPACE, true)) return "";
    String ip = prefs.getString("last_ip", "");
    prefs.end();
    ip.trim();
    return ip;
}

static void saveLastWorkingIp(const IPAddress& ip) {
    String s = ip.toString();
    if (loadLastWorkingIp() == s) return;
    Preferences prefs;
    if (!prefs.begin(NVS_NAMESPACE, false)) return;
    prefs.putString("last_ip", s);
    prefs.end();
}

static size_t buildAllKnownNetworks(WifiCred* outList, size_t maxCount) {
    size_t count = loadNvsNetworks(outList, maxCount);

    auto appendIfMissing = [&](const char* ssid, const char* pass) {
        if (!ssid || strlen(ssid) == 0 || count >= maxCount) return;
        for (size_t i = 0; i < count; ++i) {
            if (outList[i].ssid == ssid) return;
        }
        outList[count++] = {String(ssid), String(pass ? pass : ""), false};
    };

    appendIfMissing(WIFI_SSID, WIFI_PASSWORD);
    appendIfMissing(WIFI_SSID_2, WIFI_PASSWORD_2);
    return count;
}

// ============================================================================
// Portale Captive Wi-Fi ("JARVIS-ATOM-SETUP" su 192.168.4.1)
// ============================================================================

static String htmlEscape(const String& in) {
    String out;
    out.reserve(in.length() + 16);
    for (size_t i = 0; i < in.length(); ++i) {
        char c = in[i];
        switch (c) {
            case '&':  out += F("&amp;"); break;
            case '<':  out += F("&lt;"); break;
            case '>':  out += F("&gt;"); break;
            case '"':  out += F("&quot;"); break;
            case '\'': out += F("&#39;"); break;
            default:   out += c; break;
        }
    }
    return out;
}

static void runWifiSetupPortal(uint32_t timeoutMs, const char* reason) {
    stopI2S();
    currentState = JarvisState::SETUP_PORTAL;
    playPortalChime();
    Serial.printf("\n[SETUP] Avvio portale Wi-Fi (%s)\n", reason);
    Serial.printf("[SETUP] Collegati alla rete Wi-Fi '%s' e apri http://192.168.4.1\n", SETUP_AP_SSID);

    WiFi.disconnect(true, false);
    delay(150);
    WiFi.mode(WIFI_AP_STA);

    // Scansiona reti 2.4 GHz visibili prima di accendere l'AP
    int scannedCount = WiFi.scanNetworks(false, false);
    if (scannedCount < 0) scannedCount = 0;

    // Salva fino a 14 reti distinte ordinate per potenza
    struct ScannedAp { String ssid; int32_t rssi; bool open; };
    ScannedAp aps[14];
    size_t apCount = 0;
    for (int i = 0; i < scannedCount && apCount < 14; ++i) {
        String s = WiFi.SSID(i);
        if (s.length() == 0) continue;
        bool dup = false;
        for (size_t j = 0; j < apCount; ++j) {
            if (aps[j].ssid == s) {
                if (WiFi.RSSI(i) > aps[j].rssi) aps[j].rssi = WiFi.RSSI(i);
                dup = true;
                break;
            }
        }
        if (!dup) {
            aps[apCount++] = {s, WiFi.RSSI(i), WiFi.encryptionType(i) == WIFI_AUTH_OPEN};
        }
    }
    WiFi.scanDelete();

    // Ordina per segnale decrescente
    for (size_t i = 0; i < apCount; ++i) {
        for (size_t j = i + 1; j < apCount; ++j) {
            if (aps[j].rssi > aps[i].rssi) {
                ScannedAp tmp = aps[i];
                aps[i] = aps[j];
                aps[j] = tmp;
            }
        }
    }

    WiFi.softAP(SETUP_AP_SSID);
    delay(200);
    IPAddress apIp = WiFi.softAPIP();
    Serial.printf("[SETUP] AP attivo: SSID=%s IP=%s (%u reti 2.4GHz trovate)\n",
                  SETUP_AP_SSID, apIp.toString().c_str(), static_cast<unsigned int>(apCount));

    DNSServer dns;
    dns.start(53, "*", apIp);

    WebServer server(80);
    bool shouldReboot = false;
    uint32_t lastActivity = millis();

    auto renderPage = [&]() {
        lastActivity = millis();
        WifiCred saved[MAX_TOTAL_NETWORKS];
        size_t savedCount = buildAllKnownNetworks(saved, MAX_TOTAL_NETWORKS);
        String customHost = loadCustomHost();

        String html;
        html.reserve(4600);
        html += F("<!doctype html><html lang='it'><head><meta charset='utf-8'>"
                  "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                  "<title>J.A.R.V.I.S. ATOM — Rete Wi-Fi</title><style>"
                  "body{font-family:-apple-system,system-ui,sans-serif;background:#0b1020;color:#eef2ff;"
                  "margin:0;padding:16px;max-width:480px;margin:auto}"
                  "h1{color:#f59e0b;font-size:20px;margin:4px 0 6px}"
                  "p.sub{color:#94a3b8;font-size:13px;margin:0 0 14px}"
                  ".card{background:#151d34;border:1px solid #263354;border-radius:12px;padding:14px;margin-bottom:14px}"
                  "label{display:block;font-size:13px;color:#cbd5e1;margin:8px 0 4px}"
                  "input{width:100%;box-sizing:border-box;padding:10px;border-radius:8px;border:1px solid #334155;"
                  "background:#0f172a;color:#fff;font-size:15px}"
                  "button{width:100%;padding:11px;border:0;border-radius:9px;font-size:15px;font-weight:600;cursor:pointer;margin-top:10px}"
                  ".btn-main{background:#f59e0b;color:#111827}"
                  ".btn-sec{background:#1e293b;color:#e2e8f0;border:1px solid #334155}"
                  ".net{display:flex;justify-content:space-between;align-items:center;padding:8px 10px;"
                  "border-radius:8px;background:#0f172a;margin:6px 0;cursor:pointer;border:1px solid #22304d}"
                  ".net:hover{border-color:#f59e0b}.rssi{color:#94a3b8;font-size:12px}"
                  ".saved{display:flex;justify-content:space-between;align-items:center;padding:6px 0;"
                  "border-bottom:1px solid #22304d;font-size:14px}"
                  ".del{color:#f87171;text-decoration:none;font-size:12px;padding:4px 8px;border:1px solid #7f1d1d;border-radius:6px}"
                  ".tag{color:#94a3b8;font-size:11px}"
                  "</style></head><body>"
                  "<h1>J.A.R.V.I.S. ATOM Echo</h1>"
                  "<p class='sub'>Aggiungi o cambia rete Wi-Fi. L'ATOM supporta <b>solo reti 2,4 GHz</b>.</p>"
                  "<div class='card'><form method='POST' action='/save'>"
                  "<label>Nome rete Wi-Fi (SSID)</label>"
                  "<input id='ssid' name='ssid' placeholder='Tocca una rete sotto o scrivila' required>"
                  "<label>Password Wi-Fi</label>"
                  "<input id='pass' name='pass' type='password' placeholder='Password (vuota se rete aperta)'>"
                  "<label>Server J.A.R.V.I.S. (opzionale — lascia vuoto per automatico)</label>"
                  "<input name='host' value='");
        html += htmlEscape(customHost);
        html += F("' placeholder='es. vuoto = auto Mac mini / MacBook'>"
                  "<button class='btn-main' type='submit'>Salva e Connetti</button>"
                  "</form></div>");

        html += F("<div class='card'><div style='display:flex;justify-content:space-between;align-items:center'>"
                  "<b>Reti 2,4 GHz rilevate</b>"
                  "<a href='/rescan' style='color:#f59e0b;font-size:13px;text-decoration:none'>Aggiorna</a></div>");
        if (apCount == 0) {
            html += F("<p class='sub' style='margin-top:8px'>Nessuna rete 2,4 GHz trovata. Controlla che l'hotspot sia in 2,4 GHz.</p>");
        } else {
            for (size_t i = 0; i < apCount; ++i) {
                html += F("<div class='net' onclick=\"document.getElementById('ssid').value=this.dataset.s;document.getElementById('pass').focus();\" data-s=\"");
                html += htmlEscape(aps[i].ssid);
                html += F("\"><span>");
                html += htmlEscape(aps[i].ssid);
                html += F("</span><span class='rssi'>");
                html += String(aps[i].rssi);
                html += F(" dBm");
                if (aps[i].open) html += F(" · aperta");
                html += F("</span></div>");
            }
        }
        html += F("</div>");

        html += F("<div class='card'><b>Reti memorizzate</b>");
        for (size_t i = 0; i < savedCount; ++i) {
            html += F("<div class='saved'><span>");
            html += htmlEscape(saved[i].ssid);
            html += F("</span>");
            if (saved[i].fromNvs) {
                html += F("<a class='del' href='/delete?ssid=");
                // URL-encode essenziale
                for (size_t k = 0; k < saved[i].ssid.length(); ++k) {
                    char c = saved[i].ssid[k];
                    if (isalnum(static_cast<unsigned char>(c)) || c == '-' || c == '_' || c == '.') {
                        html += c;
                    } else {
                        char buf[4];
                        snprintf(buf, sizeof(buf), "%%%02X", static_cast<unsigned char>(c));
                        html += buf;
                    }
                }
                html += F("'>Rimuovi</a>");
            } else {
                html += F("<span class='tag'>predefinita</span>");
            }
            html += F("</div>");
        }
        html += F("<form method='POST' action='/exit'><button class='btn-sec' type='submit'>"
                  "Esci e riconnetti a J.A.R.V.I.S.</button></form></div></body></html>");

        server.send(200, "text/html; charset=utf-8", html);
    };

    server.on("/", HTTP_GET, renderPage);
    server.on("/rescan", HTTP_GET, [&]() {
        lastActivity = millis();
        int n = WiFi.scanNetworks(false, false);
        apCount = 0;
        for (int i = 0; i < n && apCount < 14; ++i) {
            String s = WiFi.SSID(i);
            if (s.length() == 0) continue;
            bool dup = false;
            for (size_t j = 0; j < apCount; ++j) {
                if (aps[j].ssid == s) { dup = true; break; }
            }
            if (!dup) aps[apCount++] = {s, WiFi.RSSI(i), WiFi.encryptionType(i) == WIFI_AUTH_OPEN};
        }
        WiFi.scanDelete();
        for (size_t i = 0; i < apCount; ++i) {
            for (size_t j = i + 1; j < apCount; ++j) {
                if (aps[j].rssi > aps[i].rssi) { ScannedAp t = aps[i]; aps[i] = aps[j]; aps[j] = t; }
            }
        }
        server.sendHeader("Location", "/");
        server.send(302, "text/plain", "");
    });

    server.on("/save", HTTP_POST, [&]() {
        lastActivity = millis();
        String ssid = server.arg("ssid");
        String pass = server.arg("pass");
        String host = server.arg("host");
        ssid.trim();
        host.trim();
        if (ssid.length() > 0) {
            upsertNvsNetwork(ssid, pass);
            Serial.printf("[SETUP] Salvata nuova rete Wi-Fi: %s\n", ssid.c_str());
        }
        saveCustomHost(host);
        server.send(200, "text/html; charset=utf-8",
            "<!doctype html><html lang='it'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'></head>"
            "<body style='font-family:sans-serif;background:#0b1020;color:#eef2ff;padding:24px;text-align:center'>"
            "<h2 style='color:#f59e0b'>Impostazioni salvate!</h2>"
            "<p>L'M5Stack ATOM Echo si sta riavviando per collegarsi alla rete scelta...</p>"
            "</body></html>");
        delay(600);
        shouldReboot = true;
    });

    server.on("/delete", HTTP_GET, [&]() {
        lastActivity = millis();
        String ssid = server.arg("ssid");
        if (ssid.length() > 0) {
            deleteNvsNetwork(ssid);
            Serial.printf("[SETUP] Rimossa rete NVS: %s\n", ssid.c_str());
        }
        server.sendHeader("Location", "/");
        server.send(302, "text/plain", "");
    });

    server.on("/exit", HTTP_POST, [&]() {
        server.send(200, "text/html; charset=utf-8",
            "<html><body style='font-family:sans-serif;background:#0b1020;color:#fff;padding:24px;text-align:center'>"
            "<h2>Riavvio in corso...</h2></body></html>");
        delay(400);
        shouldReboot = true;
    });

    // Captive portal redirect per iOS / Android / macOS / Windows
    server.onNotFound([&]() {
        server.sendHeader("Location", String("http://") + apIp.toString() + "/", true);
        server.send(302, "text/plain", "");
    });

    server.begin();

    // Attendi rilascio pulsante se entrato tenendolo premuto
    while (digitalRead(PIN_BTN) == LOW) {
        dns.processNextRequest();
        server.handleClient();
        updateLedAnimation();
        delay(15);
    }

    uint32_t btnHoldStart = 0;
    while (!shouldReboot) {
        dns.processNextRequest();
        server.handleClient();
        updateLedAnimation();

        // Tieni premuto 3s per uscire dal portale manualmente
        if (digitalRead(PIN_BTN) == LOW) {
            if (btnHoldStart == 0) btnHoldStart = millis();
            else if (millis() - btnHoldStart > 3000) {
                Serial.println("[SETUP] Uscita manuale dal portale.");
                shouldReboot = true;
            }
        } else {
            btnHoldStart = 0;
        }

        if (millis() - lastActivity > timeoutMs) {
            Serial.println("[SETUP] Timeout portale: ritorno a ricerca reti note.");
            break;
        }
        delay(10);
    }

    server.stop();
    dns.stop();
    WiFi.softAPdisconnect(true);
    delay(200);
    ESP.restart();
}

// ============================================================================
// HTTP & Audio Streaming
// ============================================================================

static bool sendHttpChunk(WiFiClient& client, const uint8_t* data, size_t len) {
    char header[16];
    int headerLen = snprintf(header, sizeof(header), "%x\r\n", static_cast<unsigned int>(len));
    if (headerLen <= 0) return false;
    if (client.write(reinterpret_cast<const uint8_t*>(header), headerLen) != static_cast<size_t>(headerLen)) {
        return false;
    }
    if (len > 0 && client.write(data, len) != len) {
        return false;
    }
    return client.write(reinterpret_cast<const uint8_t*>("\r\n"), 2) == 2;
}

static bool readMicChunk(int16_t* dest) {
    size_t bytesRead = 0;
    esp_err_t err = i2s_read(I2S_NUM_0, dest, CHUNK_BYTES, &bytesRead, pdMS_TO_TICKS(200));
    if (err != ESP_OK || bytesRead != CHUNK_BYTES) return false;

    // Rimuove l'offset DC naturale del microfono PDM SPM1423 prima di amplificare
    int64_t sum = 0;
    for (size_t i = 0; i < CHUNK_SAMPLES; ++i) {
        sum += dest[i];
    }
    int32_t mean = static_cast<int32_t>(sum / static_cast<int64_t>(CHUNK_SAMPLES));

    for (size_t i = 0; i < CHUNK_SAMPLES; ++i) {
        int32_t centered = static_cast<int32_t>(dest[i]) - mean;
        int32_t amplified = (MIC_GAIN > 1) ? (centered * MIC_GAIN) : centered;
        if (amplified > 32767) amplified = 32767;
        else if (amplified < -32768) amplified = -32768;
        dest[i] = static_cast<int16_t>(amplified);
    }
    return true;
}

// ============================================================================
// Risoluzione intelligente server J.A.R.V.I.S. (Casa Mac mini / Fuori MacBook)
// ============================================================================

static bool sameSubnet24(const IPAddress& a, const IPAddress& b) {
    return a[0] == b[0] && a[1] == b[1] && a[2] == b[2];
}

static bool probeJarvisIp(const IPAddress& candidate, const char* label) {
    if (candidate == IPAddress(0, 0, 0, 0)) return false;
    WiFiClient probe;
    if (probe.connect(candidate, JARVIS_PORT, 1500)) {
        probe.stop();
        jarvisIp = candidate;
        jarvisIpValid = true;
        activeHostLabel = label;
        saveLastWorkingIp(candidate);
        Serial.printf("[JARVIS] Trovato server (%s): %s:%d\n", label, jarvisIp.toString().c_str(), JARVIS_PORT);
        return true;
    }
    return false;
}

static bool tryMdnsHost(const char* mdnsName, const char* label) {
    if (!mdnsName || strlen(mdnsName) == 0 || !mdnsStarted) return false;
    String clean = String(mdnsName);
    clean.trim();
    if (clean.endsWith(".local")) clean.remove(clean.length() - 6);
    if (clean.length() == 0) return false;

    IPAddress found = MDNS.queryHost(clean.c_str(), 1500);
    if (found != IPAddress(0, 0, 0, 0)) {
        Serial.printf("[mDNS] %s.local -> %s\n", clean.c_str(), found.toString().c_str());
        if (probeJarvisIp(found, label)) return true;
        Serial.printf("[mDNS] %s non risponde sulla porta %d.\n", found.toString().c_str(), JARVIS_PORT);
    }
    return false;
}

static bool resolveJarvisHost(bool force = false) {
    if (jarvisIpValid && !force) return true;
    jarvisIpValid = false;
    IPAddress localIp = WiFi.localIP();

    // 1. Host personalizzato impostato dal portale web (se presente)
    String customHost = loadCustomHost();
    if (customHost.length() > 0) {
        IPAddress parsed;
        if (parsed.fromString(customHost)) {
            if (probeJarvisIp(parsed, "custom IP")) return true;
        } else {
            if (tryMdnsHost(customHost.c_str(), "custom mDNS")) return true;
        }
    }

    // 2. Auto-discovery mDNS primario (Mac mini a casa)
    if (tryMdnsHost(JARVIS_MDNS_NAME, "Mac mini mDNS")) return true;

    // 3. Auto-discovery mDNS secondario (MacBook Pro fuori casa)
    if (tryMdnsHost(JARVIS_FALLBACK_MDNS_NAME, "MacBook Pro mDNS")) return true;

    // 4. IP fisso primario (solo se stessa sottorete /24)
    IPAddress primaryIp;
    if (primaryIp.fromString(JARVIS_HOST) && sameSubnet24(localIp, primaryIp)) {
        if (probeJarvisIp(primaryIp, "Mac mini IP")) return true;
    }

    // 5. Ultimo IP funzionante memorizzato in NVS (se stessa sottorete /24)
    String lastIpStr = loadLastWorkingIp();
    IPAddress lastIp;
    if (lastIpStr.length() > 0 && lastIp.fromString(lastIpStr) && sameSubnet24(localIp, lastIp)) {
        if (probeJarvisIp(lastIp, "ultimo IP noto")) return true;
    }

    // 6. IP fisso secondario (MacBook Pro su hotspot, se stessa sottorete /24)
    IPAddress fallbackIp;
    if (strlen(JARVIS_FALLBACK_HOST) > 0 && fallbackIp.fromString(JARVIS_FALLBACK_HOST)
        && sameSubnet24(localIp, fallbackIp)) {
        if (probeJarvisIp(fallbackIp, "MacBook Pro IP")) return true;
    }

    // Riserva finale se nessuna sonda ha risposto
    if (strlen(JARVIS_FALLBACK_HOST) > 0 && fallbackIp.fromString(JARVIS_FALLBACK_HOST)
        && sameSubnet24(localIp, fallbackIp)) {
        jarvisIp = fallbackIp;
    } else {
        jarvisIp.fromString(JARVIS_HOST);
    }
    Serial.printf("[JARVIS] Nessun server attivo trovato sulla rete %s (ultimo tentativo: %s:%d)\n",
                  localIp.toString().c_str(), jarvisIp.toString().c_str(), JARVIS_PORT);
    return false;
}

static bool connectToJarvis(WiFiClient& client) {
    if (jarvisIpValid && client.connect(jarvisIp, JARVIS_PORT, 2000)) return true;
    if (resolveJarvisHost(true) && client.connect(jarvisIp, JARVIS_PORT, 2000)) return true;
    return false;
}

static void checkServerPing() {
    WiFiClient client;
    client.setTimeout(5);
    if (!connectToJarvis(client)) {
        Serial.printf("[JARVIS] Server non raggiungibile al ping iniziale (porta %d).\n", JARVIS_PORT);
        return;
    }
    client.printf(
        "GET /api/atom/ping HTTP/1.1\r\n"
        "Host: %s:%d\r\n"
        "X-Atom-Token: %s\r\n"
        "Connection: close\r\n\r\n",
        jarvisIp.toString().c_str(), JARVIS_PORT, ATOM_TOKEN
    );
    String statusLine = client.readStringUntil('\n');
    statusLine.trim();
    if (statusLine.indexOf(" 200 ") > 0) {
        Serial.printf("[JARVIS] Ping OK (%s -> %s:%d). Token Atom verificato!\n",
                      activeHostLabel.c_str(), jarvisIp.toString().c_str(), JARVIS_PORT);
    } else if (statusLine.indexOf(" 401 ") > 0) {
        Serial.println("[ERRORE] Token Atom RIFIUTATO (HTTP 401). Controlla ATOM_TOKEN!");
        playErrorBeep();
    } else {
        Serial.printf("[JARVIS] Risposta ping inattesa: %s\n", statusLine.c_str());
    }
    client.stop();
}

static void handlePushToTalk() {
    if (!initMicPDM()) {
        playErrorBeep();
        return;
    }

    currentState = JarvisState::RECORDING;
    updateLedAnimation();
    uint32_t pressStart = millis();
    size_t bufferedChunks = 0;

    // 1. Accumula i primi ~0.35s in RAM per distinguere tocchi rapidi (triplo clic) dal parlato
    while (digitalRead(PIN_BTN) == LOW && bufferedChunks < PREROLL_CHUNKS) {
        if (!readMicChunk(preRollBuffer[bufferedChunks])) break;
        bufferedChunks++;
    }

    if (millis() - pressStart < MIN_PRESS_MS || bufferedChunks == 0) {
        stopI2S();
        currentState = JarvisState::READY;
        updateLedAnimation();

        // Conta tocchi rapidi: 3 clic rapidi entro 1.8s -> Portale Cambio Rete Wi-Fi!
        uint32_t now = millis();
        if (quickTapCount == 0 || (now - firstQuickTapAt) > TRIPLE_TAP_WINDOW_MS) {
            quickTapCount = 1;
            firstQuickTapAt = now;
        } else {
            quickTapCount++;
        }
        if (quickTapCount >= 3) {
            quickTapCount = 0;
            runWifiSetupPortal(PORTAL_MANUAL_TIMEOUT, "triplo clic");
        }
        return;
    }

    // Pressione vocale valida: azzera contatore tocchi rapidi
    quickTapCount = 0;

    // 2. Apre la connessione HTTP chunked verso il listener Atom (porta 8768)
    WiFiClient client;
    client.setNoDelay(true);
    client.setTimeout(25);
    if (!connectToJarvis(client)) {
        Serial.println("[ERRORE] Connessione al server J.A.R.V.I.S. fallita.");
        stopI2S();
        playErrorBeep();
        return;
    }

    client.printf(
        "POST /api/atom/voice HTTP/1.1\r\n"
        "Host: %s:%d\r\n"
        "X-Atom-Token: %s\r\n"
        "X-Atom-Mode: button\r\n"
        "Content-Type: audio/L16; rate=16000\r\n"
        "Transfer-Encoding: chunked\r\n"
        "Connection: close\r\n\r\n",
        jarvisIp.toString().c_str(), JARVIS_PORT, ATOM_TOKEN
    );

    bool sendOk = true;
    for (size_t i = 0; i < bufferedChunks && sendOk; ++i) {
        sendOk = sendHttpChunk(client, reinterpret_cast<const uint8_t*>(preRollBuffer[i]), CHUNK_BYTES);
    }

    // 3. Continua a trasmettere in tempo reale finché il pulsante è premuto (max 12 s)
    while (sendOk && digitalRead(PIN_BTN) == LOW && (millis() - pressStart) < MAX_RECORD_MS) {
        if (!readMicChunk(ioSamples)) break;
        sendOk = sendHttpChunk(client, reinterpret_cast<const uint8_t*>(ioSamples), CHUNK_BYTES);
    }

    if (sendOk) {
        client.write(reinterpret_cast<const uint8_t*>("0\r\n\r\n"), 5);
        client.flush();
    }
    stopI2S();

    if (!sendOk) {
        Serial.println("[ERRORE] Invio audio interrotto.");
        client.stop();
        playErrorBeep();
        return;
    }

    // 4. Attende gli header di risposta facendo pulsare il LED ambra
    currentState = JarvisState::PROCESSING;
    uint32_t waitStart = millis();
    while (!client.available() && client.connected() && (millis() - waitStart) < 25000) {
        updateLedAnimation();
        delay(20);
    }

    if (!client.available()) {
        Serial.println("[ERRORE] Timeout in attesa della risposta di J.A.R.V.I.S.");
        client.stop();
        playErrorBeep();
        return;
    }

    String statusLine = client.readStringUntil('\n');
    statusLine.trim();
    int statusCode = 0;
    int firstSpace = statusLine.indexOf(' ');
    if (firstSpace > 0) {
        statusCode = statusLine.substring(firstSpace + 1).toInt();
    }

    int32_t contentLength = -1;
    String jarvisText = "";
    while (client.connected() || client.available()) {
        String headerLine = client.readStringUntil('\n');
        headerLine.trim();
        if (headerLine.length() == 0) break;
        String lower = headerLine;
        lower.toLowerCase();
        if (lower.startsWith("content-length:")) {
            contentLength = headerLine.substring(15).toInt();
        } else if (lower.startsWith("x-jarvis-text:")) {
            jarvisText = headerLine.substring(14);
            jarvisText.trim();
        }
    }

    if (statusCode != 200) {
        String errBody = client.readString();
        Serial.printf("[ERRORE HTTP %d] %s\n", statusCode, errBody.c_str());
        if (statusCode == 401) {
            Serial.println("[ERRORE] Token Atom non valido! Controlla ATOM_TOKEN.");
        }
        client.stop();
        playErrorBeep();
        return;
    }

    if (jarvisText.length() > 0) {
        Serial.printf("[JARVIS] %s\n", jarvisText.c_str());
    }

    // 5. Salta i 44 byte dell'header WAV e riproduce il flusso PCM 24000 Hz sullo speaker I2S
    uint8_t wavHeader[44];
    size_t headerRead = 0;
    uint32_t ioDeadline = millis() + 5000;
    while (headerRead < sizeof(wavHeader) && millis() < ioDeadline) {
        if (client.available()) {
            int r = client.read(wavHeader + headerRead, sizeof(wavHeader) - headerRead);
            if (r > 0) headerRead += static_cast<size_t>(r);
        } else if (!client.connected()) {
            break;
        } else {
            delay(2);
        }
    }

    if (headerRead < sizeof(wavHeader) || !initSpeakerI2S(SPK_SAMPLE_RATE)) {
        Serial.println("[ERRORE] Impossibile avviare la riproduzione WAV.");
        client.stop();
        playErrorBeep();
        return;
    }

    currentState = JarvisState::SPEAKING;
    int32_t remainingBytes = (contentLength > 44) ? (contentLength - 44) : -1;
    uint8_t* rawBuf = reinterpret_cast<uint8_t*>(ioSamples);
    size_t carryByte = 0;
    uint32_t lastByteAt = millis();
    uint32_t speakStart = millis();

    while ((remainingBytes != 0) && (client.connected() || client.available())) {
        // 1 clic sul pulsante frontale mentre parla -> interrompe subito la voce!
        if ((millis() - speakStart) > 250 && digitalRead(PIN_BTN) == LOW) {
            delay(20);
            if (digitalRead(PIN_BTN) == LOW) {
                Serial.println("[JARVIS] Riproduzione interrotta dal pulsante.");
                break;
            }
        }
        int avail = client.available();
        if (avail <= 0) {
            if (millis() - lastByteAt > 5000) break;
            delay(2);
            continue;
        }
        size_t toRead = min(static_cast<size_t>(avail), CHUNK_BYTES - carryByte);
        if (remainingBytes > 0 && toRead > static_cast<size_t>(remainingBytes)) {
            toRead = static_cast<size_t>(remainingBytes);
        }
        int got = client.read(rawBuf + carryByte, toRead);
        if (got <= 0) continue;
        lastByteAt = millis();
        if (remainingBytes > 0) remainingBytes -= got;

        size_t totalBytes = carryByte + static_cast<size_t>(got);
        size_t alignedSamples = totalBytes / sizeof(int16_t);
        if (alignedSamples > 0) {
            float rmsLevel = 0.0f;
            writeMonoToSpeaker(ioSamples, alignedSamples, &rmsLevel);
            updateLedAnimation(rmsLevel);
        }
        carryByte = totalBytes % sizeof(int16_t);
        if (carryByte == 1) {
            rawBuf[0] = rawBuf[totalBytes - 1];
        }
    }

    i2s_zero_dma_buffer(I2S_NUM_0);
    stopI2S();
    client.stop();

    currentState = JarvisState::READY;
    updateLedAnimation();
}

// ============================================================================
// Connessione Multi-WiFi con scansione 2.4 GHz + fallback automatico al portale
// ============================================================================

static bool tryConnectSingleNetwork(const WifiCred& net, uint32_t timeoutMs) {
    Serial.printf("[WIFI] Provo connessione a '%s'...\n", net.ssid.c_str());
    WiFi.disconnect(true, false);
    delay(80);
    if (net.pass.length() > 0) {
        WiFi.begin(net.ssid.c_str(), net.pass.c_str());
    } else {
        WiFi.begin(net.ssid.c_str());
    }

    uint32_t start = millis();
    uint32_t btnHoldStart = 0;
    while (WiFi.status() != WL_CONNECTED && (millis() - start) < timeoutMs) {
        updateLedAnimation();
        if (digitalRead(PIN_BTN) == LOW) {
            if (btnHoldStart == 0) btnHoldStart = millis();
            else if (millis() - btnHoldStart >= 2500) {
                runWifiSetupPortal(PORTAL_MANUAL_TIMEOUT, "pulsante premuto durante ricerca Wi-Fi");
            }
        } else {
            btnHoldStart = 0;
        }
        delay(50);
    }
    return WiFi.status() == WL_CONNECTED;
}

static void ensureWiFiConnected() {
    if (WiFi.status() == WL_CONNECTED) return;
    stopI2S();
    currentState = JarvisState::WIFI_CONNECTING;
    updateLedAnimation();

    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);

    WifiCred known[MAX_TOTAL_NETWORKS];
    size_t knownCount = buildAllKnownNetworks(known, MAX_TOTAL_NETWORKS);

    Serial.printf("[WIFI] Scansione reti 2.4 GHz (%u reti salvate)...\n",
                  static_cast<unsigned int>(knownCount));
    int n = WiFi.scanNetworks(false, false);

    // 1. Prova prima le reti salvate effettivamente visibili in aria (ordinate per priorità/segnale)
    bool tried[MAX_TOTAL_NETWORKS] = {false};
    int32_t bestRssi[MAX_TOTAL_NETWORKS];
    for (size_t i = 0; i < knownCount; ++i) bestRssi[i] = -999;

    if (n > 0) {
        Serial.printf("[WIFI] Reti 2.4 GHz viste: %d\n", n);
        for (int i = 0; i < n; ++i) {
            String seen = WiFi.SSID(i);
            int32_t rssi = WiFi.RSSI(i);
            for (size_t k = 0; k < knownCount; ++k) {
                if (known[k].ssid == seen && rssi > bestRssi[k]) {
                    bestRssi[k] = rssi;
                }
            }
        }
    } else {
        Serial.println("[WIFI] Nessuna rete 2.4 GHz rilevata in scansione.");
    }
    WiFi.scanDelete();

    // Ordina gli indici delle reti visibili (NVS prima se segnale >= -82 dBm, poi per RSSI)
    size_t order[MAX_TOTAL_NETWORKS];
    size_t visibleCount = 0;
    for (size_t k = 0; k < knownCount; ++k) {
        if (bestRssi[k] > -999) order[visibleCount++] = k;
    }
    for (size_t i = 0; i < visibleCount; ++i) {
        for (size_t j = i + 1; j < visibleCount; ++j) {
            size_t a = order[i], b = order[j];
            bool bBetter = false;
            if (known[b].fromNvs != known[a].fromNvs) {
                bBetter = known[b].fromNvs && bestRssi[b] >= -82;
            } else {
                bBetter = bestRssi[b] > bestRssi[a];
            }
            if (bBetter) {
                order[i] = b;
                order[j] = a;
            }
        }
    }

    for (size_t i = 0; i < visibleCount; ++i) {
        size_t idx = order[i];
        tried[idx] = true;
        Serial.printf("[WIFI] Rete nota visibile: '%s' (%d dBm)\n",
                      known[idx].ssid.c_str(), static_cast<int>(bestRssi[idx]));
        if (tryConnectSingleNetwork(known[idx], 10000)) break;
        Serial.printf("[WIFI] Connessione a '%s' fallita (status=%d).\n",
                      known[idx].ssid.c_str(), static_cast<int>(WiFi.status()));
    }

    // 2. Se nessuna rete visibile è andata a buon fine, tenta brevemente le altre (es. SSID nascosto)
    if (WiFi.status() != WL_CONNECTED) {
        for (size_t k = 0; k < knownCount; ++k) {
            if (tried[k]) continue;
            if (tryConnectSingleNetwork(known[k], 6000)) break;
        }
    }

    // 3. Nessuna rete nota disponibile: apri automaticamente il portale Wi-Fi JARVIS-ATOM-SETUP!
    if (WiFi.status() != WL_CONNECTED) {
        runWifiSetupPortal(PORTAL_AUTO_TIMEOUT, "nessuna rete nota disponibile");
        return;
    }

    Serial.printf("[WIFI] Connesso a '%s'! IP: %s (RSSI: %d dBm)\n",
                  WiFi.SSID().c_str(), WiFi.localIP().toString().c_str(), WiFi.RSSI());
    if (!mdnsStarted) {
        mdnsStarted = MDNS.begin("jarvis-atom");
        if (!mdnsStarted) Serial.println("[mDNS] Avvio non riuscito, uso IP diretti.");
    }
    jarvisIpValid = false;
    currentState = JarvisState::READY;
    updateLedAnimation();
    checkServerPing();
}

void setup() {
    Serial.begin(115200);
    pinMode(PIN_BTN, INPUT);
    led.begin();
    led.setBrightness(180);
    updateLedAnimation();

    delay(250);
    Serial.println("\n=== J.A.R.V.I.S. 2.0 - M5Stack ATOM Echo (Multi-WiFi + Setup Portal) ===");

    // Se il pulsante è tenuto premuto all'accensione per ~2.5s -> entra subito nel Portale Wi-Fi
    if (digitalRead(PIN_BTN) == LOW) {
        uint32_t t0 = millis();
        while (digitalRead(PIN_BTN) == LOW && (millis() - t0) < 2500) {
            setLedColor(120, 0, 160);
            delay(30);
        }
        if (digitalRead(PIN_BTN) == LOW) {
            runWifiSetupPortal(PORTAL_MANUAL_TIMEOUT, "pulsante premuto all'avvio");
        }
    }

    ensureWiFiConnected();
}

void loop() {
    if (WiFi.status() != WL_CONNECTED) {
        ensureWiFiConnected();
    }

    if (digitalRead(PIN_BTN) == LOW) {
        delay(25); // Antirimbalzo
        if (digitalRead(PIN_BTN) == LOW) {
            handlePushToTalk();
            while (digitalRead(PIN_BTN) == LOW) {
                delay(20);
            }
        }
    }

    updateLedAnimation();
    delay(15);
}
