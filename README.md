# E-ink-dashbord uten egen server

Seeed "TRMNL 7.5" (OG) DIY Kit" (XIAO ESP32-S3 Plus + 7,5" 800x480) som viser
værstasjon og ukekalender. GitHub Actions rendrer bildene hvert 15. minutt og
publiserer dem på GitHub Pages. Kortet henter et ferdig 1-bit bilde hvert 30. minutt.

```
render/            Python: data → HTML → Chromium-skjermbilde → dithering → PNG + .bin
  dashboard.py     hovedskript
  templates/       weather.html, calendar.html, base.css
  assets/fonts/    Inter + Erik Flowers weather-icons (begge SIL OFL)
firmware/          PlatformIO-prosjekt
  src/testpattern.cpp   testmønster (env: testpattern)
  src/main.cpp          ekte firmware (env: dashboard)
  include/secrets.h     Wi-Fi, URL, nøkkel – står i .gitignore
.github/workflows/render.yml
tools/make_secrets.py  lager PATH_TOKEN og IMAGE_KEY
```

## 1. Testmønster

```powershell
cd firmware
pio run -e testpattern -t upload
pio device monitor
```

Hvis opplasting feiler: hold BOOT-knappen mens du kobler til USB-C.

## 2. Rendring lokalt

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python render\dashboard.py               # demoavtaler
$env:ICAL_URL = "webcal://..."; .venv\Scripts\python render\dashboard.py   # ekte kalender
```

Resultat: `out/weather.png`, `out/calendar.png` og tilhørende `.bin` (48 000 byte).
`--now 2026-12-10T14:30` overstyrer klokka for testing.

### Binærformat
800x480, rad for rad, 100 byte per rad, MSB = pikselen lengst til venstre, **bit 1 = svart**.
Med `IMAGE_KEY` satt: `"TRE1"` + 12 byte nonce + AES-256-GCM(48 000 byte) + 16 byte tag = 48 032 byte.

## 3. GitHub Actions + Pages

1. Lag et repo og push koden.
2. Settings → Pages → Source: **GitHub Actions**.
3. Settings → Secrets and variables → Actions:
   - `ICAL_URL` – iCloud-delingslenken
   - `PATH_TOKEN` – fra `tools/make_secrets.py`
   - `IMAGE_KEY` – fra `tools/make_secrets.py` (anbefalt, se under)
   - valgfritt `WEATHER_LAT` / `WEATHER_LON` hvis posisjonen ikke skal stå i koden
4. Kjør workflowen manuelt første gang (Actions → Rendre dashbord → Run workflow).

Bildene ligger da på `https://<bruker>.github.io/<repo>/<PATH_TOKEN>/weather.bin` og `calendar.bin`.

## 4. Firmware

Kopier `firmware/include/secrets.example.h` til `secrets.h`, fyll inn, og:

```powershell
cd firmware
pio run -e dashboard -t upload
```

- Våkner hvert 30. minutt. Kl. 23:00 vises nattskjermen («God natt», vær og avtaler for i morgen),
  og kortet sover til 06:00 (Europe/Oslo, klokka fra NTP). Etter et knappetrykk om natten går den
  tilbake til nattskjermen etter 5 minutter.
- Veksler vær/kalender annenhver gang. Knapper (tvinger oppdatering, også om natten):
  **KEY1** (D1) neste skjerm, **KEY2** (D2) værstasjon, **KEY3** (D4) ukekalender.
  **RESET** starter kortet på nytt og henter skjermen det står for tur.
- Oppdaterer bare skjermen hvis bildet (SHA-256) er endret fra det som vises. Fordi skjermene
  veksler, blir det i praksis en oppdatering hver gang – sjekken sparer refresh ved tvungne/gjentatte hentinger.
- Batterispenning logges seriellt, sendes som `?bat=<mV>` og tegnes som «Batteri NN %» på værskjermen.

## Personvern – viktig

GitHub Pages er **offentlig for alle som kjenner URL-en**. Tiltak i dette oppsettet:

- Bildene ligger under en lang tilfeldig sti (`PATH_TOKEN`), og `robots.txt` ber søkemotorer holde seg unna.
- Bildene committes aldri til git – de deployes som Pages-artefakt.
- **Men:** i et offentlig repo kan alle innloggede GitHub-brukere laste ned artefaktene fra
  Actions-kjøringene (beholdes her 1 døgn). Uten kryptering er kalenderen dermed lesbar for den som leter.
- Derfor: **sett `IMAGE_KEY`**. Da er `.bin` kryptert og autentisert (AES-256-GCM), PNG publiseres ikke,
  og verken lekket URL eller artefakt avslører noe. Nøkkelen finnes bare i GitHub-secret og `secrets.h`.
- TLS-sertifikatet sjekkes ikke av firmwaren (`setInsecure`); med `IMAGE_KEY` kan likevel ingen
  falske bilder bli vist, fordi GCM-taggen må stemme.
- Posisjonen (59.29, 11.06) står som standard i koden; legg den i secrets hvis repoet er offentlig og det er et problem.

Alternativer om du vil ha strengere tilgang: privat repo med Pages (krever GitHub Pro),
Cloudflare R2/Workers med hemmelig nøkkel i header, eller en S3-bøtte med forhåndssignerte URL-er.

## Begrensninger

- GitHub kan forsinke cron-jobber (ofte 5–20 min) og **deaktiverer planlagte workflows etter 60 dager
  uten aktivitet i repoet** – du får e-post før det skjer; en commit eller «Enable workflow» starter dem igjen.
- Batteriprosenten kommer fra en enkel LiPo-spenningskurve og er omtrentlig, særlig under lading.
