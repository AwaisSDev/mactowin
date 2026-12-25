"""Shared types for framework detectors and converters."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..bundle import MacBundle

FULL = "full"          # maclayer can produce a working Windows build
PARTIAL = "partial"    # converts, but some parts (native plugins...) need attention
NONE = "none"          # cannot be converted automatically


@dataclass
class Detection:
    framework: str
    title: str
    support: str
    confidence: float = 1.0
    version: Optional[str] = None
    evidence: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    data: Dict[str, Any] = field(default_factory=dict)

    @property
    def display(self) -> str:
        return f"{self.title} {self.version}" if self.version else self.title

    def to_dict(self) -> dict:
        return {
            "framework": self.framework,
            "title": self.title,
            "version": self.version,
            "support": self.support,
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence,
            "notes": self.notes,
        }


@dataclass
class ConvertContext:
    out_dir: Path               # the app folder being produced (dist/<App>-win-x64)
    arch: str = "x64"           # x64 | arm64 | ia32
    runtime_version: Optional[str] = None  # override detected runtime version
    console: bool = False       # build console-subsystem launchers
    icon_entries: Optional[List[Tuple[int, bytes]]] = None
    exe_name: str = "App"
    warnings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    options: Dict[str, Any] = field(default_factory=dict)

    def warn(self, msg: str) -> None:
        from ..util import Log

        Log.warn(msg)
        self.warnings.append(msg)

    def note(self, msg: str) -> None:
        from ..util import Log

        Log.info(msg)
        self.notes.append(msg)


@dataclass
class ConvertResult:
    main_exe: Path
    runtime: str
    extra: Dict[str, Any] = field(default_factory=dict)


class Converter:
    """Base class. Subclasses implement detect(); convertible ones also convert()."""

    name = "base"
    title = "Base"
    can_convert = True

    def detect(self, bundle: MacBundle) -> Optional[Detection]:
        raise NotImplementedError

    def convert(self, bundle: MacBundle, det: Detection, ctx: ConvertContext) -> ConvertResult:
        raise NotImplementedError

    # helpers shared by converters ---------------------------------------
    def version_info(self, bundle: MacBundle, ctx: ConvertContext, filename: str) -> dict:
        return {
            "product_name": bundle.name,
            "file_description": bundle.name,
            "company": ctx.options.get("company") or _company_from_id(bundle.identifier) or bundle.name,
            "version": bundle.version,
            "copyright": bundle.copyright,
            "original_filename": filename,
            "internal_name": bundle.name,
        }


def _company_from_id(identifier: str) -> str:
    parts = identifier.split(".")
    if len(parts) >= 2 and parts[0] in ("com", "org", "net", "io", "app", "dev", "co"):
        return parts[1].capitalize()
    return ""
