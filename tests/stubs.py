"""
Make astro.py importable where astropy/geopy/timezonefinder are not installed
(like this sandbox), so its PURE functions can be unit-tested.

Only modules that are genuinely missing are stubbed; with the real packages
installed this does nothing. A stubbed module raises if anything tries to
use it for real (e.g. a Time or EarthLocation call), so a test that
accidentally needs astropy fails loudly instead of passing on a mock.
"""
import importlib
import sys
import types


class _Unavailable(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def _boom(*args, **kwargs):
            raise RuntimeError(
                f"{self.__name__}.{name} was called but the real package is "
                "not installed (test stub)"
            )
        return _boom


def _missing(name: str) -> bool:
    try:
        importlib.import_module(name)
        return False
    except Exception:
        return True


_NAMES = ("astropy", "astropy.units", "astropy.time", "astropy.coordinates",
          "geopy", "geopy.geocoders", "timezonefinder")


def import_with_stubs(module_name: str):
    """
    Import `module_name` (which imports astropy/geopy/timezonefinder at top level)
    with any missing heavy package temporarily stubbed, then REMOVE the stubs
    again. They must not stay in sys.modules: other tests probe `import astropy`
    to decide whether to skip, and a lingering stub would make them think it is
    installed. A stub raises if anything actually calls into it.
    """
    if module_name in sys.modules:
        return sys.modules[module_name]
    added = []
    for name in _NAMES:
        if name not in sys.modules and _missing(name):
            sys.modules[name] = _Unavailable(name)
            added.append(name)
    try:
        return importlib.import_module(module_name)
    finally:
        for name in added:
            sys.modules.pop(name, None)


def import_astro():
    return import_with_stubs("astro")
