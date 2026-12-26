"""Core Location: this computer does not say where it is. Programs hear what they would hear on a Mac whose Location Services are off,
and go on without a place. Locations a program makes itself (from two numbers) work: they can be asked, compared and measured."""

from __future__ import annotations

import math
import time

from .dispatch import later
from .foundation import fill_error, from_python, new_string
from .foundation_time import new_date
from .objc import KNOWN_STRING_CONSTANTS, Runtime, classmethod_, host_class, method

for _name, _super in (("CLLocationManager", "NSObject"), ("CLLocation", "NSObject"), ("CLHeading", "NSObject"), ("CLRegion", "NSObject"),
                      ("CLCircularRegion", "CLRegion"), ("CLGeocoder", "NSObject"), ("CLPlacemark", "NSObject")):
    host_class(_name, _super)

KNOWN_STRING_CONSTANTS["_kCLErrorDomain"] = "kCLErrorDomain"
DENIED = 2                                                # kCLAuthorizationStatusDenied
ERROR_DENIED, ERROR_NETWORK = 1, 2                        # kCLErrorDenied, kCLErrorNetwork
EARTH = 6371008.8                                         # its mean radius in meters


def _error(R: Runtime, code: int, text: str) -> int:
    return fill_error(R, R.alloc(R.host("NSError")), new_string(R, "kCLErrorDomain"), code, from_python(R, {"NSLocalizedDescription": text}))


# ======================================================================= the manager

def _tell(R: Runtime, manager: int, sel: str, *args) -> None:
    """The program's delegate hears of it a moment later."""
    def run():
        delegate = R.state.get(("location-delegate", manager), 0)
        if delegate and R.responds(delegate, sel):
            R.send(delegate, sel, manager, *(a() if callable(a) else a for a in args))
    later(R, 0.0, run)


@method("CLLocationManager", "delegate")
def _delegate(R, obj, sel):
    R.ret(R.state.get(("location-delegate", obj), 0))


@method("CLLocationManager", "setDelegate:")
def _set_delegate(R, obj, sel):
    R.state[("location-delegate", obj)] = delegate = R.x(2)
    if delegate:
        _changed(R, obj)


def _changed(R: Runtime, obj: int) -> None:
    delegate = R.state.get(("location-delegate", obj), 0)
    if delegate and R.responds(delegate, "locationManagerDidChangeAuthorization:"):
        _tell(R, obj, "locationManagerDidChangeAuthorization:")
    else:
        _tell(R, obj, "locationManager:didChangeAuthorizationStatus:", DENIED)


@classmethod_("CLLocationManager", "locationServicesEnabled", "headingAvailable", "significantLocationChangeMonitoringAvailable",
              "isMonitoringAvailableForClass:", "isRangingAvailable")
def _nothing_available(R, cls, sel):
    R.ret(0)


@classmethod_("CLLocationManager", "authorizationStatus")
@method("CLLocationManager", "authorizationStatus")
def _status(R, obj, sel):
    R.ret(DENIED)


@method("CLLocationManager", "accuracyAuthorization")
def _accuracy(R, obj, sel):
    R.ret(1)                                              # reduced


@method("CLLocationManager", "requestWhenInUseAuthorization", "requestAlwaysAuthorization")
def _ask(R, obj, sel):
    _changed(R, obj)


@method("CLLocationManager", "startUpdatingLocation", "requestLocation", "startMonitoringSignificantLocationChanges")
def _start(R, obj, sel):
    _tell(R, obj, "locationManager:didFailWithError:", lambda: _error(R, ERROR_DENIED, "Location Services are not available on this computer."))


@method("CLLocationManager", "stopUpdatingLocation", "stopMonitoringSignificantLocationChanges", "startUpdatingHeading", "stopUpdatingHeading",
        "startMonitoringForRegion:", "stopMonitoringForRegion:", "allowDeferredLocationUpdatesUntilTraveled:timeout:")
def _no_effect(R, obj, sel):
    pass


@method("CLLocationManager", "location", "heading")
def _nowhere(R, obj, sel):
    R.ret(0)


_NUMBERS = {"desiredAccuracy": -1.0, "distanceFilter": -1.0}


@method("CLLocationManager", *_NUMBERS)
def _number(R, obj, sel):
    R.ret_d(R.state.get((sel, obj), _NUMBERS[sel]))


@method("CLLocationManager", "setDesiredAccuracy:", "setDistanceFilter:")
def _set_number(R, obj, sel):
    R.state[(sel[3].lower() + sel[4:-1], obj)] = R.d(0)


# ======================================================================= places

class Place:
    def __init__(self, latitude: float, longitude: float, altitude: float = 0.0, horizontal: float = 0.0, vertical: float = -1.0, when: int = 0):
        self.latitude, self.longitude, self.altitude = latitude, longitude, altitude
        self.horizontal, self.vertical, self.when = horizontal, vertical, when


def distance(a: Place, b: Place) -> float:
    """Meters along the ground."""
    p, q = math.radians(a.latitude), math.radians(b.latitude)
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(b.longitude - a.longitude) / 2) ** 2
    return 2 * EARTH * math.asin(min(1.0, math.sqrt(h)))


@method("CLLocation", "initWithLatitude:longitude:", "initWithCoordinate:altitude:horizontalAccuracy:verticalAccuracy:timestamp:")
def _init_place(R, obj, sel):
    count = 2 if sel.startswith("initWithLatitude") else 5
    numbers, when = [R.d(i) for i in range(count)], R.x(2) if count > 2 else 0
    R.state[obj] = Place(*numbers, when=when or new_date(R, time.time()))
    R.ret(obj)


def _place(R: Runtime, obj: int) -> Place:
    p = R.state.get(obj)
    return p if isinstance(p, Place) else Place(0.0, 0.0)


@method("CLLocation", "coordinate")
def _coordinate(R, obj, sel):
    p = _place(R, obj)
    R.ret_d(p.latitude, p.longitude)


@method("CLLocation", "altitude", "horizontalAccuracy", "verticalAccuracy", "speed", "course")
def _measure(R, obj, sel):
    p = _place(R, obj)
    R.ret_d({"altitude": p.altitude, "horizontalAccuracy": p.horizontal, "verticalAccuracy": p.vertical}.get(sel, -1.0))


@method("CLLocation", "timestamp")
def _timestamp(R, obj, sel):
    R.ret(_place(R, obj).when)


@method("CLLocation", "distanceFromLocation:")
def _distance(R, obj, sel):
    R.ret_d(distance(_place(R, obj), _place(R, R.x(2))))


# ======================================================================= names of places: these come from Apple's servers

@method("CLGeocoder", "geocodeAddressString:completionHandler:", "reverseGeocodeLocation:completionHandler:")
def _geocode(R, obj, sel):
    from .objc import call_block

    block = R.x(3) and R.send(R.x(3), "copy")
    if block:
        later(R, 0.0, lambda: call_block(R, block, 0, _error(R, ERROR_NETWORK, "The names of places are not available on this computer.")))


@method("CLGeocoder", "isGeocoding", "cancelGeocode")
def _not_geocoding(R, obj, sel):
    R.ret(0)
