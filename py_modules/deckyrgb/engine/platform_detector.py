"""Hardware platform detection and RGB conflict mitigation for BETA-supported consoles.

Supported BETA console platforms (strictly read-only Linux DMI sysfs + /sys/class/leds):
- Valve Steam Machine (`steam_machine`)
- ASUS ROG Ally / Ally X (`rog_ally`)
- ASUS ROG Xbox Ally / Xbox Ally X (`xbox_rog_ally`)
- Lenovo Legion Go S (`legion_go_s`)
All other systems are treated as generic PCs / HTPCs.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

PlatformCategory = str  # "steam_machine" | "rog_ally" | "xbox_rog_ally" | "legion_go_s" | "generic"


@dataclass
class PlatformProfile:
    category: PlatformCategory
    display_name: str
    vendor: str
    product_name: str
    has_native_rgb: bool
    is_beta_support: bool = False
    conflicts_detected: list[str] = field(default_factory=list)
    mitigations_applied: list[str] = field(default_factory=list)
    recommendation_key: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "category": self.category,
            "display_name": self.display_name,
            "vendor": self.vendor,
            "product_name": self.product_name,
            "has_native_rgb": self.has_native_rgb,
            "is_beta_support": self.is_beta_support,
            "conflicts_detected": list(self.conflicts_detected),
            "mitigations_applied": list(self.mitigations_applied),
            "recommendation_key": self.recommendation_key,
        }


def _read_dmi_field(dmi_root: Path, name: str) -> str:
    path = dmi_root / name
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def _is_systemd_service_active(service_name: str) -> bool:
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return False
    try:
        res = subprocess.run(
            [systemctl, "is-active", "--quiet", service_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def _detect_steam_machine_native_rgb_active(user_home: Path | None) -> bool:
    """Check if Valve's native Steam Machine LED bar customization appears enabled."""
    if user_home is None:
        return False
    localconfig_candidates = list(
        (user_home / ".local" / "share" / "Steam" / "userdata").glob("*/config/localconfig.vdf")
    ) if (user_home / ".local" / "share" / "Steam" / "userdata").is_dir() else []
    for cfg in localconfig_candidates[:4]:
        try:
            text = cfg.read_text(encoding="utf-8", errors="ignore")
            if "SteamMachineLED" in text or "LEDStripMode" in text:
                return True
        except OSError:
            continue
    return False


class PlatformDetector:
    """Identifies the running hardware platform and detects competing RGB controllers."""

    def __init__(
        self,
        dmi_root: Path = Path("/sys/class/dmi/id"),
        leds_root: Path = Path("/sys/class/leds"),
        user_home: Path | None = None,
    ) -> None:
        self._dmi_root = dmi_root
        self._leds_root = leds_root
        self._user_home = user_home

    def _has_valve_led_driver(self) -> bool:
        if not self._leds_root.is_dir():
            return False
        try:
            for entry in self._leds_root.iterdir():
                low = entry.name.lower()
                if "valve" in low or "steammachine" in low or "steam_machine" in low:
                    return True
        except OSError:
            pass
        return False

    def detect(self, check_services: bool = True) -> PlatformProfile:
        vendor = _read_dmi_field(self._dmi_root, "sys_vendor")
        product = _read_dmi_field(self._dmi_root, "product_name")
        board = _read_dmi_field(self._dmi_root, "board_name")
        combined = f"{vendor} {product} {board}".lower()

        # 1. Valve Steam Machine (BETA)
        if (
            ("valve" in combined and ("steam machine" in combined or "fremont" in combined))
            or self._has_valve_led_driver()
        ):
            profile = PlatformProfile(
                category="steam_machine",
                display_name="Valve Steam Machine (BETA)",
                vendor=vendor or "Valve",
                product_name=product or "Steam Machine",
                has_native_rgb=True,
                is_beta_support=True,
                recommendation_key="platform_rec_steam_machine",
            )
            if _detect_steam_machine_native_rgb_active(self._user_home) or self._has_valve_led_driver():
                profile.conflicts_detected.append("valve_native_led")
            return profile

        # 2. ASUS ROG Xbox Ally / Xbox Ally X (BETA)
        if "rog xbox ally x" in combined or "rc73x" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="xbox_rog_ally",
                    display_name="ASUS ROG Xbox Ally X (BETA)",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    is_beta_support=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        if "rog xbox ally" in combined or "rc73" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="xbox_rog_ally",
                    display_name="ASUS ROG Xbox Ally (BETA)",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    is_beta_support=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        # 3. ASUS ROG Ally / Ally X (BETA)
        if "rog ally x" in combined or "rc72la" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="rog_ally",
                    display_name="ASUS ROG Ally X (BETA)",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    is_beta_support=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        if "rog ally" in combined or "rc71l" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="rog_ally",
                    display_name="ASUS ROG Ally (BETA)",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    is_beta_support=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        # 4. Lenovo Legion Go S (BETA)
        if "legion go s" in combined or "83l3" in combined or "83n6" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="legion_go_s",
                    display_name="Lenovo Legion Go S (BETA)",
                    vendor=vendor or "Lenovo",
                    product_name=product,
                    has_native_rgb=True,
                    is_beta_support=True,
                    recommendation_key="platform_rec_legion_go",
                ),
                check_services,
            )

        # 5. Generic PC / HTPC / Steam Deck / unsupported handhelds
        return PlatformProfile(
            category="generic",
            display_name=product or "Generic PC",
            vendor=vendor or "",
            product_name=product or "",
            has_native_rgb=False,
            is_beta_support=False,
            recommendation_key="",
        )

    def _with_handheld_conflicts(
        self,
        profile: PlatformProfile,
        check_services: bool,
    ) -> PlatformProfile:
        if check_services:
            if _is_systemd_service_active("hhd") or _is_systemd_service_active("hhd@deck"):
                profile.conflicts_detected.append("hhd")
            if _is_systemd_service_active("asusd"):
                profile.conflicts_detected.append("asusd")
        return profile
