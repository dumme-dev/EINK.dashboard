// Forhåndsvisning: viser et lokalt rendret bilde (data/preview.bin, 48 000 byte)
// som er bygget inn i firmwaren. Tester bitformat + batterifelt uten nett.
#include <Arduino.h>
#include <SPI.h>
#include <TFT_eSPI.h>

extern const uint8_t img_start[] asm("_binary_data_preview_bin_start");
extern const uint8_t img_end[] asm("_binary_data_preview_bin_end");

#define BATTERY_PIN 1
#define ADC_EN_PIN 6
static const int BAT_X = 600, BAT_Y = 232, BAT_W = 180, BAT_H = 20;  // som i main.cpp

EPaper epaper;

void setup() {
  Serial.begin(115200);
  delay(1500);
  size_t len = img_end - img_start;
  Serial.printf("Forhåndsvisning: %u byte\n", (unsigned)len);

  analogReadResolution(12);
  pinMode(ADC_EN_PIN, OUTPUT);
  digitalWrite(ADC_EN_PIN, HIGH);
  delay(10);
  uint32_t sum = 0;
  for (int i = 0; i < 30; i++) sum += analogReadMilliVolts(BATTERY_PIN);
  digitalWrite(ADC_EN_PIN, LOW);
  float v = sum / 30.0f / 1000.0f * 2.0f;
  Serial.printf("Batteri: %.2f V\n", v);

  epaper.begin();
  epaper.setRotation(0);
  epaper.fillScreen(TFT_WHITE);
  if (len >= 48000) epaper.drawBitmap(0, 0, img_start, 800, 480, TFT_BLACK);
  char txt[32];
  snprintf(txt, sizeof(txt), "Batteri %.2f V", v);
  epaper.fillRect(BAT_X, BAT_Y, BAT_W, BAT_H, TFT_WHITE);
  epaper.setTextColor(TFT_BLACK, TFT_WHITE);
  epaper.drawRightString(txt, BAT_X + BAT_W - 2, BAT_Y + 2, 2);
  epaper.update();
  epaper.sleep();
  Serial.println("Ferdig");
}

void loop() { delay(10000); }
