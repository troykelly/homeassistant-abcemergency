"""Keep geo_location.py docstring examples on the generic placeholder zone.

Refs #194: docstrings previously used 'Treehouse' as the example zone title
and entity prefix. They must use the generic placeholder convention instead.
"""

from __future__ import annotations

import inspect

from custom_components.abcemergency import geo_location


def test_geo_location_source_has_no_treehouse_in_file() -> None:
    """The module source must not contain the word 'treehouse' anywhere."""
    source = inspect.getsource(geo_location)
    assert "treehouse" not in source.lower()


def test_get_instance_source_docstring_uses_placeholder_zone_title() -> None:
    """_get_instance_source docstring must use the placeholder zone title."""
    doc = geo_location._get_instance_source.__doc__ or ""
    assert "ABC Emergency (Your Zone)" in doc


def test_geolocation_event_init_docstring_uses_placeholder_prefix() -> None:
    """ABCEmergencyGeolocationEvent.__init__ docstring must use the placeholder prefix."""
    doc = geo_location.ABCEmergencyGeolocationEvent.__init__.__doc__ or ""
    assert "abc_emergency_your_zone" in doc


def test_manager_init_docstring_uses_placeholder_prefix() -> None:
    """The manager's __init__ docstring must use the placeholder prefix."""
    manager_cls = geo_location.ABCEmergencyGeoLocationManager
    doc = manager_cls.__init__.__doc__ or ""
    assert "abc_emergency_your_zone" in doc
