"""Lightweight backend locale messages for system-wide toasts (0°C sensor alert, rollback)."""

from __future__ import annotations

import os

_MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "thermal_error_title": "DeckyRGB — Temperature Sensor Error",
        "thermal_error_body": "Could not read temperature (0 °C). LEDs turned off for safety.",
        "rollback_title": "DeckyRGB — Engine Auto-Rollback",
        "rollback_body": "New OpenRGB engine failed to start. Reverted safely to previous version.",
    },
    "es": {
        "thermal_error_title": "DeckyRGB — Error de sensor térmico",
        "thermal_error_body": "No se pudo leer la temperatura (0 °C). Luz apagada por seguridad.",
        "rollback_title": "DeckyRGB — Rollback automático",
        "rollback_body": "El nuevo motor OpenRGB falló al iniciar. Se restauró la versión anterior.",
    },
    "pt": {
        "thermal_error_title": "DeckyRGB — Erro no sensor de temperatura",
        "thermal_error_body": "Não foi possível ler a temperatura (0 °C). LEDs desligados por segurança.",
        "rollback_title": "DeckyRGB — Rollback automático",
        "rollback_body": "O novo motor OpenRGB falhou ao iniciar. Versão anterior restaurada.",
    },
    "fr": {
        "thermal_error_title": "DeckyRGB — Erreur capteur thermique",
        "thermal_error_body": "Impossible de lire la température (0 °C). LEDs éteintes par sécurité.",
        "rollback_title": "DeckyRGB — Retour arrière automatique",
        "rollback_body": "Le nouveau moteur OpenRGB n'a pas démarré. Version précédente restaurée.",
    },
    "de": {
        "thermal_error_title": "DeckyRGB — Temperatursensor-Fehler",
        "thermal_error_body": "Temperatur konnte nicht gelesen werden (0 °C). LEDs sicherheitshalber aus.",
        "rollback_title": "DeckyRGB — Automatischer Rollback",
        "rollback_body": "Neue OpenRGB-Engine konnte nicht starten. Vorherige Version wiederhergestellt.",
    },
    "it": {
        "thermal_error_title": "DeckyRGB — Errore sensore temperatura",
        "thermal_error_body": "Impossibile leggere la temperatura (0 °C). LED spenti per sicurezza.",
        "rollback_title": "DeckyRGB — Rollback automatico",
        "rollback_body": "Il nuovo motore OpenRGB non si è avviato. Ripristinata la versione precedente.",
    },
    "ja": {
        "thermal_error_title": "DeckyRGB — 温度センサーエラー",
        "thermal_error_body": "温度を読み取れませんでした (0 °C)。安全のためLEDを消灯しました。",
        "rollback_title": "DeckyRGB — 自動ロールバック",
        "rollback_body": "新しいOpenRGBエンジンの起動に失敗したため、以前のバージョンに戻しました。",
    },
    "zh-CN": {
        "thermal_error_title": "DeckyRGB — 温度传感器错误",
        "thermal_error_body": "无法读取温度 (0 °C)。为安全起见已关闭灯光。",
        "rollback_title": "DeckyRGB — 引擎自动回滚",
        "rollback_body": "新版 OpenRGB 引擎启动失败，已自动回滚至上一版本。",
    },
}


def normalize_lang_code(raw: str | None) -> str:
    """Normalize Steam or POSIX locale strings into a supported locale key."""
    if not raw:
        raw = os.environ.get("LC_ALL") or os.environ.get("LANG") or "en"
    lowered = raw.strip().lower()
    mapping = {
        "spanish": "es",
        "latam": "es",
        "portuguese": "pt",
        "brazilian": "pt",
        "french": "fr",
        "german": "de",
        "italian": "it",
        "japanese": "ja",
        "schinese": "zh-CN",
        "tchinese": "zh-CN",
        "english": "en",
    }
    if lowered in mapping:
        return mapping[lowered]
    if lowered.startswith("zh"):
        return "zh-CN"
    short = lowered.split("_")[0].split("-")[0]
    return short if short in _MESSAGES else "en"


def translate(key: str, lang: str | None = None) -> str:
    code = normalize_lang_code(lang)
    return _MESSAGES.get(code, _MESSAGES["en"]).get(key, _MESSAGES["en"].get(key, key))
