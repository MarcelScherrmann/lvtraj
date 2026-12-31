"""The phase table is the single definition of the phases, so everything that names them has to agree with it."""
from lxml import etree

import pytest

from conftest import CASE, MODES, ROOT
from lvtraj import config, limits, phases

SCHEMA = etree.parse(str(ROOT / "lvtraj/vehicle.xsd"))
XSD = {"xs": "http://www.w3.org/2001/XMLSchema"}


@pytest.fixture(params=MODES)
def case(request):
    return config.load(CASE, {"recovery/mode": request.param})


def test_schema_accepts_limits_for_exactly_the_phases_in_the_table(case):
    accepted = SCHEMA.xpath("//xs:enumeration[@value='rise']/../xs:enumeration/@value", namespaces=XSD)
    assert accepted == [phase.name for phase in phases.all_phases(case)]


def test_every_phase_has_one_place_for_its_duration(case):
    """A section of `phase_durations`, or for a return burn the section of the burn."""
    burns = {"boostback", "entry", "landing"}
    assert set(vars(case.phase_durations)) | burns | {"s2_coast"} == {phase.name for phase in phases.all_phases(case)}


def test_modes_fly_the_ascent_then_their_return(case):
    flight = phases.flown_phases(case)
    returning = [phase.is_return for phase in flight.values()]
    assert returning == sorted(returning)
    assert any(returning) == (case.recovery.mode != "expendable")
    assert ("boostback" in flight) == (case.recovery.mode == "rtls")


def test_engines_run_exactly_where_there_is_throttle(case):
    for phase in phases.all_phases(case):
        assert (phase.engines_running > 0) == (phase.throttle[1] > 0), phase.name


def test_every_quantity_in_the_schema_has_a_constraint():
    quantities = SCHEMA.xpath("//xs:enumeration[@value='heat_flux_W_m2']/../xs:enumeration/@value", namespaces=XSD)
    assert set(quantities) == set(limits.CONSTRAINTS)
