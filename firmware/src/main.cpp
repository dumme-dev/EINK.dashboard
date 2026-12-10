// TRMNL-dashbord uten server: våkner, henter 1-bit bilde fra GitHub Pages,
// viser det hvis det er endret, og går i deep sleep.
//
// - Oppdatering hvert 30. minutt, ingen oppdatering 23:00–06:00 (Europe/Oslo)
// - Veksler mellom værskjerm og ukekalender annenhver oppdatering
// - Knapper vekker og tvinger oppdatering:
//     KEY1 (D1): neste skjerm   KEY2 (D2): værstasjon   KEY3 (D4): ukekalender
// - Batterispenning logges seriellt, sendes som ?bat=<mV> og tegnes på værskjermen

#include <Arduino.h>
#include <HTTPClient.h>
#include <LittleFS.h>
#include <SPI.h>
#include <TFT_eSPI.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <driver/rtc_io.h>
#include <esp_sleep.h>
#include <psa/crypto.h>  // ESP-IDF 6 / mbedtls 4: PSA Crypto API
#include <time.h>

#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Mangler firmware/include/secrets.h – kopier secrets.example.h og fyll inn"
#endif

// ---------------------------------------------------------------- oppsett
static const char *TZ_OSLO = "CET-1CEST,M3.5.0,M10.5.0/3";
static const uint32_t UPDATE_MINUTES = 30;
static const uint32_t RETRY_MINUTES = 10;       // ved de første feilene (Wi-Fi/HTTP)
static const uint32_t RETRY_SLOW_MINUTES = 60;  // når feilen har vart en stund
static const uint8_t FAILS_BEFORE_BANNER = 3;   // så mange feil på rad før feilmelding vises
static const char *LAST_IMAGE = "/last.bin";    // siste viste bilde (1 byte skjerm + 48 000 byte)
static const int NIGHT_START = 23, NIGHT_END = 6;

static const int W = 800, H = 480;
static const size_t PLAIN_LEN = W * H / 8;               // 48 000
static const size_t ENC_LEN = 4 + 12 + PLAIN_LEN + 16;    // 48 032

// Batterifelt på værskjermen – må stemme med BATTERY_RECT i render/dashboard.py
static const int BAT_X = 600, BAT_Y = 232, BAT_W = 180, BAT_H = 20;

#define BATTERY_PIN 1  // D0 / GPIO1 (spenningsdeler 1:2)
#define ADC_EN_PIN 6   // GPIO6 slår på målingen
#define BTN_NEXT 2     // D1
#define BTN_WEATHER 3  // D2
#define BTN_CALENDAR 5 // D4

static const char *SCREENS[] = {"weather", "calendar", "night"};
static const int NIGHT = 2;
static const uint32_t NIGHT_RETURN_SECONDS = 5 * 60;  // etter knappetrykk om natten

// ---------------------------------------------------------------- RTC-minne (overlever deep sleep)
RTC_DATA_ATTR uint32_t bootCount = 0;
RTC_DATA_ATTR uint8_t nextScreen = 0;
RTC_DATA_ATTR int8_t shownScreen = -1;
RTC_DATA_ATTR uint8_t shownHash[32];
RTC_DATA_ATTR char shownEtag[80];
RTC_DATA_ATTR uint16_t failCount = 0;
RTC_DATA_ATTR time_t firstFailAt = 0;
RTC_DATA_ATTR bool bannerShown = false;

EPaper epaper;

// ---------------------------------------------------------------- hjelpere
static float readBatteryVoltage() {
  analogReadResolution(12);  // standard demping er 11 dB (0–3,1 V), som passer spenningsdeleren
  pinMode(ADC_EN_PIN, OUTPUT);
  digitalWrite(ADC_EN_PIN, HIGH);
  delay(10);
  uint32_t sum = 0;
  for (int i = 0; i < 30; i++) {
    sum += analogReadMilliVolts(BATTERY_PIN);
    delayMicroseconds(100);
  }
  digitalWrite(ADC_EN_PIN, LOW);
  return (sum / 30.0f) / 1000.0f * 2.0f;
}

static int batteryPercent(float v) {
  static const float tbl[][2] = {{4.20, 100}, {4.10, 90}, {4.00, 80}, {3.90, 65}, {3.80, 50},
                                 {3.75, 40},  {3.70, 30}, {3.65, 20}, {3.60, 12}, {3.50, 5}, {3.30, 0}};
  if (v >= tbl[0][0]) return 100;
  for (size_t i = 1; i < sizeof(tbl) / sizeof(tbl[0]); i++)
    if (v >= tbl[i][0])
      return (int)(tbl[i][1] + (v - tbl[i][0]) / (tbl[i - 1][0] - tbl[i][0]) * (tbl[i - 1][1] - tbl[i][1]));
  return 0;
}

static bool hexToBytes(const char *hex, uint8_t *out, size_t n) {
  if (strlen(hex) != n * 2) return false;
  for (size_t i = 0; i < n; i++) {
    char b[3] = {hex[2 * i], hex[2 * i + 1], 0};
    char *end;
    out[i] = (uint8_t)strtoul(b, &end, 16);
    if (*end) return false;
  }
  return true;
}

static bool timeValid() { return time(nullptr) > 1700000000; }

static bool isNight(time_t t) {
  struct tm lt;
  localtime_r(&t, &lt);
  return lt.tm_hour >= NIGHT_START || lt.tm_hour < NIGHT_END;
}

// Sekunder til neste oppvåkning. Om kvelden: våkne kl. 23:00 for nattskjermen.
// Om natten: sov til 06:00.
static uint64_t secondsUntilNextWake(uint32_t minutes) {
  if (!timeValid()) return minutes * 60ULL;
  time_t now = time(nullptr);
  time_t target = now + minutes * 60;
  if (isNight(target)) {
    struct tm lt;
    localtime_r(&now, &lt);
    if (!isNight(now)) {
      lt.tm_hour = NIGHT_START;                     // i kveld kl. 23:00
    } else {
      if (lt.tm_hour >= NIGHT_END) lt.tm_mday += 1;  // neste morgen
      lt.tm_hour = NIGHT_END;
    }
    lt.tm_min = 0;
    lt.tm_sec = 30;
    lt.tm_isdst = -1;
    target = mktime(&lt);
  }
  return (uint64_t)max<time_t>(60, target - now);
}

[[noreturn]] static void goToSleep(uint64_t s) {
  Serial.printf("Sover i %llu min\n", s / 60);
  Serial.flush();
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);

  const uint64_t mask = (1ULL << BTN_NEXT) | (1ULL << BTN_WEATHER) | (1ULL << BTN_CALENDAR);
  esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);
  for (gpio_num_t p : {(gpio_num_t)BTN_NEXT, (gpio_num_t)BTN_WEATHER, (gpio_num_t)BTN_CALENDAR}) {
    rtc_gpio_pullup_en(p);
    rtc_gpio_pulldown_dis(p);
  }
  esp_sleep_enable_ext1_wakeup(mask, ESP_EXT1_WAKEUP_ANY_LOW);
  esp_sleep_enable_timer_wakeup(s * 1000000ULL);
  esp_deep_sleep_start();
}

static bool connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED) {
    if (millis() - t0 > 20000) return false;
    delay(100);
  }
  Serial.printf("Wi-Fi OK (%d dBm)\n", WiFi.RSSI());
  return true;
}

static void syncTime() {
  configTzTime(TZ_OSLO, "pool.ntp.org", "time.cloudflare.com");
  struct tm lt;
  if (getLocalTime(&lt, 8000))
    Serial.printf("Klokke: %04d-%02d-%02d %02d:%02d\n", lt.tm_year + 1900, lt.tm_mon + 1, lt.tm_mday,
                  lt.tm_hour, lt.tm_min);
  else
    Serial.println("NTP feilet");
}

// Laster ned bildet. Returnerer HTTP-status (200/304) eller <0 ved feil. *len = antall byte.
static int download(const char *screen, int batMv, bool sendEtag, uint8_t *buf, size_t cap, size_t *len,
                    String &etagOut) {
  String url = String(IMAGE_BASE_URL) + screen + ".bin?bat=" + batMv;
  WiFiClientSecure client;
  // Sertifikatet valideres ikke; med IMAGE_KEY er innholdet likevel autentisert (AES-GCM).
  client.setInsecure();
  HTTPClient http;
  http.setTimeout(15000);
  if (!http.begin(client, url)) return -1;
  const char *keys[] = {"ETag"};
  http.collectHeaders(keys, 1);
  if (sendEtag && shownEtag[0]) http.addHeader("If-None-Match", shownEtag);

  int code = http.GET();
  Serial.printf("HTTP %d\n", code);
  if (code == 200) {
    WiFiClient *s = http.getStreamPtr();
    size_t n = 0;
    uint32_t t0 = millis();
    while (n < cap && (http.connected() || s->available()) && millis() - t0 < 20000) {
      size_t a = s->available();
      if (a) n += s->readBytes(buf + n, min(a, cap - n));
      else delay(5);
    }
    *len = n;
    etagOut = http.header("ETag");
  }
  http.end();
  return code;
}

// Pakker ut/verifiserer bildet til `plain` (48 000 byte). false ved ugyldig innhold.
static bool decode(const uint8_t *buf, size_t len, uint8_t *plain) {
  static const char *keyHex = IMAGE_KEY_HEX;
  if (strlen(keyHex) == 0) {
    if (len != PLAIN_LEN) return false;
    memcpy(plain, buf, PLAIN_LEN);
    return true;
  }
  if (len != ENC_LEN || memcmp(buf, "TRE1", 4) != 0) return false;
  uint8_t key[32];
  if (!hexToBytes(keyHex, key, 32)) {
    Serial.println("IMAGE_KEY_HEX er ugyldig");
    return false;
  }
  if (psa_crypto_init() != PSA_SUCCESS) return false;
  psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
  psa_set_key_type(&attr, PSA_KEY_TYPE_AES);
  psa_set_key_bits(&attr, 256);
  psa_set_key_usage_flags(&attr, PSA_KEY_USAGE_DECRYPT);
  psa_set_key_algorithm(&attr, PSA_ALG_GCM);
  psa_key_id_t kid;
  if (psa_import_key(&attr, key, sizeof(key), &kid) != PSA_SUCCESS) return false;
  // ciphertext || tag ligger etter hverandre i filen, slik PSA forventer
  size_t outLen = 0;
  psa_status_t st = psa_aead_decrypt(kid, PSA_ALG_GCM, buf + 4, 12, buf, 4, buf + 16, PLAIN_LEN + 16, plain,
                                     PLAIN_LEN, &outLen);
  psa_destroy_key(kid);
  return st == PSA_SUCCESS && outLen == PLAIN_LEN;
}

// Tegner bildet (kan være nullptr = blank), batterifelt på værskjermen og valgfritt feilbanner.
static void show(const uint8_t *plain, int screen, float vbat, const char *banner = nullptr) {
  epaper.begin();
  epaper.setRotation(0);
  epaper.fillScreen(TFT_WHITE);
  if (plain) epaper.drawBitmap(0, 0, plain, W, H, TFT_BLACK);
  epaper.setTextColor(TFT_BLACK, TFT_WHITE);
  if (screen == 0 && plain) {
    char txt[32];
    snprintf(txt, sizeof(txt), "Batteri %d %%", batteryPercent(vbat));
    epaper.fillRect(BAT_X, BAT_Y, BAT_W, BAT_H, TFT_WHITE);
    epaper.drawRightString(txt, BAT_X + BAT_W - 2, BAT_Y + 2, 2);
  }
  if (banner && !plain) {
    // Ingen lagret bilde å vise: enkel statusside
    epaper.drawCentreString("Ingen kontakt med serveren", W / 2, 190, 4);
    epaper.drawCentreString(banner, W / 2, 240, 2);
    epaper.drawCentreString("Proever igjen hver time. Trykk KEY2/KEY3 for aa proeve naa.", W / 2, 270, 2);
  } else if (banner) {
    // Hvit boks med svart ramme nederst på midten (innebygd font: bare ASCII)
    const int bw = 520, bh = 34, bx = (W - bw) / 2, by = H - bh - 6;
    epaper.fillRect(bx, by, bw, bh, TFT_WHITE);
    epaper.drawRect(bx, by, bw, bh, TFT_BLACK);
    epaper.drawRect(bx + 1, by + 1, bw - 2, bh - 2, TFT_BLACK);
    epaper.drawCentreString(banner, W / 2, by + 9, 2);
  }
  epaper.update();
  epaper.sleep();
}

static void saveLastImage(const uint8_t *plain, int screen) {
  if (!LittleFS.begin(true)) return;
  File f = LittleFS.open(LAST_IMAGE, "w");
  if (f) {
    f.write((uint8_t)screen);
    f.write(plain, PLAIN_LEN);
    f.close();
  }
  LittleFS.end();
}

static bool loadLastImage(uint8_t *plain, int *screen) {
  if (!LittleFS.begin(true)) return false;
  bool ok = false;
  File f = LittleFS.open(LAST_IMAGE, "r");
  if (f && f.size() == PLAIN_LEN + 1) {
    *screen = f.read();
    ok = f.read(plain, PLAIN_LEN) == PLAIN_LEN;
  }
  if (f) f.close();
  LittleFS.end();
  return ok;
}

// Feil: tell opp, vis feilbanner over siste bilde (etter noen feil på rad, eller straks ved
// knappetrykk), og sov lenger etter hvert.
[[noreturn]] static void handleFailure(const char *reason, int screen, float vbat, bool forced) {
  failCount++;
  if (failCount == 1) firstFailAt = timeValid() ? time(nullptr) : 0;
  Serial.printf("Feil #%u: %s\n", failCount, reason);

  if (forced || (failCount >= FAILS_BEFORE_BANNER && !bannerShown)) {
    char banner[80];
    if (firstFailAt) {
      struct tm lt;
      localtime_r(&firstFailAt, &lt);
      snprintf(banner, sizeof(banner), "Ingen nye data siden %02d.%02d kl. %02d:%02d (%s)", lt.tm_mday,
               lt.tm_mon + 1, lt.tm_hour, lt.tm_min, reason);
    } else {
      snprintf(banner, sizeof(banner), "Ingen nye data (%s)", reason);
    }
    uint8_t *last = (uint8_t *)ps_malloc(PLAIN_LEN);
    if (!last) last = (uint8_t *)malloc(PLAIN_LEN);
    int lastScreen = -1;
    bool have = last && loadLastImage(last, &lastScreen);
    show(have ? last : nullptr, have ? lastScreen : -1, vbat, banner);
    bannerShown = true;
  }

  uint64_t s;
  if (failCount >= FAILS_BEFORE_BANNER) s = secondsUntilNextWake(RETRY_SLOW_MINUTES);
  else if (screen == NIGHT) s = RETRY_MINUTES * 60ULL;  // nattskjermen mangler: prøv snart igjen
  else s = secondsUntilNextWake(RETRY_MINUTES);
  goToSleep(s);
}

// ---------------------------------------------------------------- hovedløp
void setup() {
  Serial.begin(115200);
  delay(300);
  setenv("TZ", TZ_OSLO, 1);
  tzset();
  bootCount++;

  esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
  bool forced = cause != ESP_SLEEP_WAKEUP_TIMER;  // knapp, strøm på eller reset
  int screen = nextScreen;
  if (cause == ESP_SLEEP_WAKEUP_EXT1) {
    uint64_t st = esp_sleep_get_ext1_wakeup_status();
    if (st & (1ULL << BTN_WEATHER)) screen = 0;
    else if (st & (1ULL << BTN_CALENDAR)) screen = 1;
    else screen = (shownScreen == 0 || shownScreen == 1) ? (shownScreen ^ 1) : nextScreen;
  }
  bool night = timeValid() && isNight(time(nullptr));
  if (!forced && night) {
    if (shownScreen == NIGHT) {
      Serial.println("Natt – nattskjermen vises allerede");
      goToSleep(secondsUntilNextWake(UPDATE_MINUTES));
    }
    screen = NIGHT;
  }
  Serial.printf("\nOppstart #%lu, årsak %d, skjerm %s%s\n", (unsigned long)bootCount, (int)cause,
                SCREENS[screen], forced ? " (tvunget)" : "");

  float vbat = readBatteryVoltage();
  int batMv = (int)(vbat * 1000);
  Serial.printf("Batteri: %.3f V (%d %%)\n", vbat, batteryPercent(vbat));

  if (!connectWifi()) handleFailure("Wi-Fi", screen, vbat, forced);
  syncTime();

  uint8_t *buf = (uint8_t *)ps_malloc(ENC_LEN);
  uint8_t *plain = (uint8_t *)ps_malloc(PLAIN_LEN);
  if (!buf || !plain) {
    buf = (uint8_t *)malloc(ENC_LEN);
    plain = (uint8_t *)malloc(PLAIN_LEN);
  }
  size_t len = 0;
  String etag;
  bool sameScreen = shownScreen == screen;
  int code = download(SCREENS[screen], batMv, sameScreen && !forced, buf, ENC_LEN, &len, etag);
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);

  // Neste oppvåkning: etter knappetrykk om natten går vi tilbake til nattskjermen om 5 min
  const bool nightNow = timeValid() && isNight(time(nullptr));
  const uint64_t next = (screen != NIGHT && nightNow) ? NIGHT_RETURN_SECONDS : secondsUntilNextWake(UPDATE_MINUTES);
  if (screen != NIGHT) nextScreen = screen ^ 1;

  if (code == 304) {
    Serial.println("Uendret (304)");
    failCount = 0;
    bannerShown = false;
    goToSleep(next);
  }
  if (code != 200) {
    char reason[24];
    if (code < 0) snprintf(reason, sizeof(reason), "nettverksfeil");
    else snprintf(reason, sizeof(reason), "HTTP %d", code);
    handleFailure(reason, screen, vbat, forced);
  }
  if (!decode(buf, len, plain)) handleFailure("ugyldig bilde", screen, vbat, forced);
  failCount = 0;
  bannerShown = false;

  uint8_t hash[32] = {0};
  size_t hashLen = 0;
  psa_crypto_init();
  psa_hash_compute(PSA_ALG_SHA_256, plain, PLAIN_LEN, hash, sizeof(hash), &hashLen);
  if (!forced && sameScreen && memcmp(hash, shownHash, 32) == 0) {
    Serial.println("Samme bilde som vises – hopper over oppdatering");
  } else {
    Serial.println("Oppdaterer skjermen");
    show(plain, screen, vbat);
    saveLastImage(plain, screen);
    memcpy(shownHash, hash, 32);
    shownScreen = screen;
    strlcpy(shownEtag, etag.c_str(), sizeof(shownEtag));
  }
  goToSleep(next);
}

void loop() {}
