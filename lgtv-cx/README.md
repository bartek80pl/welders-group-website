# lgtv-cx — ustawienia obrazu LG OLED CX przez LAN

Narzędzie do zarządzania ustawieniami obrazu telewizora LG OLED CX (webOS 5.x)
pod adresem **192.168.50.132**.

## Instalacja

Nic nie instaluje się na telewizorze. Narzędzie działa na komputerze w tej samej
sieci lokalnej i rozmawia z TV po LAN — bez trybu developerskiego webOS.
Na telewizorze zatwierdzasz tylko raz prośbę o parowanie.

**Wymagany Python 3.12 lub nowszy** (`aiowebostv` 2.x nie działa na starszych).
Sprawdź: `python3 --version` / `py --version`.

**Linux / macOS** — `.venv` jest już gotowe w tym katalogu:

```bash
./.venv/bin/python tv.py pair
```

**Windows** — środowisko wirtualne **nie jest przenośne między systemami**,
więc trzeba je utworzyć na miejscu:

```bat
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python tv.py pair
```

Skróty `.bat` same użyją `.venv\Scripts\python.exe`, jeśli istnieje, a jeśli nie —
spróbują systemowego `py`.

## Użycie

```bash
python tv.py pair                      # pierwsze parowanie (zgoda pilotem na TV)
python tv.py backup                    # zrzut ustawień do backupy/picture-DATA.json
python tv.py preset streaming-sdr      # zastosuj profil
python tv.py preset xbox-gra --dry-run # pokaż, co poleci do TV, bez łączenia
python tv.py presets                   # profile + mapowanie nazw na klucze webOS
```

Skróty do dwukliku: `streaming-sdr.sh` / `.bat`, `streaming-hdr10.*`,
`streaming-dv.*`, `xbox-gra.*`, `dzien.*`, plus `backup.*`.

Klucz parowania ląduje w `config.json` (chmod 600) — kolejne uruchomienia nie
pytają o zgodę. Każdy profil **domyślnie robi backup przed zmianą**
(`backupy/przed-<profil>-DATA.json`); wyłącza to `--bez-backupu`.

## Profile

| Profil | Tryb | OLED Light | Kontrast | Do czego |
|---|---|---|---|---|
| `streaming-sdr` | filmMaker | 40 | 85 | SkyShowtime, CANAL+, starsze filmy SDR, wieczór |
| `streaming-hdr10` | cinema | 100 | 100 | Prime Video, YouTube HDR |
| `streaming-dv` | cinema | 100 | 100 | Dolby Vision: Netflix, Apple TV+, Disney+, Max |
| `xbox-gra` | game | 85 | 100 | Xbox Series X, HGiG |
| `dzien` | expert1 | 85 | 90 | jasny pokój, sport w CANAL+ |

## Jak to działa

Publiczne SSAP `settings/setSystemSettings` na webOS 5.0 **odrzuca** klucze
kategorii `picture`. Obejście nadużywa API alertów: tworzony jest niewidoczny
alert (`message: " "`), którego przycisk ma `onClick` wskazujący na
`luna://com.webos.settingsservice/setSystemSettings` z naszymi parametrami —
i natychmiast zamykany, bo akcja odpala się przy zamknięciu. Ten sam URI idzie
do `onclose` i `onfail`, żeby zadziałało niezależnie od tego, jak alert się
zakończy.

Ustawienia lecą w kilku grupach, w tej kolejności:

1. `pictureMode` — zmiana trybu przeładowuje wszystkie suwaki,
2. `energySaving` — nadpisuje `backlight`, musi być przed nim,
3. reszta suwaków,
4. `truMotionMode` osobno, z dodatkowym parametrem `current_app: true`.

Między grupami jest 1,5 s pauzy (`--delay`), inaczej telewizor nadpisuje to,
co wysłaliśmy za szybko.

## Uwagi i korekty wobec pierwotnej specyfikacji

Nazwy kluczy sprawdziłem w zrzucie ustawień realnego CX (firmware 4.63.25,
webOS 5.6.1). Trzy rzeczy wymagały poprawki:

| Podana nazwa | Realny klucz webOS |
|---|---|
| `oledLight` | **`backlight`** — klucza `oledLight` w API nie ma |
| `whiteBalance` | **`whiteBalanceColorTemperature`** (`warm2` ✓) |
| `truMotion` | **`truMotionMode`** + wymaga `current_app: true` |
| `dynamicToneMapping` | **`hdrDynamicToneMapping`** |
| `gamma: "bt1886"` | **`high2`** — API bierze tylko `low`/`medium`/`high1`/`high2` |
| `gamma: "2.2"` | **`medium`** |
| `dynamicToneMapping: "hgig"` | **`HGIG`** — wielkość liter ma znaczenie |

Profile w `tv.py` zapisane są Twoimi nazwami; skrypt tłumaczy je sam i
**waliduje** zakresy oraz dopuszczalne wartości, więc literówka nie przejdzie
po cichu. Wszystkie wartości wysyłane są jako stringi (`"85"`, nie `85`) — tak
je trzyma telewizor.

Dodatkowo: `createAlert` to endpoint **SSAP** (`system.notifications/createAlert`),
a nie adres `luna://`. Jedyny `luna://` w całej operacji to ten w `onClick`.

### Czego nie udało się potwierdzić

- **Mapowanie gammy** `1.9/2.2/2.4/BT.1886` → `low/medium/high1/high2`
  wynika z kolejności w menu TV, nie z dokumentacji. Po profilu `streaming-sdr`
  sprawdź wzrokowo w menu, czy pokazuje BT.1886.
- **`current_app: true`** przy `truMotionMode` — tak robi to biblioteka
  `bscpylgtv`, ale znaczenie tego parametru nie jest nigdzie opisane.
- **Nic nie było uruchomione na prawdziwym telewizorze.** Projekt powstał
  w kontenerze w chmurze, który nie ma dostępu do Twojego LAN. Sprawdzona jest
  logika (mechanika alertów, kolejność wysyłki, walidacja, obsługa błędów) na
  atrapie telewizora — nie to, czy CX przyjmie każdy klucz.

### Dwa ograniczenia, o których warto wiedzieć

**1. Backup jest niepełny i mówi o tym wprost.** Luna nic nie zwraca, więc
odczyt idzie publicznym `getSystemSettings`, a ten na CX gwarantuje tylko
`brightness`, `backlight`, `contrast`, `color`. Czego telewizor nie oddał,
trafia do pliku jako `nie_zwrocone_przez_tv`. W praktyce może oddać więcej —
zobaczysz po pierwszym `backup`.

**2. Profile zapisują się dla aktualnie wyświetlanego sygnału.** webOS trzyma
ustawienia obrazu osobno dla każdej kombinacji *wejście + tryb + rodzaj
sygnału* (SDR / HDR10 / Dolby Vision). Zapis trafia tam, co telewizor **właśnie**
pokazuje. Dlatego:

- `streaming-hdr10` uruchom przy odtwarzanym materiale HDR,
- `streaming-dv` przy odtwarzanym materiale Dolby Vision,
- `xbox-gra` przy włączonej konsoli na jej wejściu.

Skrypt przypomina o tym przy uruchomieniu profili HDR i DV.

### `streaming-dv`: tryb `cinema` vs `dolbyHdrCinema`

Profil `streaming-dv` ustawia tryb `cinema`, jak w specyfikacji. Natomiast
w Dolby Vision CX używa własnych trybów — `dolbyHdrCinema` (ciemny pokój)
i `dolbyHdrCinemaBright` — i `cinema` może w tym wymiarze nie zostać przyjęty.
Jeśli po uruchomieniu profilu menu TV nie pokaże oczekiwanego trybu, zmień
w `tv.py` w profilu `streaming-dv`:

```python
"pictureMode": "dolbyHdrCinema",   # zamiast "cinema"
```

W Dolby Vision mapowanie tonów robi sam format, więc `dynamicToneMapping`
i HGiG nie mają tu zastosowania — dlatego profil ich nie ustawia.

### HGiG w `xbox-gra`

HGiG ma sens tylko razem z kalibracją po stronie konsoli: na Xboxie przejdź
*Ustawienia → Ogólne → Opcje TV i wyświetlacza → Kalibruj HDR dla gier*,
a w grach ustaw suwaki HDR zgodnie z wynikiem. Bez tego obraz będzie ciemniejszy
niż przy dynamicznym mapowaniu.

Xbox potrzebuje też ustawień **portu HDMI**, których ten skrypt nie zmienia
(są w kategorii `other`, nie `picture`): *HDMI Ultra HD Deep Colour* włączone
na porcie konsoli — bez tego nie ma 4K120 ani 10-bitowego koloru — oraz
*Instant Game Response* i *VRR*. Ustaw je raz w menu telewizora:
*Ustawienia → Obraz → Dodatkowe → HDMI Ultra HD Deep Colour*.

## Pliki

```
tv.py                 skrypt główny
config.json           IP + klucz parowania (tworzony przy `pair`, nie commitować)
backupy/              zrzuty ustawień z datą
requirements.txt      aiowebostv
*.sh / *.bat          skróty do dwukliku dla każdego profilu
```
