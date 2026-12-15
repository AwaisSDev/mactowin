"""Framework detectors/converters, in priority order."""

from .base import FULL, NONE, PARTIAL, ConvertContext, ConvertResult, Converter, Detection
from .electron import ElectronConverter
from .godot import GodotConverter
from .java import JavaConverter
from .love import LoveConverter
from .native import (DotNetDetector, FlutterDetector, NativeDetector, QtDetector, TauriDetector, UnityDetector,
                     WebKitWrapperDetector)
from .nwjs import NWjsConverter
from .python_app import PythonConverter
from .renpy import RenPyConverter

# Order matters: specific runtimes first, generic "native" analysis last.
CONVERTERS = [
    ElectronConverter(),
    NWjsConverter(),
    GodotConverter(),
    LoveConverter(),
    RenPyConverter(),
    JavaConverter(),
    PythonConverter(),
    UnityDetector(),
    FlutterDetector(),
    TauriDetector(),
    QtDetector(),
    DotNetDetector(),
    WebKitWrapperDetector(),
    NativeDetector(),
]

BY_NAME = {c.name: c for c in CONVERTERS}

__all__ = ["CONVERTERS", "BY_NAME", "FULL", "PARTIAL", "NONE", "ConvertContext", "ConvertResult", "Converter",
           "Detection"]
