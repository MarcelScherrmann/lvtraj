"""The typed case, the schema and the example file must agree on every name."""
import dataclasses

import pytest
from lxml import etree

from conftest import CASE
from lvtraj import config


def leaves(value, path=""):
    """{element path: value} of everything in a case."""
    if not dataclasses.is_dataclass(value):
        return {path: value}
    return {name: leaf for field in dataclasses.fields(value)
            for name, leaf in leaves(getattr(value, field.name), f"{path}/{field.name}".strip("/")).items()}


def test_every_element_of_the_file_reaches_the_case():
    """A field that is missing in the dataclasses would drop an input without a word."""
    root = etree.parse(str(CASE)).getroot()
    in_file = {root.getroottree().getelementpath(element) for element in root.iter("*")
               if len(element) == 0 and element.tag != "limit"}
    in_case = set(leaves(config.load(CASE))) - {"name", "source_xml", "path_constraints/limits"}
    assert in_case == in_file
    assert len(config.load(CASE).path_constraints.limits) == len(root.findall("path_constraints/limit"))


def test_case_cannot_be_changed_after_loading():
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.load(CASE).stage1.dry_mass_kg = 1.0


@pytest.mark.parametrize("value", [2, 2.0, "2"])
def test_counts_accept_whole_numbers(value):
    """A sweep passes every value as a float."""
    engines = config.load(CASE, {"recovery/entry/engines": value}).recovery.entry.engines
    assert engines == 2 and isinstance(engines, int)


def test_count_rejects_a_fraction():
    with pytest.raises(config.ConfigError, match="2.5"):
        config.load(CASE, {"recovery/entry/engines": 2.5})
