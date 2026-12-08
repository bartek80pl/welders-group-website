#!/usr/bin/env python3
"""
tv.py - zarzadzanie ustawieniami obrazu LG OLED CX (webOS 5.x) po sieci LAN.

Komendy:
    pair                 pierwsze parowanie, zapisuje klucz w config.json
    backup               zrzut obecnych ustawien "picture" do JSON z data
    preset <nazwa>       zastosuj profil obrazu
    presets              pokaz profile i mapowanie nazw na klucze webOS

Jak to dziala (i dlaczego tak):
    Publiczne SSAP `settings/setSystemSettings` na webOS 5.0 NIE przyjmuje
    kluczy kategorii "picture" - zwraca blad. Obejscie wykorzystuje API
    alertow: tworzymy niewidoczny alert, ktorego przycisk ma `onClick`
    wskazujacy na wewnetrzny URI luna://com.webos.settingsservice/setSystemSettings
    z naszymi parametrami, a potem natychmiast ten alert zamykamy - akcja
    odpala sie przy jego zamknieciu. Alert jest niewidoczny (message=" ").

    UWAGA: samo `createAlert` to endpoint SSAP (`system.notifications/createAlert`),
    a NIE adres luna://. Jedyny URI luna:// w calej operacji to ten w onClick
    (setSystemSettings). Luna nie zwraca danych - dlatego odczyt (backup) idzie
    zwyklym, publicznym `settings/getSystemSettings`.

Nazwy kluczy, zakresy i dopuszczalne wartosci pochodza ze zrzutu ustawien
realnego CX (firmware v4.63.25, webOS 5.6.1).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from aiowebostv import WebOsClient, WebOsTvError, WebOsTvPairError
    from aiowebostv import endpoints as ep
except ImportError:
    sys.exit(
        "Brak biblioteki aiowebostv.\n"
        "  Linux/macOS:  ./.venv/bin/pip install aiowebostv\n"
        "  Windows:      .venv\\Scripts\\pip install aiowebostv"
    )

TV_HOST = "192.168.50.132"          # Twoj telewizor
PROJECT_DIR = Path(__file__).resolve().parent
CONFIG_FILE = PROJECT_DIR / "config.json"
BACKUP_DIR = PROJECT_DIR / "backupy"

# --------------------------------------------------------------------------
# Schemat kategorii "picture" na CX / webOS 5.6.1
#   ("range", min, max)  albo  ("enum", [dozwolone wartosci])
# Wszystko TV przyjmuje jako STRINGI, tez liczby ("100", "-50").
# --------------------------------------------------------------------------
SCHEMA: dict[str, tuple] = {
    "backlight": ("range", 0, 100),
    "contrast": ("range", 0, 100),
    "brightness": ("range", 0, 100),
    "color": ("range", 0, 100),
    "sharpness": ("range", 0, 50),
    "tint": ("range", -50, 50),
    "colorTemperature": ("range", -50, 50),
    "truMotionJudder": ("range", 0, 10),
    "truMotionBlur": ("range", 0, 10),
    "pictureMode": ("enum", [
        "vivid", "hdrVivid", "normal", "eco", "cinema", "hdrStandard",
        "hdrCinemaBright", "hdrCinema", "sports", "game", "photo", "hdrGame",
        "hdrEffect", "filmMaker", "hdrFilmMaker", "dolbyHdrVivid",
        "dolbyHdrStandard", "dolbyHdrCinemaBright", "dolbyHdrCinema",
        "dolbyHdrGame", "expert1", "expert2",
    ]),
    "energySaving": ("enum", ["auto", "off", "min", "med", "max", "screen_off"]),
    "gamma": ("enum", ["low", "medium", "high1", "high2"]),
    "colorGamut": ("enum", ["extended", "auto", "srgb"]),
    "whiteBalanceColorTemperature": ("enum", ["cool", "medium", "warm1", "warm2"]),
    "truMotionMode": ("enum", ["off", "cinemaClear", "natural", "smooth", "user", "clear"]),
    "hdrDynamicToneMapping": ("enum", ["on", "off", "HGIG"]),
    "peakBrightness": ("enum", ["off", "low", "medium", "high"]),
    "dynamicContrast": ("enum", ["off", "low", "medium", "high"]),
    "dynamicColor": ("enum", ["off", "low", "medium", "high"]),
    "superResolution": ("enum", ["off", "low", "medium", "high"]),
    "smoothGradation": ("enum", ["off", "low", "medium", "high"]),
    "noiseReduction": ("enum", ["off", "low", "medium", "high", "auto"]),
    "mpegNoiseReduction": ("enum", ["off", "low", "medium", "high", "auto"]),
    "blackLevel": ("enum", ["auto", "low", "high"]),
    "realCinema": ("enum", ["on", "off"]),
    "motionEyeCare": ("enum", ["on", "off"]),
    "eyeComfortMode": ("enum", ["on", "off"]),
}

# Przyjazne nazwy -> prawdziwe klucze webOS.
# Klucza "oledLight" w API NIE MA - OLED Light to "backlight".
KEY_ALIASES: dict[str, str] = {
    "oledlight": "backlight",
    "oled_light": "backlight",
    "whitebalance": "whiteBalanceColorTemperature",
    "white_balance": "whiteBalanceColorTemperature",
    "trumotion": "truMotionMode",
    "dynamictonemapping": "hdrDynamicToneMapping",
    "dynamic_tone_mapping": "hdrDynamicToneMapping",
    "tonemapping": "hdrDynamicToneMapping",
}

# Gamma w menu TV to 1.9 / 2.2 / 2.4 / BT.1886, ale API przyjmuje
# low/medium/high1/high2 - mapowanie po kolejnosci z UI (patrz README).
VALUE_ALIASES: dict[str, dict[str, str]] = {
    "gamma": {
        "1.9": "low",
        "2.2": "medium",
        "2.4": "high1",
        "bt1886": "high2",
        "bt.1886": "high2",
    },
    # "hgig" z malych liter -> API wymaga dokladnie "HGIG"
    "hdrDynamicToneMapping": {"hgig": "HGIG", "true": "on", "false": "off"},
    "energySaving": {"screenoff": "screen_off"},
}

# Te klucze wymagaja dodatkowego parametru current_app, inaczej TV je ignoruje.
KEYS_NEEDING_CURRENT_APP = {"truMotionMode", "truMotionJudder", "truMotionBlur"}

# Kolejnosc ma znaczenie: zmiana trybu obrazu przeladowuje wszystkie suwaki,
# a energySaving nadpisuje backlight. Oba musza polecec przed reszta.
APPLY_FIRST = ["pictureMode", "energySaving"]

PRESETS: dict[str, dict[str, Any]] = {
    "streaming-sdr": {
        "_doc": "SkyShowtime, CANAL+, starsze filmy SDR, wieczor",
        "pictureMode": "filmMaker",
        "energySaving": "off",
        "oledLight": 40,
        "contrast": 85,
        "brightness": 50,
        "sharpness": 0,
        "color": 50,
        "colorGamut": "auto",
        "gamma": "bt1886",
        "whiteBalance": "warm2",
        "truMotion": "off",
        "noiseReduction": "off",
        "mpegNoiseReduction": "off",
    },
    "streaming-hdr10": {
        "_doc": "Prime Video, YouTube HDR (HDR10)",
        "_hint": "hdr",
        "pictureMode": "cinema",
        "energySaving": "off",
        "oledLight": 100,
        "contrast": 100,
        "brightness": 50,
        "sharpness": 0,
        "color": 50,
        "whiteBalance": "warm2",
        "dynamicToneMapping": "on",
        "truMotion": "off",
    },
    "streaming-dv": {
        "_doc": "Dolby Vision: Netflix, Apple TV+, Disney+, Max",
        "_hint": "dv",
        "pictureMode": "cinema",
        "energySaving": "off",
        "oledLight": 100,
        "contrast": 100,
        "brightness": 50,
        "sharpness": 0,
        "color": 50,
        "whiteBalance": "warm2",
        "truMotion": "off",
    },
    "xbox-gra": {
        "_doc": "Xbox Series X - tryb gry, HGiG",
        "_hint": "hdr",
        "pictureMode": "game",
        "energySaving": "off",
        "oledLight": 85,
        "contrast": 100,
        "brightness": 50,
        "sharpness": 0,
        "color": 50,
        "whiteBalance": "warm2",
        "dynamicToneMapping": "hgig",
    },
    "dzien": {
        "_doc": "jasny pokoj, sport w CANAL+",
        "pictureMode": "expert1",
        "energySaving": "off",
        "oledLight": 85,
        "contrast": 90,
        "brightness": 50,
        "sharpness": 0,
        "color": 50,
        "gamma": "2.2",
        "whiteBalance": "warm2",
    },
}

# Pelna lista kluczy kategorii "picture" na CX - uzywana przy backupie.
PICTURE_KEYS_ALL = [
    "adjustingLuminance", "ambientLightCompensation", "aspectRatio", "backlight",
    "blackLevel", "brightness", "color", "colorFilter", "colorGamut",
    "colorManagementColorSystem", "colorManagementHueBlue", "colorManagementHueCyan",
    "colorManagementHueGreen", "colorManagementHueMagenta", "colorManagementHueRed",
    "colorManagementHueYellow", "colorManagementLuminanceBlue",
    "colorManagementLuminanceCyan", "colorManagementLuminanceGreen",
    "colorManagementLuminanceMagenta", "colorManagementLuminanceRed",
    "colorManagementLuminanceYellow", "colorManagementSaturationBlue",
    "colorManagementSaturationCyan", "colorManagementSaturationGreen",
    "colorManagementSaturationMagenta", "colorManagementSaturationRed",
    "colorManagementSaturationYellow", "colorTemperature", "contrast",
    "dynamicColor", "dynamicContrast", "edgeEnhancer", "energySaving",
    "expertPattern", "eyeComfortMode", "filmMakerMode", "gamma", "hSharpness",
    "hdrDynamicToneMapping", "hdrEffect", "isfMode", "localDimming",
    "logoLuminanceAdjust", "motionEyeCare", "motionPro", "motionProOLED",
    "mpegNoiseReduction", "noiseReduction", "oledPanelSettings", "pcMode",
    "peakBrightness", "pictureMode", "pictureModeSettingsActive", "realCinema",
    "sharpness", "smoothGradation", "superResolution", "tint", "truMotionBlur",
    "truMotionJudder", "truMotionMode", "vSharpness", "whiteBalanceApplyAllInputs",
    "whiteBalanceBlue", "whiteBalanceBlueGain", "whiteBalanceBlueOffset",
    "whiteBalanceCodeValue", "whiteBalanceColorTemperature", "whiteBalanceGreen",
    "whiteBalanceGreenGain", "whiteBalanceGreenOffset", "whiteBalanceIre",
    "whiteBalanceLuminance", "whiteBalanceMethod", "whiteBalancePattern",
    "whiteBalancePoint", "whiteBalanceRed", "whiteBalanceRedGain",
    "whiteBalanceRedOffset", "xvycc",
]

HINTS = {
    "hdr": "! Profil HDR10. Ustawienia zapisuja sie dla AKTUALNIE wyswietlanego\n"
           "  rodzaju sygnalu, wiec wlacz najpierw material HDR (np. film na Prime\n"
           "  Video), a dopiero potem uruchom ten profil.",
    "dv": "! Profil Dolby Vision. Wlacz najpierw material DV (np. serial na\n"
          "  Netflix) - inaczej ustawienia trafia do zwyklego trybu SDR.\n"
          "  Patrz tez uwaga o trybie 'cinema' vs 'dolbyHdrCinema' w README.",
}


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------
def load_config() -> dict[str, Any]:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            print(f"! Nie moge odczytac {CONFIG_FILE.name}: {err}", file=sys.stderr)
    return {}


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_FILE.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    try:
        CONFIG_FILE.chmod(0o600)  # klucz parowania = pelny dostep do TV
    except OSError:
        pass  # Windows


# --------------------------------------------------------------------------
# Walidacja / normalizacja
# --------------------------------------------------------------------------
def normalize(key: str, value: Any) -> tuple[str, str]:
    """Przyjazna nazwa/wartosc -> realny klucz webOS + wartosc jako string."""
    real = KEY_ALIASES.get(key.lower(), key)
    if real not in SCHEMA and real not in PICTURE_KEYS_ALL:
        raise ValueError(f"nieznany klucz '{key}' (nie ma go w zrzucie CX)")

    val = str(value).strip()
    if real in VALUE_ALIASES:
        val = VALUE_ALIASES[real].get(val.lower(), val)

    spec = SCHEMA.get(real)
    if spec is None:
        return real, val

    if spec[0] == "range":
        _, lo, hi = spec
        try:
            num = int(float(val))
        except ValueError as err:
            raise ValueError(
                f"'{real}' wymaga liczby {lo}..{hi}, podano '{val}'"
            ) from err
        if not lo <= num <= hi:
            raise ValueError(f"'{real}' poza zakresem {lo}..{hi}: {num}")
        return real, str(num)

    allowed = spec[1]
    match = next((a for a in allowed if a.lower() == val.lower()), None)
    if match is None:
        raise ValueError(
            f"'{real}' = '{val}' niedozwolone. Dopuszczalne: {', '.join(allowed)}"
        )
    return real, match


def normalize_settings(raw: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    errors: list[str] = []
    for key, value in raw.items():
        if key.startswith("_"):      # metadane profilu, nie ustawienie TV
            continue
        try:
            real, val = normalize(key, value)
            out[real] = val
        except ValueError as err:
            errors.append(str(err))
    if errors:
        raise ValueError("; ".join(errors))
    return out


# --------------------------------------------------------------------------
# Luna - obejscie przez createAlert + closeAlert
# --------------------------------------------------------------------------
async def luna_request(client: WebOsClient, uri: str, params: dict[str, Any]) -> dict:
    """Wywolaj wewnetrzne luna:// API przez (nad)uzycie API alertow.

    Ten sam URI trafia do onClick przycisku, do onclose i do onfail - dla
    pewnosci, ze akcja odpali niezaleznie od tego, jak alert sie zakonczy.
    Zwrotki z luny odczytac sie nie da; to ograniczenie metody.
    """
    lunauri = f"luna://{uri}"
    payload = {
        "message": " ",
        "buttons": [{"label": "", "onClick": lunauri, "params": params}],
        "onclose": {"uri": lunauri, "params": params},
        "onfail": {"uri": lunauri, "params": params},
    }
    res = await client.request(ep.CREATE_ALERT, payload)
    alert_id = res.get("alertId")
    if alert_id is None:
        raise RuntimeError(f"createAlert nie zwrocil alertId: {res}")
    return await client.request(ep.CLOSE_ALERT, {"alertId": alert_id})


async def luna_set_settings(
    client: WebOsClient,
    settings: dict[str, str],
    category: str = "picture",
    current_app: bool | None = None,
) -> dict:
    params: dict[str, Any] = {"category": category, "settings": settings}
    if current_app is not None:
        params["current_app"] = current_app
    return await luna_request(client, ep.LUNA_SET_SYSTEM_SETTINGS, params)


# --------------------------------------------------------------------------
# Odczyt ustawien (publiczne SSAP - luna nic nie zwraca)
# --------------------------------------------------------------------------
async def get_picture_settings(
    client: WebOsClient, keys: list[str], chunk_size: int = 10
) -> tuple[dict[str, Any], list[str]]:
    """Zwroc (ustawienia, klucze_ktorych_TV_nie_oddal).

    webOS 5 bywa wybredny: na liste z nieznanym kluczem potrafi odrzucic cala
    paczke, dlatego pytamy porcjami, a gdy paczka padnie - kazdy klucz osobno.
    """
    found: dict[str, Any] = {}

    async def ask(batch: list[str]) -> dict[str, Any] | None:
        try:
            res = await client.request(
                ep.GET_SYSTEM_SETTINGS, {"category": "picture", "keys": batch}
            )
        except WebOsTvError:
            return None
        got = res.get("settings")
        return got if isinstance(got, dict) else {}

    for i in range(0, len(keys), chunk_size):
        batch = keys[i : i + chunk_size]
        got = await ask(batch)
        if got is None:
            for single in batch:
                one = await ask([single])
                if one:
                    found.update(one)
        else:
            found.update(got)

    return found, [k for k in keys if k not in found]


# --------------------------------------------------------------------------
# Polaczenie
# --------------------------------------------------------------------------
async def shutdown(client: WebOsClient) -> None:
    try:
        await client.disconnect()
    except Exception:  # noqa: BLE001 - zamykanie nie moze wysadzic programu
        pass
    if client.created_client_session and client.client_session is not None:
        await client.close_client_session()


async def connect(args) -> WebOsClient:
    """Polacz, uzywajac zapisanego klucza; nowy klucz dopisz do config.json."""
    cfg = load_config()
    host = args.host or cfg.get("host") or TV_HOST
    saved_key = cfg.get("client_key")

    client = WebOsClient(host, saved_key, connect_timeout=10.0)
    try:
        await client.connect()
    except WebOsTvPairError:
        await shutdown(client)
        raise SystemExit(
            "Parowanie odrzucone lub przerwane.\n"
            "Uruchom 'tv.py pair' i zatwierdz prosbe na ekranie telewizora."
        )
    except WebOsTvError as err:
        await shutdown(client)
        raise SystemExit(
            f"Nie moge sie polaczyc z {host}: {err}\n"
            "Sprawdz: TV wlaczony (nie czuwanie), ten sam LAN, poprawne IP."
        )

    if client.client_key and client.client_key != saved_key:
        cfg["host"] = host
        cfg["client_key"] = client.client_key
        save_config(cfg)
        print(f"+ Klucz parowania zapisany w {CONFIG_FILE.name}")
    elif cfg.get("host") != host:
        cfg["host"] = host
        save_config(cfg)
    return client


# --------------------------------------------------------------------------
# Komendy
# --------------------------------------------------------------------------
async def cmd_pair(args) -> int:
    cfg = load_config()
    host = args.host or cfg.get("host") or TV_HOST
    print(f"Lacze sie z {host}...")
    if not cfg.get("client_key"):
        print("Na ekranie TV pojawi sie prosba o zgode - zatwierdz ja pilotem.")
    client = await connect(args)
    try:
        info = client.tv_info
        print(f"+ Polaczono: {info.system.get('modelName') or '?'} "
              f"(webOS {info.hello.get('deviceOSReleaseVersion') or '?'})")
        print(f"  Kolejne uruchomienia nie zapytaja juz o parowanie.")
    finally:
        await shutdown(client)
    return 0


async def cmd_backup(args) -> int:
    client = await connect(args)
    try:
        keys = list(SCHEMA) if args.krotki else PICTURE_KEYS_ALL
        settings, missing = await get_picture_settings(client, keys)
        payload = {
            "zapisano": datetime.now().isoformat(timespec="seconds"),
            "host": client.host,
            "tv": {
                "model": client.tv_info.system.get("modelName"),
                "webos": client.tv_info.hello.get("deviceOSReleaseVersion"),
            },
            "category": "picture",
            "settings": settings,
            "nie_zwrocone_przez_tv": missing,
        }
    finally:
        await shutdown(client)

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    path = args.output or BACKUP_DIR / f"picture-{stamp}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    print(f"+ Zapisano {len(settings)} ustawien -> {path}")
    if missing:
        print(
            f"! TV nie oddal {len(missing)} kluczy. To normalne: webOS 5\n"
            f"  udostepnia publicznie tylko czesc ustawien obrazu (pewne sa\n"
            f"  brightness, backlight, contrast, color). Lista jest w pliku\n"
            f"  pod 'nie_zwrocone_przez_tv'."
        )
    if args.pokaz:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def build_groups(settings: dict[str, str]) -> list[tuple[dict[str, str], bool | None]]:
    """Rozbij ustawienia na grupy wysylkowe (ustawienia, current_app)."""
    rest = dict(settings)
    groups: list[tuple[dict[str, str], bool | None]] = []

    for key in APPLY_FIRST:
        if key in rest:
            groups.append(({key: rest.pop(key)}, None))

    needs_app = {k: v for k, v in rest.items() if k in KEYS_NEEDING_CURRENT_APP}
    plain = {k: v for k, v in rest.items() if k not in KEYS_NEEDING_CURRENT_APP}
    if plain:
        groups.append((plain, None))
    if needs_app:
        groups.append((needs_app, True))
    return groups


async def cmd_preset(args) -> int:
    if args.nazwa not in PRESETS:
        raise SystemExit(
            f"Nie znam profilu '{args.nazwa}'.\nDostepne: {', '.join(PRESETS)}"
        )
    profile = PRESETS[args.nazwa]
    try:
        settings = normalize_settings(profile)
    except ValueError as err:
        raise SystemExit(f"Profil '{args.nazwa}' ma bledne ustawienia: {err}")

    print(f"Profil '{args.nazwa}': {profile.get('_doc', '')}")
    print(f"  {len(settings)} ustawien")
    if profile.get("_hint") in HINTS:
        print(HINTS[profile["_hint"]])

    groups = build_groups(settings)

    if args.dry_run:
        for group, current_app in groups:
            params: dict[str, Any] = {"category": "picture", "settings": group}
            if current_app is not None:
                params["current_app"] = current_app
            print(f"  [dry-run] luna://{ep.LUNA_SET_SYSTEM_SETTINGS}")
            print(f"            {json.dumps(params, ensure_ascii=False)}")
        return 0

    client = await connect(args)
    try:
        if not args.bez_backupu:
            got, _ = await get_picture_settings(client, list(SCHEMA))
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            path = BACKUP_DIR / f"przed-{args.nazwa}-{stamp}.json"
            path.write_text(
                json.dumps(
                    {
                        "zapisano": datetime.now().isoformat(timespec="seconds"),
                        "powod": f"backup przed profilem '{args.nazwa}'",
                        "category": "picture",
                        "settings": got,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            print(f"+ Backup przed zmiana -> {path.name}")

        for i, (group, current_app) in enumerate(groups):
            await luna_set_settings(client, group, current_app=current_app)
            print("  -> " + ", ".join(f"{k}={v}" for k, v in group.items()))
            if i < len(groups) - 1:
                # TV potrzebuje chwili: zmiana trybu przeladowuje suwaki
                # i nadpisalaby to, co wyslemy za szybko.
                await asyncio.sleep(args.delay)
    finally:
        await shutdown(client)
    print("Gotowe.")
    return 0


def cmd_presets(args) -> int:
    for name, profile in PRESETS.items():
        print(f"\n{name}  # {profile.get('_doc', '')}")
        for key, value in profile.items():
            if key.startswith("_"):
                continue
            try:
                real, val = normalize(key, value)
                extra = (
                    f"   (-> {real}={val})"
                    if (real, str(val)) != (key, str(value))
                    else ""
                )
            except ValueError as err:
                extra = f"   !! {err}"
            print(f"  {key:22} {str(value):10}{extra}")
    return 0


# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tv.py",
        description="Ustawienia obrazu LG OLED CX (webOS 5) przez LAN.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Przyklady:\n"
            "  python tv.py pair\n"
            "  python tv.py backup\n"
            "  python tv.py preset streaming-sdr\n"
            "  python tv.py preset xbox-gra --dry-run\n"
            "  python tv.py presets\n"
        ),
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--host", default=argparse.SUPPRESS,
                        help=f"IP telewizora (domyslnie {TV_HOST})")
    common.add_argument("--delay", type=float, default=argparse.SUPPRESS,
                        help="pauza miedzy grupami ustawien (domyslnie 1.5 s)")
    for action in list(common._actions):
        parser._add_action(action)

    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("pair", parents=[common], help="pierwsze parowanie z TV")
    p.set_defaults(func=cmd_pair, is_async=True)

    p = sub.add_parser("backup", parents=[common],
                       help="zrzut obecnych ustawien obrazu do JSON z data")
    p.add_argument("-o", "--output", type=Path, help="wlasna sciezka pliku")
    p.add_argument("--krotki", action="store_true",
                   help="tylko klucze obslugiwane przez profile, nie wszystkie 80")
    p.add_argument("--pokaz", action="store_true", help="wypisz JSON na ekran")
    p.set_defaults(func=cmd_backup, is_async=True)

    p = sub.add_parser("preset", parents=[common], help="zastosuj profil obrazu")
    p.add_argument("nazwa", help=" | ".join(PRESETS))
    p.add_argument("--dry-run", action="store_true",
                   help="pokaz, co poszloby do TV, i nie lacz sie")
    p.add_argument("--bez-backupu", action="store_true",
                   help="nie rob backupu przed zmiana")
    p.set_defaults(func=cmd_preset, is_async=True)

    p = sub.add_parser("presets", parents=[common],
                       help="pokaz profile i mapowanie nazw na klucze webOS")
    p.set_defaults(func=cmd_presets, is_async=False)

    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not hasattr(args, "host"):
        args.host = None
    if not hasattr(args, "delay"):
        args.delay = 1.5
    if not getattr(args, "is_async", False):
        return args.func(args)
    try:
        return asyncio.run(args.func(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
