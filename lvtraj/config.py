"""XML case loading. The file is XSD-validated and cross-checked; anything missing or inconsistent raises."""
from collections.abc import Mapping
from dataclasses import is_dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, get_type_hints

from lxml import etree

from .case import Case, Limit, PathConstraints

XSD = Path(__file__).with_name("vehicle.xsd")
NUMBER_LIST = tuple[float, ...]


class ConfigError(ValueError):
    pass


def _limit(element):
    return Limit(id=element.get("id"), quantity=element.get("quantity"), phases=tuple(element.get("phases").split()),
                 value=float(element.text))


def _convert(element, target: Any) -> Any:
    """The element as `target`: a number, text, a list of numbers, or a dataclass with the names of its children."""
    if not is_dataclass(target):
        text = element.text.strip()
        return tuple(float(number) for number in text.split()) if target == NUMBER_LIST else target(text)
    values = {name: _convert(element.find(name), field_type) for name, field_type in get_type_hints(target).items()
              if name != "limits"}
    if target is PathConstraints:
        values["limits"] = tuple(_limit(child) for child in element.findall("limit"))
    return target(**values)


def _override_text(value) -> str:
    """Whole numbers without a decimal point, because the schema does not accept 3.0 for a count."""
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def load(path, overrides: Mapping[str, Any] | None = None) -> Case:
    """Load a case. `overrides` maps element paths ('stage1/dry_mass_kg') to values, applied before validation."""
    return _load(etree.parse(str(path), _parser()), path, overrides or {})


def with_mode(case: Case, mode: str) -> Case:
    """The same case with another recovery mode. It is checked again, because some checks depend on the mode."""
    tree = etree.ElementTree(etree.fromstring(case.source_xml, _parser()))
    return _load(tree, case.name, {"recovery/mode": mode})


def _parser():
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _load(tree, path, overrides: Mapping[str, Any]) -> Case:
    root = tree.getroot()
    for key, value in overrides.items():
        hits = root.findall(key)
        if len(hits) != 1:
            raise ConfigError(f"override '{key}' matches {len(hits)} elements, expected exactly 1")
        hits[0].text = _override_text(value)
    schema = etree.XMLSchema(etree.parse(str(XSD)))
    if not schema.validate(tree):
        raise ConfigError(f"{path} is invalid:\n" + "\n".join(
            f"  line {error.line}: {error.message}" for error in schema.error_log))
    sections = {name: _convert(root.find(name), section) for name, section in get_type_hints(Case).items()
                if is_dataclass(section)}
    case = Case(name=root.get("name"), source_xml=etree.tostring(tree, encoding="unicode") + "\n", **sections)
    _check(case)
    return case


def _check(c: Case):
    def need(ok, msg):
        if not ok:
            raise ConfigError(msg)
    need(c.orbit.apogee_km >= c.orbit.perigee_km, "apogee below perigee")
    need(c.orbit.perigee_km >= 120, "perigee below 120 km")
    need(c.orbit.perigee_km <= 1000, "perigee above 1000 km, where the atmosphere table ends")
    i = c.orbit.inclination_deg
    lat = abs(c.launch_site.latitude_deg)
    need(lat + 0.1 <= i <= 180 - lat - 0.1,
         "inclination must exceed the launch latitude by at least 0.1 deg: a direct ascent cannot reach a lower "
         "one, and equality makes the constraint singular")
    need(c.numerics.mesh_scale >= 0.3, "mesh_scale below 0.3 is too coarse")
    for name, a in (("stage1/aero_ascent", c.stage1.aero_ascent), ("stage1/aero_descent", c.stage1.aero_descent),
                    ("stage2/aero", c.stage2.aero)):
        need(len(a.mach) == len(a.ca) >= 2, f"{name}: mach and ca need equal length >= 2")
        need(all(q > p for p, q in pairwise(a.mach)), f"{name}: mach must increase")
        need(a.mach[0] == 0, f"{name}: mach must start at 0")
    seen: dict[tuple[str, str], str] = {}
    for lim in c.path_constraints.limits:
        need(lim.phases, f"limit '{lim.id}' names no phases")
        for p in lim.phases:
            other = seen.setdefault((lim.quantity, p), lim.id)
            need(other == lim.id and lim.phases.count(p) == 1,
                 f"{lim.quantity} in phase '{p}' is limited twice ('{other}', '{lim.id}')")
    for name, duration in vars(c.phase_durations).items():
        need(duration.max_duration_s > duration.min_duration_s, f"{name}: max_duration_s <= min_duration_s")
    r = c.recovery
    if r.mode != "expendable":
        for n in ("boostback", "entry", "landing"):
            b = getattr(r, n)
            need(b.engines <= c.stage1.engine_count, f"{n}: more engines than installed")
            need(b.max_duration_s > b.min_duration_s, f"{n}: max_duration_s <= min_duration_s")
            need(b.throttle_max > c.stage1.engine.throttle_min, f"{n}: throttle_max <= engine throttle_min")
        need(r.max_landing_tilt_deg < 90, "landing tilt must be below 90 deg")
