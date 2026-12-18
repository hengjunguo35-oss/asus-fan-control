"""Read-only machine identity helpers (registry based, no admin required)."""

from __future__ import annotations

import platform
from dataclasses import asdict, dataclass
from typing import Optional

VERIFIED_MODELS = frozenset({"FX608LMG"})


def is_verified_model(model: str) -> bool:
    """True when the SMBIOS product string names a verified model.

    ASUS reports the product as e.g. ``"TX Gaming FX608LMG"`` rather than the
    bare model code, so match the verified model code at the end of the name.
    """
    upper = (model or "").strip().upper()
    for token in VERIFIED_MODELS:
        if upper == token:
            return True
        if upper.endswith(token) and len(upper) > len(token):
            if upper[-len(token) - 1] in " -_/":
                return True
    return False


@dataclass(frozen=True)
class MachineInfo:
    model: str = "Unknown"
    manufacturer: str = "Unknown"
    bios_version: str = "Unknown"
    bios_date: str = ""
    os: str = ""

    @property
    def verified(self) -> bool:
        return is_verified_model(self.model)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["verified"] = self.verified
        return data


def _read_bios_registry() -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS"
        ) as key:
            for name, label in (
                ("SystemProductName", "model"),
                ("SystemManufacturer", "manufacturer"),
                ("BIOSVersion", "bios_version"),
                ("BIOSReleaseDate", "bios_date"),
            ):
                try:
                    value, _kind = winreg.QueryValueEx(key, name)
                    values[label] = str(value).strip()
                except OSError:
                    pass
    except Exception:
        pass
    return values


def read_machine_info() -> MachineInfo:
    values = _read_bios_registry()
    os_name = platform.platform(terse=False)
    return MachineInfo(
        model=values.get("model", "Unknown"),
        manufacturer=values.get("manufacturer", "Unknown"),
        bios_version=values.get("bios_version", "Unknown"),
        bios_date=values.get("bios_date", ""),
        os=os_name,
    )


def read_model(model: Optional[str] = None) -> str:
    return model if model is not None else read_machine_info().model
