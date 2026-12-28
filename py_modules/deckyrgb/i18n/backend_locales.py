"""Lightweight backend locale messages for system-wide toasts (0°C sensor alert, rollback)."""

from __future__ import annotations

import os

_MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "thermal_error_title": "DeckyRGB — Temperature Sensor Error",
        "thermal_error_body": "Could not read temperature (0 °C). LEDs turned off for safety.",
        "rollback_title": "DeckyRGB — OpenRGB Auto-Rollback",
        "rollback_body": "New OpenRGB version failed to start. Reverted safely to previous version.",
        "plugin_update_available_title": "DeckyRGB — Update Available",
        "plugin_update_available_body": "DeckyRGB v{version} is available. Open Updates & System to update manually.",
        "engine_update_available_title": "DeckyRGB — OpenRGB Update Available",
        "engine_update_available_body": "OpenRGB v{version} is available. Open Updates & System to update manually.",
        "auto_dnd_updated_title": "DeckyRGB — Updates Installed",
        "auto_dnd_updated_body": "Latest updates were installed automatically. Please restart Decky Loader manually from DeckyRGB's Advanced Settings.",
    },
    "es": {
        "thermal_error_title": "DeckyRGB — Error de sensor térmico",
        "thermal_error_body": "No se pudo leer la temperatura (0 °C). Luz apagada por seguridad.",
        "rollback_title": "DeckyRGB — Rollback automático",
        "rollback_body": "La nueva versión de OpenRGB falló al iniciar. Se restauró la versión anterior.",
        "plugin_update_available_title": "DeckyRGB — Actualización disponible",
        "plugin_update_available_body": "DeckyRGB v{version} está disponible. Ábrelo en Actualizaciones y sistema para actualizar manualmente.",
        "engine_update_available_title": "DeckyRGB — Actualización de OpenRGB",
        "engine_update_available_body": "OpenRGB v{version} está disponible. Ábrelo en Actualizaciones y sistema para actualizar manualmente.",
        "auto_dnd_updated_title": "DeckyRGB — Actualizaciones instaladas",
        "auto_dnd_updated_body": "Se instalaron las últimas actualizaciones. Reinicia Decky Loader manualmente desde los Ajustes avanzados de DeckyRGB.",
    },
    "pt": {
        "thermal_error_title": "DeckyRGB — Erro no sensor de temperatura",
        "thermal_error_body": "Não foi possível ler a temperatura (0 °C). LEDs desligados por segurança.",
        "rollback_title": "DeckyRGB — Rollback automático",
        "rollback_body": "A nova versão do OpenRGB falhou ao iniciar. Versão anterior restaurada.",
        "plugin_update_available_title": "DeckyRGB — Atualização disponível",
        "plugin_update_available_body": "DeckyRGB v{version} está disponível. Abra Atualizações e sistema para atualizar manualmente.",
        "engine_update_available_title": "DeckyRGB — Atualização do OpenRGB",
        "engine_update_available_body": "OpenRGB v{version} está disponível. Abra Atualizações e sistema para atualizar manualmente.",
        "auto_dnd_updated_title": "DeckyRGB — Atualizações instaladas",
        "auto_dnd_updated_body": "As atualizações mais recentes foram instaladas. Reinicie o Decky Loader manualmente nas Configurações avançadas do DeckyRGB.",
    },
    "fr": {
        "thermal_error_title": "DeckyRGB — Erreur capteur thermique",
        "thermal_error_body": "Impossible de lire la température (0 °C). LEDs éteintes par sécurité.",
        "rollback_title": "DeckyRGB — Retour arrière automatique",
        "rollback_body": "La nouvelle version d'OpenRGB n'a pas démarré. Version précédente restaurée.",
        "plugin_update_available_title": "DeckyRGB — Mise à jour disponible",
        "plugin_update_available_body": "DeckyRGB v{version} est disponible. Ouvrez Mises à jour et système pour mettre à jour manuellement.",
        "engine_update_available_title": "DeckyRGB — Mise à jour OpenRGB",
        "engine_update_available_body": "OpenRGB v{version} est disponible. Ouvrez Mises à jour et système pour mettre à jour manuellement.",
        "auto_dnd_updated_title": "DeckyRGB — Mises à jour installées",
        "auto_dnd_updated_body": "Les dernières mises à jour ont été installées. Redémarrez Decky Loader manuellement depuis les Paramètres avancés de DeckyRGB.",
    },
    "de": {
        "thermal_error_title": "DeckyRGB — Temperatursensor-Fehler",
        "thermal_error_body": "Temperatur konnte nicht gelesen werden (0 °C). LEDs sicherheitshalber aus.",
        "rollback_title": "DeckyRGB — Automatischer Rollback",
        "rollback_body": "Neue OpenRGB-Version konnte nicht starten. Vorherige Version wiederhergestellt.",
        "plugin_update_available_title": "DeckyRGB — Update verfügbar",
        "plugin_update_available_body": "DeckyRGB v{version} ist verfügbar. Öffne Updates & System für das manuelle Update.",
        "engine_update_available_title": "DeckyRGB — OpenRGB-Update verfügbar",
        "engine_update_available_body": "OpenRGB v{version} ist verfügbar. Öffne Updates & System für das manuelle Update.",
        "auto_dnd_updated_title": "DeckyRGB — Updates installiert",
        "auto_dnd_updated_body": "Die neuesten Updates wurden installiert. Bitte starte Decky Loader manuell über die erweiterten Einstellungen von DeckyRGB neu.",
    },
    "it": {
        "thermal_error_title": "DeckyRGB — Errore sensore temperatura",
        "thermal_error_body": "Impossibile leggere la temperatura (0 °C). LED spenti per sicurezza.",
        "rollback_title": "DeckyRGB — Rollback automatico",
        "rollback_body": "La nuova versione di OpenRGB non si è avviata. Ripristinata la versione precedente.",
        "plugin_update_available_title": "DeckyRGB — Aggiornamento disponibile",
        "plugin_update_available_body": "DeckyRGB v{version} è disponibile. Apri Aggiornamenti e sistema per aggiornare manualmente.",
        "engine_update_available_title": "DeckyRGB — Aggiornamento OpenRGB",
        "engine_update_available_body": "OpenRGB v{version} è disponibile. Apri Aggiornamenti e sistema per aggiornare manualmente.",
        "auto_dnd_updated_title": "DeckyRGB — Aggiornamenti installati",
        "auto_dnd_updated_body": "Gli ultimi aggiornamenti sono stati installati. Riavvia manualmente Decky Loader dalle Impostazioni avanzate di DeckyRGB.",
    },
    "ja": {
        "thermal_error_title": "DeckyRGB — 温度センサーエラー",
        "thermal_error_body": "温度を読み取れませんでした (0 °C)。安全のためLEDを消灯しました。",
        "rollback_title": "DeckyRGB — 自動ロールバック",
        "rollback_body": "新しいOpenRGBの起動に失敗したため、以前のバージョンに戻しました。",
        "plugin_update_available_title": "DeckyRGB — アップデート利用可能",
        "plugin_update_available_body": "DeckyRGB v{version} が利用可能です。アップデートとシステムから手動で更新してください。",
        "engine_update_available_title": "DeckyRGB — OpenRGBアップデート利用可能",
        "engine_update_available_body": "OpenRGB v{version} が利用可能です。アップデートとシステムから手動で更新してください。",
        "auto_dnd_updated_title": "DeckyRGB — アップデート完了",
        "auto_dnd_updated_body": "最新のアップデートがインストールされました。DeckyRGBの詳細設定から手動でDecky Loaderを再起動してください。",
    },
    "zh-CN": {
        "thermal_error_title": "DeckyRGB — 温度传感器错误",
        "thermal_error_body": "无法读取温度 (0 °C)。为安全起见已关闭灯光。",
        "rollback_title": "DeckyRGB — OpenRGB 自动回滚",
        "rollback_body": "新版 OpenRGB 启动失败，已自动回滚至上一版本。",
        "plugin_update_available_title": "DeckyRGB — 有可用更新",
        "plugin_update_available_body": "DeckyRGB v{version} 已发布。请前往“更新与系统”手动更新。",
        "engine_update_available_title": "DeckyRGB — OpenRGB 有可用更新",
        "engine_update_available_body": "OpenRGB v{version} 已发布。请前往“更新与系统”手动更新。",
        "auto_dnd_updated_title": "DeckyRGB — 更新已安装",
        "auto_dnd_updated_body": "已自动安装最新更新。请在 DeckyRGB 的高级设置中手动重启 Decky Loader。",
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
