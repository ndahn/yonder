"""The attribute widgets of the section panel."""

from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.types import Soundbank
from yonder.types.base_types import (
    RTPCRamping,
    StateGroup,
    StateTransition,
    SwitchGroup,
)
from yonder.types.sections import (
    Section,
    STIDSection,
    STIDSectionEntry,
    STMGSection,
)

from dpg_helpers import click, click_remove, find_items, trigger


class SectionPanel:
    def __init__(self, bnk: Soundbank, section: Section):
        from yonder.gui.panels.section_widgets import create_section_widgets

        self.changed = 0

        def on_section_changed(sender, sec, user_data) -> None:
            assert sec is section
            self.changed += 1

        with dpg.window() as self.window:
            self.tag = dpg.generate_uuid()
            create_section_widgets(bnk, section, on_section_changed, tag=self.tag)

        # Hash widgets report their initial value
        self.changed = 0

    def widget(self, label: str) -> int | str:
        items = find_items(self.window, label=label)
        assert items, label
        return items[0]


@pytest.fixture
def demo(demo_bank_path) -> Soundbank:
    return Soundbank.load(demo_bank_path)


def test_bkhd_section(demo: Soundbank, dpg_ctx):
    bkhd = demo.sections["BKHD"]
    panel = SectionPanel(demo, bkhd)

    trigger(panel.widget("version"), 150)
    assert bkhd.version == 150
    assert panel.changed == 1


def test_stid_section(demo: Soundbank, dpg_ctx):
    stid = STIDSection(entries=[STIDSectionEntry(calc_hash("cs_main"), 7, "cs_main")])
    panel = SectionPanel(demo, stid)

    inputs = find_items(panel.window, type="mvAppItemType::mvInputText")
    bnk_id_input, name_input = inputs[-2:]
    trigger(name_input, "cs_smain")
    assert stid.entries[0].name == "cs_smain"
    assert stid.entries[0].name_length == len("cs_smain")
    trigger(bnk_id_input, str(calc_hash("cs_smain")))
    assert stid.entries[0].bnk_id == calc_hash("cs_smain")

    click(panel.window, "+ Add Bank")
    assert len(stid.entries) == 2
    table = find_items(panel.window, type="mvAppItemType::mvTable")[0]
    click_remove(table, 0)
    assert [e.name for e in stid.entries] == [""]
    assert panel.changed == 4


@pytest.fixture
def stmg() -> STMGSection:
    return STMGSection(
        state_groups=[
            StateGroup(
                calc_hash("BgmEnemyType"),
                500,
                transitions=[StateTransition(1, 2, 100)],
            )
        ],
        switch_groups=[SwitchGroup(calc_hash("SwitchMaterial"), 0, 0)],
        ramping_params=[RTPCRamping(calc_hash("Volume"), 0, 0, 1.0, 2.0, 0)],
    )


def test_stmg_section(demo: Soundbank, dpg_ctx, stmg: STMGSection):
    panel = SectionPanel(demo, stmg)

    trigger(panel.widget("volume_threshold"), -80.0)
    assert stmg.volume_threshold == -80.0
    trigger(panel.widget("max_voice_instances"), 200)
    assert stmg.max_voice_instances == 200
    assert dpg.get_item_configuration(panel.widget("max_voice_instances"))[
        "min_clamped"
    ]

    trigger(panel.widget("state_groups:0/default_transition_time"), 1000)
    assert stmg.state_groups[0].default_transition_time == 1000
    trigger(panel.widget("state_groups:0/transitions:0/transition_time"), 50)
    assert stmg.state_groups[0].transitions[0].transition_time == 50
    trigger(panel.widget("ramping_params:0/ramp_up"), 3.0)
    assert stmg.ramping_params[0].ramp_up == 3.0


def test_stmg_switch_group_rtpc_type(demo: Soundbank, dpg_ctx, stmg: STMGSection):
    from yonder.enums import RtpcType

    panel = SectionPanel(demo, stmg)
    trigger(panel.widget("switch_groups:0/rtpc_type"), RtpcType.Modulator.name)
    assert stmg.switch_groups[0].rtpc_type == RtpcType.Modulator
    # The section must still serialize
    stmg.to_dict()
