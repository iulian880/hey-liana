# Manualul lui Hey Liana

[English](https://github.com/iulian880/hey-liana) · [Instalare (engleză)](SETUP.md) · [Ce am aflat despre Echo Dot 2 (engleză)](FINDINGS.md)

Asistent vocal local pe un **Echo Dot 2 (biscuit)** deblocat, cu **Claude** pe post de creier.
Vocea rulează local (privat, gratis). La Claude pleacă numai text: întrebarea și ce citesc uneltele pentru răspuns, de exemplu lista dispozitivelor din casă sau finalul unei sesiuni. Ce muzică ceri află și YouTube Music.

## Ce știe să facă
Îl trezești cu **„Hey Liana”**. Întrebările legate între ele rămân în aceeași conversație; după 30 de minute de liniște începe una nouă.

| Ceri | Exemplu | Cu ce lucrează |
| --- | --- | --- |
| Știri și lucruri recente | „Ce știri sunt azi?” | căutare pe net prin Claude; spune și sursa |
| Vremea | „Plouă mâine la Cluj?” | Open-Meteo, gratuit, fără cheie |
| Ora și data | „Cât e ceasul?” | ceasul PC-ului |
| Alarme și cronometre | „Trezește-mă la șapte în zilele de lucru”, „Pune zece minute pentru paste”, „Cât mai e?” | ceasul boxei; vezi „Alarmele” |
| Muzică pe boxă | „Pune Nicolae Guță”, „Următoarea”, „Ce melodie e?”, „Oprește muzica”, „Dă boxa mai tare” | YouTube Music, cu contul tău Premium; vezi „Muzica” |
| PC, pe loc | „Dă volumul PC-ului la 30”, „Deschide Spotify”, „Blochează PC-ul” | comenzi Windows directe |
| Orice altceva pe PC | „Mută pozele din Descărcări în folderul Vacanță” | Claude Code pe PC, cu contul tău |
| Sesiunile Claude de pe PC | „Unde a rămas sesiunea claude-dot?”, „Continuă acolo cu testele” | Claude Code: citire și continuare |
| Casa | „Stinge lumina în living” | Home Assistant. Oprită până ai dispozitive smart |

### Muzica
Pe PC se deschide o fereastră mică YouTube Music (Chrome sau Edge, separată de browserul tău), iar sunetul ei iese **numai din boxă**. PC-ul rămâne mut, iar notificările sau jocurile nu ajung pe boxă.

- Ceri un artist, o melodie, un album sau o listă („muzică de petrecere”). După o melodie urmează altele asemănătoare.
- Când spui „Hey Liana”, muzica tace, apoi continuă de unde a rămas.
- „Volumul”, spus simplu, e al boxei. Pentru calculator spui „volumul PC-ului”.
- Prima dată răspunzi tu la două întrebări, ambele în timpul instalării: Google, despre cookie-uri, în fereastra de muzică; apoi Windows, despre Python (bifezi rețelele private și apeși „Permite”).
- Fereastra poate sta acoperită. Dacă o închizi, muzica se oprește; la următoarea cerere se deschide alta.
- **Fără reclame:** te conectezi o singură dată la contul tău YouTube Premium, la instalare sau mai târziu cu `CONECTEAZA-YOUTUBE.cmd`. Parola o scrii tu, în fereastra Google; programul nu o vede. Fără cont merge la fel, dar cu reclame.
- Un cont Premium individual cântă pe un singur aparat odată: dacă pornești YouTube Music pe telefon, boxa se poate opri. Ce cer alții la boxă intră în istoricul tău.
- Depinde de pagina YouTube Music: dacă Google o schimbă mult, partea asta poate cere o reparație.

### Alarmele și cronometrele
- **Alarmele** stau în boxă și sună și cu PC-ul închis. Pot fi o singură dată (în următoarele 24 de ore) sau în anumite zile.
- **Cronometrele** le ține PC-ul. Dacă boxa se reconectează, le primește din nou; dacă PC-ul e închis când expiră, nu sună. Când ceri sleep, închidere sau repornire, întrebarea îți amintește de ele. După o cădere a rețelei, un cronometru abia terminat poate suna încă o dată: mai bine de două ori decât deloc.
- Le oprești spunând „stop” sau apăsând butonul boxei. Butonul ținut apăsat amână alarma.
- Volumul general al boxei le face și pe ele mai încete. Volumul muzicii nu le schimbă.

### Aplicația pentru telefon
O pagină servită de PC, numai în casă: muzica și volumul boxei, conversația cu Liana (și în scris), alarme, cronometre și butoane pentru PC. Arată și cât a costat Claude azi și luna asta, estimat din prețurile publice.

1. Pe telefon, pe același Wi-Fi, deschizi `http://jarvis.local:8765`. Dacă numele nu merge, folosești adresa afișată la pornire în fereastra programului.
2. Scrii codul de șase cifre din fereastra programului, sau îl ceri: „Hey Liana, dă-mi codul pentru telefon”. Codul ține 10 minute.
3. Pe iPhone: Partajează → „Adaugă la ecranul principal”.

Merge cât timp PC-ul e pornit și programul rulează. Din afara casei nu se poate deschide. Ca să scoți toate telefoanele, ștergi `phone-key.txt` din folderul proiectului și repornești programul. Conversațiile rămân numai pe PC, în `journal.jsonl`; îl poți șterge oricând.

**Întreabă „Confirmi?” înainte de:** sleep, închidere, repornire, orice sarcină dată lui Claude Code și deschiderea unei uși, porți sau a garajului (și printr-un scenariu). Întrebarea o rostește programul, nu Claude, și spune exact ce urmează. Pornește numai la un „da” simplu, spus în 90 de secunde.

**Limite:**
- Boxa nu recunoaște cine vorbește. Oricine spune „Hey Liana” prin casă poate da comenzi.
- Aplicația merge fără criptare (HTTP), în rețeaua de acasă. Cine îți știe parola de Wi-Fi ar putea vedea ce trimiți, deci merită o parolă lungă, cu litere și cifre.
- Claude Code lucrează în modul „auto”: acțiunile pe care le consideră periculoase sunt blocate, iar boxa îți spune câte.
- Lucrează cu fișiere, programe și comenzi. Nu dă clicuri prin ferestre.
- O sesiune Claude este continuată într-o **copie**, ca să nu strice ce ai deschis pe ecran. Fereastra originală nu arată ce s-a lucrat prin voce. Mergi mai departe tot prin voce, sau în terminal cu `claude --resume <id>` (copia nu apare în lista de sesiuni din terminal).
- La închidere și repornire Windows închide programele cu forța: ce nu ai salvat se pierde. Întrebarea îți spune asta.
- Dacă PC-ul doarme sau e închis, asistentul nu răspunde.
- Încuietorile și alarmele nu pot fi comandate direct. O poartă legată la un releu e recunoscută numai după nume (poartă, garaj, ușă, interfon), deci dă-i un nume clar în Home Assistant.

## Cum funcționează
- **Echo:** rulează **echolocal** (`ygelfand/echolocal`) — satelit vocal **ESPHome** cu wake word local. Fără downgrade de firmware.
- **Pod vocal** (`bridge/`, pe PC-ul desktop; se poate și pe Mac): client ESPHome (`aioesphomeapi`, port 6053, cheie Noise PSK). Primește audio-ul de la microfon după wake word, detectează sfârșitul frazei, apoi:
  - **STT local:** GigaAM Multilingual v2, prin `transcribe.cpp`, transcrie ce aude Echo-ul (placa video prin Vulkan).
  - **Creier:** `brain/brain.py` trimite textul la Claude prin Anthropic SDK, rulează uneltele cerute și primește un răspuns scurt, de rostit.
  - **TTS local:** Piper, cu vocea românească „Liana” și corecția de claritate din `bridge/clarity.py` (pe Windows), sau vocea macOS „Ioana” (pe Mac, fără descărcări).
  - trimite vocea înapoi la Echo (PCM 16 kHz mono).
  - **Muzica:** `brain/music.py` ia sunetul din fereastra YouTube Music, iar `bridge/echo_speaker.py` îl servește în rețeaua de acasă. Echo-ul îl deschide ca pe un post de radio.

## Structură
```
brain/
  brain.py             # o replică auzită -> un răspuns: conversație, căutare pe net, confirmare
  assistant.py         # ce unelte primește Claude pe calculatorul acesta + setările
  tools.py             # baza comună: verificarea argumentelor și regula „Confirmi?”
  weather.py           # vremea (Open-Meteo)
  pc.py                # comenzi Windows directe: media, volum, aplicații, blocare, sleep, închidere
  music.py             # muzica: caută, conduce fereastra YouTube Music și îi ia sunetul
  clock.py             # alarmele și cronometrele
  journal.py           # conversațiile și costul, pentru aplicație (journal.jsonl)
  app.py               # serverul aplicației de telefon: cod, cheie, comenzi
  claude_pc.py         # sesiunile Claude Code și sarcinile libere pe PC
  home.py              # casa, prin Home Assistant
  test_*.py            # teste offline — niciun apel real, niciun cost
bridge/
  esphome_bridge.py    # VoiceBridge (o tură: STT -> creier -> TTS) + run() cu aioesphomeapi
  echo_speaker.py      # muzica spre boxă: un WAV fără sfârșit, plus volumul ei
  echo_clock.py        # legătura cu alarmele și cronometrele boxei
  vad.py               # endpointer pe energie: când a început/terminat omul de vorbit
  adapters.py          # STT/TTS: stub, LocalSTT (transcribe.cpp), beep, Piper (Liana), macOS say (Ioana)
  pronounce.py         # cum rostește vocea numele englezești (Spotify, WhatsApp, HotNews…)
  get_model.py         # descarcă modelul STT și vocea, cu verificare SHA-256
  stt_check.py         # probă pe calculatorul tău: dispozitiv, viteză, erori
  main.py              # CLI: .venv/bin/python bridge/main.py --help
  test_*.py            # teste offline
  fixtures/cat_e_ceasul.wav   # „Cât e ceasul?” (Mihai), 16 kHz mono
  fixtures/stt/        # 8 fraze de probă + textul așteptat
app/                   # paginile aplicației: index, pair (codul), stil, iconițe
windows/
  install.py           # instalare + verificare pe PC, cu raport (RAPORT.txt); pornit de INSTALEAZA.cmd
  checks.py            # probe reale pe PC: voce, drumul complet, comenzi Windows, ora boxei, cont YouTube, muzică, vreme, Claude Code
  firewall.py          # citește dacă Windows lasă boxa să ajungă la PC; nu schimbă nimic
  make_package.py      # face arhiva pentru PC, fără modele și fără date secrete
  test_*.py            # teste offline
INSTALEAZA.cmd         # pe PC: dublu clic, instalează și verifică tot
CONECTEAZA-YOUTUBE.cmd # pe PC: conectarea la YouTube Premium, oricând după instalare
PORNESTE.cmd           # pornește asistentul cu Claude: fiecare întrebare se plătește
WIFI.cmd               # pune boxa pe Wi-Fi, prin cablu
cable/                 # proba din memorie, instalarea pe boxă și pornirea prin Wi-Fi
wake-training/         # cum am antrenat „Hey Liana”
docs/                  # manualul, instalarea și ce am aflat
requirements.txt       # anthropic + claude-agent-sdk (creier), ytmusicapi + websockets (muzică), zeroconf (jarvis.local), aioesphomeapi / transcribe-cpp / piper (pod)
```

## Conturi și costuri
Sunt două autentificări diferite:
- **Boxa** (răspunsurile vocale) folosește API-ul Claude: `ant auth login   # sau ANTHROPIC_API_KEY`, CLI `ant`: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart. Măsurat pe boxa noastră, în decembrie 2026: circa 3 cenți prima întrebare, apoi 0,3–1 cent cât timp conversația continuă. Una cu știri costă mai mult, pentru că se plătește și textul paginilor găsite.
- **Sarcinile pe PC** folosesc Claude Code cu abonamentul tău, din limita lui. Programul ascunde de Claude Code cheia API și autentificarea `ant`. Înainte de fiecare sarcină verifică dacă ești conectat cu abonamentul; dacă nu (sau dacă e un cont Console), sarcina nu pornește, deci nu trece pe plată.

Modelul Claude Opus 5.6 cere păstrarea datelor 30 de zile la Anthropic. Dacă refuză o întrebare, alt model Claude încearcă automat să răspundă (`fallbacks`).

