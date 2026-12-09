// Testfirmware: tegner et testmønster på 7,5" e-ink (800x480) og går i dvale.
// Formål: bekrefte at skjermdriver, SPI-pinner og oppdatering virker.

#include <Arduino.h>
#include <SPI.h>
#include <TFT_eSPI.h>

#define BATTERY_PIN 1   // D0 / GPIO1, spenningsdeler 1:2
#define ADC_EN_PIN  6   // GPIO6, slår på målingen

EPaper epaper;

static float readBatteryVoltage() {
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

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("TRMNL testmønster starter");

  analogReadResolution(12);
  float vbat = readBatteryVoltage();
  Serial.printf("Batteri: %.2f V\n", vbat);

  epaper.begin();
  epaper.setRotation(0);
  epaper.fillScreen(TFT_WHITE);

  const int W = 800, H = 480;

  // Ramme (doble linjer) for å se at hele flaten brukes
  epaper.drawRect(0, 0, W, H, TFT_BLACK);
  epaper.drawRect(3, 3, W - 6, H - 6, TFT_BLACK);

  // Diagonaler
  epaper.drawLine(0, 0, W - 1, H - 1, TFT_BLACK);
  epaper.drawLine(W - 1, 0, 0, H - 1, TFT_BLACK);

  // Hjørnemarkører: fylte kvadrater i hvert hjørne
  epaper.fillRect(10, 10, 40, 40, TFT_BLACK);
  epaper.fillRect(W - 50, 10, 40, 40, TFT_BLACK);
  epaper.fillRect(10, H - 50, 40, 40, TFT_BLACK);
  epaper.fillRect(W - 50, H - 50, 40, 40, TFT_BLACK);

  // Sjakkbrett øverst i midten
  for (int y = 0; y < 8; y++)
    for (int x = 0; x < 16; x++)
      if ((x + y) & 1) epaper.fillRect(272 + x * 16, 20 + y * 16, 16, 16, TFT_BLACK);

  // "Gråtoner" via ordered dithering (4x4 Bayer), 8 trinn
  static const uint8_t bayer[4][4] = {{0, 8, 2, 10}, {12, 4, 14, 6}, {3, 11, 1, 9}, {15, 7, 13, 5}};
  for (int step = 0; step < 8; step++) {
    int level = step * 16 / 7;  // 0..16
    int x0 = 80 + step * 80;
    for (int y = 330; y < 400; y++)
      for (int x = x0; x < x0 + 80; x++)
        if (bayer[y & 3][x & 3] < level) epaper.drawPixel(x, y, TFT_BLACK);
  }
  epaper.drawRect(80, 330, 640, 70, TFT_BLACK);

  // Tekst
  epaper.setTextColor(TFT_BLACK, TFT_WHITE);
  epaper.drawCentreString("TRMNL testmonster", W / 2, 170, 4);
  epaper.drawCentreString("800 x 480", W / 2, 210, 6);
  char buf[48];
  snprintf(buf, sizeof(buf), "Batteri: %.2f V", vbat);
  epaper.drawCentreString(buf, W / 2, 280, 4);
  epaper.drawString("<- venstre", 60, 240, 2);
  epaper.drawRightString("hoyre ->", W - 60, 240, 2);

  epaper.update();
  Serial.println("Skjerm oppdatert, går i dvale");
  epaper.sleep();
}

void loop() {
  delay(10000);
}
