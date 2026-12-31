"""XML case loading. The file is XSD-validated and cross-checked; anything missing or inconsistent raises."""
from pathlib import Path
from types import SimpleNamespace
from itertools import pairwise
from lxml import etree

XSD = Path(__file__).with_name("vehicle.xsd")
_INT = {"engines", "engine_count", "ipopt_max_iter", "max_refinements"}


class ConfigError(ValueError):
    pass


def _convert(el):
    if el.tag == "path_constraints":
        out = SimpleNamespace(limits=[SimpleNamespace(id=k.get("id"), quantity=k.get("quantity"),
                                                      phases=k.get("phases").split(), value=float(k.text))
                                      for k in el.findall("limit")])
        for n in ("ascent_nose_radius_m", "return_nose_radius_m"):
            setattr(out, n, float(el.find(n).text))
        return out
    kids = [k for k in el if isinstance(k.tag, str)]
    if kids:
        return SimpleNamespace(**{k.tag: _convert(k) for k in kids})
    text = el.text.strip()
    if el.tag == "mode":
        return text
    if el.tag in ("mach", "ca"):
        return [float(v) for v in text.split()]
    return int(text) if el.tag in _INT else float(text)


def load(path, overrides=None):
    """Load a case. `overrides` maps element paths ('stage1/dry_mass_kg') to values, applied before validation.

    `source_xml` of the returned case is the text of the file with the overrides applied.
    """
    return _load(etree.parse(str(path), _parser()), path, overrides)


def _parser():
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _load(tree, path, overrides):
    root = tree.getroot()
    for key, value in (overrides or {}).items():
        hits = root.findall(key)
        if len(hits) != 1:
            raise ConfigError(f"override '{key}' matches {len(hits)} elements, expected exactly 1")
        hits[0].text = str(value)
    schema = etree.XMLSchema(etree.parse(str(XSD)))
    if not schema.validate(tree):
        raise ConfigError(f"{path} is invalid:\n" + "\n".join(
            f"  line {error.line}: {error.message}" for error in schema.error_log))
    cfg = _convert(root)
    cfg.name = root.get("name")
    cfg.source_xml = etree.tostring(tree, encoding="unicode") + "\n"
    _check(cfg)
    return cfg


def _check(c):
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


def with_mode(cfg, mode):
    """The same case with another recovery mode. It is checked again, because some checks depend on the mode."""
    tree = etree.ElementTree(etree.fromstring(cfg.source_xml, _parser()))
    return _load(tree, cfg.name, {"recovery/mode": mode})
