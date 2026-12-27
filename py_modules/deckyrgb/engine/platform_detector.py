"""Hardware platform detection and RGB conflict mitigation for Steam Machine & handhelds.

Detects Valve Steam Machine, ASUS ROG Ally / Ally X / Xbox Ally / Xbox Ally X,
Lenovo Legion Go / Go S / Go 2, MSI Claw / Claw 7 AI+ / Claw 8 AI+, or generic PCs
strictly via read-only Linux DMI sysfs (`/sys/class/dmi/id`) and `/sys/class/leds`.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

PlatformCategory = str  # "steam_machine" | "rog_ally" | "legion_go" | "msi_claw" | "generic"


@dataclass
class PlatformProfile:
    category: PlatformCategory
    display_name: str
    vendor: str
    product_name: str
    has_native_rgb: bool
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

        # 1. Valve Steam Machine
        if (
            ("valve" in combined and ("steam machine" in combined or "fremont" in combined))
            or self._has_valve_led_driver()
        ):
            profile = PlatformProfile(
                category="steam_machine",
                display_name="Valve Steam Machine",
                vendor=vendor or "Valve",
                product_name=product or "Steam Machine",
                has_native_rgb=True,
                recommendation_key="platform_rec_steam_machine",
            )
            if _detect_steam_machine_native_rgb_active(self._user_home) or self._has_valve_led_driver():
                profile.conflicts_detected.append("valve_native_led")
            return profile

        # 2. ASUS ROG Ally / Ally X / Xbox Ally / Xbox Ally X
        if (
            "rog xbox ally x" in combined
            or "rc73x" in combined
        ):
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="rog_ally",
                    display_name="ASUS ROG Xbox Ally X",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        if "rog xbox ally" in combined or "rc73" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="rog_ally",
                    display_name="ASUS ROG Xbox Ally",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        if "rog ally x" in combined or "rc72la" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="rog_ally",
                    display_name="ASUS ROG Ally X",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        if "rog ally" in combined or "rc71l" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="rog_ally",
                    display_name="ASUS ROG Ally",
                    vendor=vendor or "ASUS",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_rog_ally",
                ),
                check_services,
            )

        # 3. Lenovo Legion Go / Legion Go S / Legion Go 2
        if "legion go 2" in combined or "83n0" in combined or "83n1" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="legion_go",
                    display_name="Lenovo Legion Go 2",
                    vendor=vendor or "Lenovo",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_legion_go",
                ),
                check_services,
            )

        if "legion go s" in combined or "83l3" in combined or "83n6" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="legion_go",
                    display_name="Lenovo Legion Go S",
                    vendor=vendor or "Lenovo",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_legion_go",
                ),
                check_services,
            )

        if "legion go" in combined or "83e1" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="legion_go",
                    display_name="Lenovo Legion Go",
                    vendor=vendor or "Lenovo",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_legion_go",
                ),
                check_services,
            )

        # 4. MSI Claw / Claw 7 AI+ / Claw 8 AI+
        if "claw 8" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="msi_claw",
                    display_name="MSI Claw 8 AI+",
                    vendor=vendor or "MSI",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_msi_claw",
                ),
                check_services,
            )

        if "claw 7" in combined:
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="msi_claw",
                    display_name="MSI Claw 7 AI+",
                    vendor=vendor or "MSI",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_msi_claw",
                ),
                check_services,
            )

        if ("claw" in combined or "a2vm" in combined) and ("micro-star" in combined or "msi" in combined):
            return self._with_handheld_conflicts(
                PlatformProfile(
                    category="msi_claw",
                    display_name="MSI Claw",
                    vendor=vendor or "MSI",
                    product_name=product,
                    has_native_rgb=True,
                    recommendation_key="platform_rec_msi_claw",
                ),
                check_services,
            )

        # 5. Generic PC / HTPC / Steam Deck
        return PlatformProfile(
            category="generic",
            display_name=product or "Generic PC",
            vendor=vendor or "",
            product_name=product or "",
            has_native_rgb=False,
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
