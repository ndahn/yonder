from typing import Any, Callable, Iterable
from pathlib import Path
from docstring_parser import parse as doc_parse
import webbrowser
from dearpygui import dearpygui as dpg

from yonder import Soundbank, HIRCNode, Hash
from yonder.hash import lookup_name
from yonder.types import (
    Action,
    ActorMixer,
    Attenuation,
    Bus,
    Event,
    LayerContainer,
    MusicRandomSequenceContainer,
    MusicSegment,
    MusicSwitchContainer,
    MusicTrack,
    RandomSequenceContainer,
    Sound,
    State,
    SwitchContainer,
)
from yonder.types.action import ActionParams, get_valid_action_scopes
from yonder.util import logger, to_typed_dict
from yonder.types.base_types import (
    ConversionTable,
    ClipAutomation,
    BankSourceData,
    MusicTransitionRule,
    DecisionTreeNode,
    RTPC,
    Layer,
    StateChunk,
    SwitchPackage,
    PropRangedModifier,
)
from yonder.types.mixins import PropertyMixin
from yonder.enums import (
    ActionType,
    ActionScope,
    SourceType,
    CurveScaling,
    AttenuationProperty,
    ClipAutomationType,
    PropID,
    MarkerId,
    RandomMode,
    PlaybackMode,
    GroupType,
)
from yonder.wem import wav2wem, create_prefetch_wem
from yonder.gui import style
from yonder.gui.config import get_config
from yonder.gui.helpers import GraphCurve, get_sound_path
from yonder.gui.designer.graph_designer_node import can_reference
from yonder.gui.localization import µ
from yonder.game.data import AmxData
from ..widgets.decision_tree_editor import add_decision_tree_editor
from ..widgets.marker_editor import add_marker_editor
from ..widgets.paragraphs import add_paragraphs
from ..widgets.generic_input_widget import add_generic_widget, is_simple_type
from ..widgets.loading_indicator import loading_indicator
from ..widgets.properties_table import add_properties_table
from ..widgets.rtpc_table import add_rtpc_table
from ..widgets.states_table import add_states_table
from ..widgets.signal_preview import add_signal_preview
from ..widgets.transition_matrix import add_transition_matrix
from ..widgets.editable_table import add_widget_table, add_curves_table, add_nodes_table
from ..widgets.hash_widget import add_hash_widget
from ..widgets.select_node import add_select_node, add_select_actormixer


def create_node_widgets(
    bnk: Soundbank,
    node: HIRCNode,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, int | HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    tag: str = 0,
    parent: str = 0,
    user_data: Any = None,
) -> str:
    if not tag:
        tag = dpg.generate_uuid()

    with loading_indicator(µ("loading...", "loading")):
        with dpg.group(tag=tag, parent=parent):
            # Heading
            with dpg.group(horizontal=True, horizontal_spacing=4):
                doc = doc_parse(type(node).__doc__)
                color = style.type_colors.get(node.type_name, style.white)

                dpg.add_text(node.type_name, color=color)
                if doc.short_description or doc.long_description:
                    with dpg.tooltip(dpg.last_item()):
                        if doc.short_description:
                            add_paragraphs(doc.short_description)
                        if doc.long_description:
                            add_paragraphs(doc.long_description)

                link = node.wwise_link
                if link:
                    dpg.add_button(
                        label="?",
                        small=True,
                        callback=lambda s, a, u: webbrowser.open(u),
                        user_data=link,
                    )
                    # dpg.bind_item_theme(dpg.last_item(), style.themes.link_button)
                    with dpg.tooltip(dpg.last_item()):
                        dpg.add_text("Open documentation")

            with dpg.group(horizontal=True):
                dpg.add_text("#")
                add_hash_widget(
                    node.id,
                    None,
                    hash_label=None,
                    allow_edit_hash=False,
                    allow_edit_name=False,
                    width=-300,
                    tag=f"{tag}_nid",
                )
                dpg.add_button(
                    label=µ("Rename"),
                    callback=lambda s, a, u: rename_node(
                        bnk,
                        node,
                        on_structure_changed,
                        base_tag=tag,
                        user_data=user_data,
                    ),
                    tag=f"{tag}_nid_rename",
                )

            with dpg.tree_node(label=µ("Relations"), span_full_width=True):
                if hasattr(node, "parent"):
                    parent_node = bnk.get(node.parent, node.parent)
                    root = bnk.get_branch_root(node)

                    if root and not isinstance(node, (Event, Action, ActorMixer)):

                        def on_amx_changed(
                            sender: str, amx: AmxData, cb_user_data: Any
                        ) -> None:
                            # The branch root is what hangs below the actor mixer
                            new_amx = bnk.get(amx.nid)
                            if new_amx:
                                bnk.move_node(root, new_amx)
                            else:
                                # Actor mixers from other soundbanks
                                prev_amx = bnk.get(root.parent)
                                if prev_amx:
                                    prev_amx.detach(root.id)
                                root.parent = amx.nid

                            on_structure_changed()

                        amx = root.parent
                        with dpg.group(horizontal=True):
                            dpg.add_text(
                                "ActorMixer:", tag=f"{tag}/amx_is", bullet=True
                            )
                            add_select_actormixer(
                                bnk,
                                None,
                                on_amx_changed,
                                default=amx,
                                textbox_width=240,
                            )

                    def on_parent_changed(
                        sender: str, new_parent: HIRCNode | int, cb_user_data: Any
                    ) -> None:
                        new_parent = bnk.get(new_parent, new_parent)
                        if isinstance(new_parent, HIRCNode):
                            try:
                                bnk.move_node(node, new_parent)
                            except ValueError as e:
                                logger.error(str(e))
                        else:
                            logger.error(f"Node {new_parent} not found")

                        # Also shows the previous parent again if this failed
                        on_structure_changed()

                    with dpg.group(horizontal=True):
                        dpg.add_text("Parent:    ", tag=f"{tag}/parent_is", bullet=True)
                        add_select_node(
                            bnk,
                            None,
                            on_parent_changed,
                            node_filter=lambda n: hasattr(n, "children")
                            and can_reference(type(n), type(node)),
                            default=parent_node,
                            jump_to=on_node_selected,
                            textbox_width=240,
                        )

                if hasattr(node, "children"):
                    with dpg.tree_node(label=µ("Children"), span_full_width=True):
                        for child_id in node.children:
                            child = bnk.get(child_id, child_id)
                            add_node_link(
                                bnk,
                                child,
                                on_structure_changed,
                                on_node_selected,
                                allow_select=False,
                            )

                if isinstance(node, Action):
                    with dpg.group(horizontal=True):
                        dpg.add_text(µ("Target: "), bullet=True)
                        add_action_target(
                            bnk,
                            node,
                            on_structure_changed,
                            on_node_selected,
                            user_data=user_data,
                        )
                else:
                    actions = [
                        a
                        for a in bnk.query(node_type=Action)
                        if a.external_id == node.id
                    ]
                    if actions:
                        with dpg.tree_node(label=µ("Actions"), span_full_width=True):
                            for act in actions:
                                add_node_link(
                                    bnk,
                                    act,
                                    on_structure_changed,
                                    on_node_selected=on_node_selected,
                                    allow_select=False,
                                )

            dpg.add_spacer(height=3)
            dpg.add_separator()
            dpg.add_spacer(height=3)

            # This may remove or add properties that are handled differently
            try:
                _create_type_specific_attributes(
                    bnk,
                    node,
                    on_node_changed,
                    on_node_selected,
                    on_structure_changed,
                    pin_nodes,
                    base_tag=tag,
                    user_data=user_data,
                )
            except Exception as e:
                dpg.add_text("Error creating node widgets, check logs", color=style.red)
                raise RuntimeError("Error creating node widgets") from e

            dpg.add_spacer(height=5)

            if hasattr(node, "properties"):
                add_node_properties(
                    node,
                    on_node_changed,
                    on_node_selected,
                    base_tag=tag,
                    user_data=user_data,
                )

            if hasattr(node, "rtpcs"):
                add_node_rtpc(
                    bnk,
                    node,
                    on_node_changed,
                    on_node_selected,
                    base_tag=tag,
                    user_data=user_data,
                )

            if hasattr(node, "states"):
                add_node_states(
                    bnk,
                    node,
                    on_node_changed,
                    on_node_selected,
                    base_tag=tag,
                    user_data=user_data,
                )

    return tag


def rename_node(
    bnk: Soundbank,
    node: HIRCNode,
    on_structure_changed: Callable[[], None],
    *,
    base_tag: str = None,
    user_data: Any = None,
) -> None:
    from yonder.gui.dialogs.rename_node_dialog import rename_node_dialog

    def on_node_renamed(node: HIRCNode) -> None:
        if on_structure_changed:
            on_structure_changed()

    rename_node_dialog(bnk, node, on_node_renamed, tag=f"{base_tag}_rename_node")


def add_node_properties(
    node: PropertyMixin,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    *,
    base_tag: str = None,
    user_data: Any = None,
) -> None:
    def on_prop_values_changed(
        sender: str, new_props: dict[PropID, float], cb_user_data: Any
    ) -> None:
        for prop in list(node.properties):
            if prop.prop_id not in new_props:
                node.remove_property(prop.prop_id)
                if prop.prop_id == PropID.AttenuationID:
                    node.set_value("**/enable_attenuation", False)

        for key, val in new_props.items():
            node.set_property(key, val)
            if key == PropID.AttenuationID:
                node.set_value("**/enable_attenuation", True)

        on_node_changed(base_tag, node, user_data)

    def on_prop_ranges_changed(
        sender: str, prop_ranges: dict[PropID, tuple[float, float]], cb_user_data: Any
    ) -> None:
        node.property_ranges[:] = [
            PropRangedModifier(p.value, rmin, rmax)
            for p, (rmin, rmax) in prop_ranges.items()
        ]

        on_node_changed(base_tag, node, user_data)

    prop_ranges_enabled = node.can_randomize_properties()
    prop_ranges = {}

    if prop_ranges_enabled:
        for pr in node.property_ranges:
            prop = PropID(pr.prop_type)
            prop_ranges[prop] = node.get_property_range(prop)

    with dpg.tree_node(
        label=µ("Properties"),
        default_open=bool(node.properties),
        span_full_width=True,
        tag=f"{base_tag}/properties",
    ):
        add_properties_table(
            {p.prop_id: p.value for p in node.properties},
            on_prop_values_changed,
            prop_ranges_enabled=prop_ranges_enabled,
            prop_ranges=prop_ranges,
            on_prop_ranges_changed=on_prop_ranges_changed,
            label=None,
        )


def add_node_rtpc(
    bnk: Soundbank,
    node: HIRCNode,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    *,
    base_tag: str = None,
    user_data: Any = None,
) -> None:
    def on_rtpcs_changed(sender: str, rtpcs: list[RTPC], cb_user_data: Any) -> None:
        node.rtpcs[:] = rtpcs
        on_node_changed(base_tag, node, user_data)

    with dpg.tree_node(
        label=µ("RTPC"),
        default_open=bool(node.rtpcs),
        span_full_width=True,
        tag=f"{base_tag}/rtpc",
    ):
        add_rtpc_table(bnk, node.rtpcs, on_rtpcs_changed, label=None)


def add_node_states(
    bnk: Soundbank,
    node: HIRCNode,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    *,
    base_tag: str = None,
    user_data: Any = None,
) -> None:
    def on_states_changed(sender: str, states: StateChunk, cb_user_data: Any) -> None:
        node.states.state_property_info = states.state_property_info
        node.states.state_property_count = len(states.state_property_info)
        node.states.state_group_chunks = states.state_group_chunks
        node.states.state_group_count = len(states.state_group_chunks)

        on_node_changed(base_tag, node, user_data)

    has_states = bool(node.states.state_property_info or node.states.state_group_chunks)

    with dpg.tree_node(
        label=µ("States"),
        default_open=has_states,
        span_full_width=True,
        tag=f"{base_tag}/states",
    ):
        add_states_table(
            bnk, node.states, on_states_changed, jump_to=on_node_selected, label=None
        )


def add_node_link(
    bnk: Soundbank,
    target: int | HIRCNode,
    on_structure_changed: Callable[[], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    *,
    allow_select: bool = True,
    width: int = 240,
    tag: str = 0,
    user_data: Any = None,
) -> str:
    if not tag:
        tag = dpg.generate_uuid()

    add_select_node(
        bnk,
        None,
        lambda s, a, u: on_structure_changed(),
        default=bnk.get(target, target),
        jump_to=on_node_selected,
        allow_select=allow_select,
        textbox_width=width,
        user_data=user_data,
        tag=tag,
    )

    return tag


def add_action_target(
    bnk: Soundbank,
    action: Action,
    on_structure_changed: Callable[[], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    *,
    width: int = 240,
    user_data: Any = None,
) -> None:
    def on_target_changed(
        sender: str, target: HIRCNode | int, cb_user_data: Any
    ) -> None:
        try:
            action.attach(target)
        except ValueError as e:
            logger.error(str(e))

        # Also shows the previous target again if this failed
        on_structure_changed()

    def is_valid_target(node: HIRCNode) -> bool:
        if action.action_type_enum == ActionType.PlayEvent:
            return isinstance(node, Event)
        return can_reference(Action, type(node))

    add_select_node(
        bnk,
        None,
        on_target_changed,
        node_filter=is_valid_target,
        default=bnk.get(action.external_id, action.external_id),
        jump_to=on_node_selected,
        textbox_width=width,
        user_data=user_data,
    )


def add_change_source_type(
    bnk: Soundbank,
    source: BankSourceData,
    on_source_changed: Callable[[str, tuple[SourceType, Path], Any], None] = None,
    *,
    tag: str = 0,
    user_data: Any = None,
) -> None:
    from yonder.gui.dialogs.choice_dialog import simple_choice_dialog
    from yonder.gui.dialogs.file_dialog import open_file_dialog

    current_source_type = source.source_type
    current_source_id = source.media_information.source_id

    def is_own_sound(wem: Path) -> bool:
        # Never delete sounds found elsewhere, e.g. in the game folder
        own_dirs = (bnk.bnk_dir, bnk.bnk_dir.parent / "wem")
        return any(wem.is_relative_to(d) for d in own_dirs)

    def add_prefetch_snippet(wem: Path) -> None:
        snippet = create_prefetch_wem(wem, out_file=bnk.bnk_dir / wem.name)
        source.media_information.in_memory_media_size = snippet.stat().st_size

    def move_sound_file(new_source_type: SourceType) -> None:
        prefetch = SourceType.PrefetchStreaming

        if current_source_type == prefetch and new_source_type == SourceType.Streaming:
            # Only need to remove the prefetch snippet
            (bnk.bnk_dir / f"{current_source_id}.wem").unlink(missing_ok=True)
            return

        wem = get_sound_path(bnk, current_source_id, current_source_type)
        if not wem:
            logger.error("Wem not found, no files have been moved")
            return

        # Streamed sounds already are where they belong for prefetching
        if not (
            current_source_type == SourceType.Streaming and new_source_type == prefetch
        ):
            new_wem = bnk.add_wem(wem, new_source_type)

            if not new_wem.samefile(wem) and is_own_sound(wem):
                wem.unlink()

            wem = new_wem

        if new_source_type == prefetch:
            add_prefetch_snippet(wem)

    def on_move_sound_file_choice(
        sender: str, choice: int, new_source_type: SourceType
    ) -> None:
        nonlocal current_source_type

        # Without moving the files only the source type changes
        if choice == 0:
            move_sound_file(new_source_type)

        current_source_type = new_source_type
        source.source_type = new_source_type

        if on_source_changed:
            current_wem = get_sound_path(bnk, current_source_id, current_source_type)
            on_source_changed(tag, (current_source_type, current_wem), user_data)

    def on_source_type_changed(
        sender: str, new_source_type: str, user_data: int
    ) -> None:
        new_source_type = SourceType[new_source_type]
        if new_source_type == current_source_type:
            return

        simple_choice_dialog(
            µ("Move sound file to correct location?"),
            [µ("Yes"), µ("No")],
            on_move_sound_file_choice,
            title=µ("Update Source Type"),
            user_data=new_source_type,
        )

    def select_source_file():
        nonlocal current_source_id

        current_wem = get_sound_path(bnk, current_source_id, current_source_type)
        ret = open_file_dialog(
            title=µ("Select Audio File"),
            default_dir=str(current_wem.parent) if current_wem else None,
            filetypes={µ("Audio Files (.wav, .wem)", "filetypes"): ["*.wav", "*.wem"]},
        )

        if ret:
            ret = Path(ret)
            if ret.suffix == ".wav":
                ret = wav2wem(get_config().locate_wwise(), ret)[0]

            if current_wem and current_wem.is_file() and current_wem.samefile(ret):
                return

            ret = bnk.add_wem(ret, current_source_type)
            source.media_information.source_id = int(ret.stem)
            source.media_information.in_memory_media_size = ret.stat().st_size
            dpg.set_value(f"{tag}_source_id", ret.stem)

            # Only delete the previous sound if nothing else uses it
            if (
                current_wem
                and is_own_sound(current_wem)
                and not any(sid == current_source_id for sid, _ in bnk.sound_sources())
            ):
                current_wem.unlink(missing_ok=True)

            current_source_id = source.media_information.source_id

            if on_source_changed:
                on_source_changed(tag, (current_source_type, ret), user_data)

    with dpg.group(horizontal=True, tag=tag):
        dpg.add_combo(
            [st.name for st in SourceType],
            default_value=current_source_type.name,
            callback=on_source_type_changed,
            width=200,
            tag=f"{tag}_source_type",
        )
        dpg.add_input_text(
            default_value=str(source.media_information.source_id),
            decimal=True,
            readonly=True,
            enabled=False,
            width=200,
            tag=f"{tag}_source_id",
        )
        dpg.add_button(
            # arrow=True,
            # direction=dpg.mvDir_Right,
            label=µ("Browse", "button"),
            callback=select_source_file,
        )


def add_letmeknow() -> None:
    with dpg.child_window(auto_resize_x=True, auto_resize_y=True):
        dpg.add_text(µ("Let me know what you want here!"))
        dpg.add_text(µ("Find me on ?ServerName? @managarm"), color=style.orange)


def make_setter(
    node: HIRCNode,
    path: str,
    sender: str,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    user_data: Any,
    value_transformer: Callable[[Any], Any] = None,
):
    def setter(cb_sender: str, new_value: Any, cb_user_data: Any) -> None:
        if value_transformer:
            new_value = value_transformer(new_value)

        node.set_value(path, new_value)
        on_node_changed(sender, node, user_data)

    return setter


def _create_type_specific_attributes(
    bnk: Soundbank,
    node: HIRCNode,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> bool:
    if isinstance(node, Action):
        _create_attributes_action(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, ActorMixer):
        pass
    elif isinstance(node, Attenuation):
        _create_attributes_attenuation(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, Bus):
        # TODO
        add_letmeknow()
    elif isinstance(node, Event):
        _create_attributes_event(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, LayerContainer):
        _create_attributes_layercontainer(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, MusicRandomSequenceContainer):
        _create_attributes_musicrandomsequencecontainer(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, MusicSegment):
        _create_attributes_musicsegment(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, MusicSwitchContainer):
        _create_attributes_musicswitchcontainer(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, MusicTrack):
        _create_attributes_musictrack(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, RandomSequenceContainer):
        _create_attributes_randomsequencecontainer(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, Sound):
        _create_attributes_sound(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, State):
        _create_attributes_state(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    elif isinstance(node, SwitchContainer):
        _create_attributes_switchcontainer(
            bnk,
            node,
            on_node_changed,
            on_node_selected,
            on_structure_changed,
            pin_nodes,
            base_tag=base_tag,
            user_data=user_data,
        )
        return True
    else:
        add_letmeknow()

    return False


def _create_attributes_action(
    bnk: Soundbank,
    node: Action,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def set_action_value(
        path: str, transformer: Callable[[Any], Any] = None
    ) -> Callable[[str, Any, Any], None]:
        def set_value(sender: str, val: Any, cb_user_data: Any) -> None:
            parts = path.split("/")

            sub = node.params
            for p in parts[:-1]:
                if ":" in p:
                    p, idx = p.split(":")
                    sub = getattr(sub, p)[idx]
                else:
                    sub = getattr(sub, p)

            if transformer:
                val = transformer(val)

            key = parts[-1]
            if ":" in key:
                # Set list item
                p, idx = key.split(":")
                sub = getattr(sub, p)
                sub[idx] = val
            else:
                # Set regular member
                setattr(sub, key, val)

            on_node_changed(base_tag, node, user_data)

        return set_value

    type_overrides: dict[str, type] = {
        "switch_group_id": Hash,
        "switch_state_id": Hash,
    }

    def create_generic_widgets_recursive(
        d: dict[str, tuple[type, Any]], path: str = ""
    ) -> None:
        for key, (tp, val) in d.items():
            val_path = f"{path}/{key}" if path else key

            if isinstance(val, dict):
                create_generic_widgets_recursive(val, val_path)

            elif isinstance(val, list):
                if is_simple_type(tp):
                    tp = type_overrides.get(key, tp)
                    for idx, sub in enumerate(val):
                        item_path = f"{val_path}:{idx}"
                        add_generic_widget(
                            tp,
                            key,
                            set_action_value(item_path),
                            default=sub,
                        )
                else:
                    for idx, item in enumerate(val):
                        item_path = f"{val_path}:{idx}"
                        create_generic_widgets_recursive(item, item_path)

            else:
                tp = type_overrides.get(key, tp)
                add_generic_widget(
                    tp,
                    µ(key, tp),
                    set_action_value(val_path),
                    default=val,
                    not_supported_ok=True,
                )

    def on_action_type_changed(sender: str, type_name: str, cb_user_data: Any) -> None:
        try:
            node.change_type(ActionType[type_name])
        except ValueError as e:
            dpg.set_value(sender, node.action_type_enum.name)
            logger.error(str(e))
            return

        # Different type means different params, so the widgets have to go
        on_structure_changed()

    def on_action_scope_changed(
        sender: str, scope_name: str, cb_user_data: Any
    ) -> None:
        try:
            node.change_scope(ActionScope[scope_name])
        except ValueError as e:
            dpg.set_value(sender, node.scope.name)
            logger.error(str(e))
            return

        # Same verb and params, only the type name changed
        dpg.set_value(f"{base_tag}/action/action_type", node.action_type_enum.name)
        on_node_changed(base_tag, node, user_data)

    # An action's type is really a verb plus the scope it applies to, so offer
    # the two separately instead of making the user find e.g. "ResetPitchAEO"
    dpg.add_combo(
        [t.name for t in Action.supported_types()],
        default_value=node.action_type_enum.name,
        label=µ("Type"),
        callback=on_action_type_changed,
        tag=f"{base_tag}/action/action_type",
    )

    scopes = get_valid_action_scopes(node.action_type_enum)
    if node.scope and len(scopes) > 1:
        dpg.add_combo(
            [s.name for s in scopes],
            default_value=node.scope.name,
            label=µ("Scope"),
            callback=on_action_scope_changed,
            tag=f"{base_tag}/action/action_scope",
        )
        with dpg.tooltip(dpg.last_item()):
            add_paragraphs(ActionScope.__doc__)

    # NOTE is_bus belongs to the action, not to its params
    dpg.add_checkbox(
        label=µ("target is bus"),
        default_value=bool(node.is_bus),
        callback=make_setter(node, "is_bus", base_tag, on_node_changed, user_data, int),
    )
    dpg.add_spacer(height=5)

    params = node.params
    # PlayEvents will have a string here
    if isinstance(params, ActionParams):
        data = to_typed_dict(params, True)
        # Covered by the combos above
        data.pop("action_type")
        create_generic_widgets_recursive(data)


def _create_attributes_attenuation(
    bnk: Soundbank,
    node: Attenuation,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    NO_CURVE_LABEL = "-"

    def get_curve_label(idx: int) -> str:
        return NO_CURVE_LABEL if idx < 0 else f"Curve #{idx}"

    def on_curves_changed(
        sender: str, curves: list[GraphCurve], cb_user_data: Any
    ) -> None:
        if len(curves) < len(node.curves):
            logger.warning(
                µ(
                    "Don't forget to update the parameter curve indices!",
                    "log",
                )
            )

        node.curves.clear()
        for curve in curves:
            curve_type = CurveScaling[curve.curve_type]
            node.curves.append(ConversionTable(curve_type, points=curve.points))

        curve_items = [get_curve_label(i) for i in range(len(curves))]
        for i in range(len(node.curves_to_use)):
            tag = f"{base_tag}/attenuation/curve_param_{i}"
            dpg.configure_item(tag, items=curve_items)

            # Unset associated curves if they no longer exist
            cur: str = dpg.get_value(tag)
            if cur != NO_CURVE_LABEL and int(cur.split("#")[-1]) >= len(curves):
                dpg.set_value(tag, NO_CURVE_LABEL)

        on_node_changed(base_tag, node, user_data)

    def on_curve_param_changed(sender: str, curve: str, param_idx: int) -> None:
        if curve == NO_CURVE_LABEL:
            curve_idx = -1
        else:
            curve_idx = int(curve.split("#")[-1])

        node.curves_to_use[param_idx] = curve_idx
        on_node_changed(base_tag, node, user_data)

    with dpg.group():
        with dpg.tree_node(
            label=µ("Curves to use"),
            default_open=True,
            span_full_width=True,
            tag=f"{base_tag}/attenuation/curves_to_use",
        ):
            curve_labels = [get_curve_label(i) for i in range(len(node.curves))]
            for i, curve in enumerate(node.curves_to_use):
                default_value = get_curve_label(curve)
                dpg.add_combo(
                    curve_labels,
                    default_value=default_value,
                    label=AttenuationProperty(i).name,
                    callback=on_curve_param_changed,
                    user_data=i,
                    tag=f"{base_tag}/attenuation/curve_param_{i}",
                )

            dpg.add_spacer(height=5)
            add_curves_table(
                [GraphCurve(c.curve_scaling.name, c.points) for c in node.curves],
                sorted([s.name for s in CurveScaling]),
                on_curves_changed,
                get_curve_label=get_curve_label,
                get_axis_labels=lambda i: (µ("Distance (m)"), µ("Attenuation")),
                curve_type_label=µ("Scaling Type"),
            )

        with dpg.tree_node(
            label=µ("Cone params"),
            span_full_width=True,
            tag=f"{base_tag}/atttenuation/cone_params",
        ):
            # TODO cone widget

            dpg.add_checkbox(
                label=µ("Cone enabled"),
                default_value=(node.is_cone_enabled > 0),
                callback=make_setter(
                    node, "is_cone_enabled", base_tag, on_node_changed, user_data, int
                ),
                tag=f"{base_tag}/atttenuation/cone_enabled",
            )
            dpg.add_input_float(
                label=µ("inside_degrees", "Attenuation"),
                default_value=node.cone_params.inside_degrees,
                min_value=0.0,
                min_clamped=True,
                max_value=360.0,
                max_clamped=True,
                callback=make_setter(
                    node,
                    "cone_params/inside_degrees",
                    base_tag,
                    on_node_changed,
                    user_data,
                ),
                tag=f"{base_tag}/atttenuation/inside_degrees",
            )
            dpg.add_input_float(
                label=µ("outside_degrees", "Attenuation"),
                default_value=node.cone_params.outside_degrees,
                min_value=0.0,
                min_clamped=True,
                max_value=360.0,
                max_clamped=True,
                callback=make_setter(
                    node,
                    "cone_params/outside_degrees",
                    base_tag,
                    on_node_changed,
                    user_data,
                ),
                tag=f"{base_tag}/atttenuation/outside_degrees",
            )
            dpg.add_input_float(
                label=µ("outside_volume", "Attenuation"),
                default_value=node.cone_params.outside_volume,
                # min_value=0.0,
                # min_clamped=True,
                # max_value=90.0,
                # max_clamped=True,
                callback=make_setter(
                    node,
                    "cone_params/outside_volume",
                    base_tag,
                    on_node_changed,
                    user_data,
                ),
                tag=f"{base_tag}/atttenuation/outside_volume",
            )
            dpg.add_input_float(
                label=µ("low_pass", "Attenuation"),
                default_value=node.cone_params.low_pass,
                min_value=0.0,
                min_clamped=True,
                max_value=100.0,
                max_clamped=True,
                callback=make_setter(
                    node,
                    "cone_params/low_pass",
                    base_tag,
                    on_node_changed,
                    user_data,
                ),
                tag=f"{base_tag}/atttenuation/low_pass",
            )
            dpg.add_input_float(
                label=µ("high_pass", "Attenuation"),
                default_value=node.cone_params.high_pass,
                min_value=0.0,
                min_clamped=True,
                max_value=100.0,
                max_clamped=True,
                callback=make_setter(
                    node,
                    "cone_params/high_pass",
                    base_tag,
                    on_node_changed,
                    user_data,
                ),
                tag=f"{base_tag}/atttenuation/high_pass",
            )
            # TODO lpf/hpf unit hints


def _create_attributes_event(
    bnk: Soundbank,
    node: Event,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def on_actions_changed(
        sender: str, info: tuple[int, list, list], cb_user_data: Any
    ) -> None:
        node.actions[:] = info[2]
        if on_structure_changed:
            on_structure_changed()

    def on_action_type_changed(
        sender: str, action_type_name: str, action_id: int
    ) -> None:
        action: Action = bnk[action_id]
        try:
            action.change_type(ActionType[action_type_name])
        except ValueError as e:
            dpg.set_value(sender, action.action_type_enum.name)
            logger.error(str(e))
            return

        if on_structure_changed:
            on_structure_changed()

    def create_action(done: Callable[[int], None]) -> None:
        action: Action = Action.new_play(bnk.new_id(), 0, bank_id=bnk.bank_id)
        bnk.add_nodes(action)
        node.actions.append(action.id)
        on_node_changed(base_tag, node, user_data)
        done(action.id)

    def get_row_for_action(aid: int, idx: int) -> None:
        with dpg.group(horizontal=True):
            dpg.add_text(str(aid))
            action = bnk.get(aid)
            if action:
                action: Action = bnk[aid]
                dpg.add_combo(
                    [t.name for t in Action.supported_types()],
                    default_value=action.action_type_enum.name,
                    width=150,
                    callback=on_action_type_changed,
                    user_data=aid,
                )
                dpg.add_text("=")
                add_action_target(
                    bnk,
                    action,
                    on_structure_changed,
                    on_node_selected,
                    user_data=user_data,
                )

            else:
                dpg.add_text(µ("#{node} (not found)").format(node=aid))

    add_widget_table(
        node.actions,
        get_row_for_action,
        new_item=create_action,
        on_add=on_actions_changed,
        on_remove=on_actions_changed,
        label=µ("Actions"),
        add_item_label=µ("+ Add Action"),
        tag=f"{base_tag}/event/actions",
    )


# TODO only becomes useful once we support per-layer RTPC (or playback)
def _create_attributes_layercontainer(
    bnk: Soundbank,
    node: LayerContainer,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    # TODO playback layer sounds in parallel
    def layer_to_row(layer: Layer, idx: int) -> None:
        label = lookup_name(layer.layer_id, f"#{layer.layer_id}")
        rtpc = lookup_name(layer.rtpc_id, f"#{layer.rtpc_id}")

        dpg.add_text(label)
        dpg.add_text(rtpc)
        dpg.add_text(str(len(layer.associated_children)))
        dpg.add_button(
            label=µ("Edit"),
            callback=lambda s, a, u: logger.warning(
                "TODO sorry :)"
            ),  # TODO edit layer dialog
        )

    def create_layer(done: Callable[[Layer], None]) -> None:
        done(Layer(bnk.new_id()))

    def on_add(
        sender: str, info: tuple[int, Layer, list[Layer]], cb_user_data: Any
    ) -> None:
        layer = info[1]
        node.layers.append(layer)
        on_node_changed(base_tag, node, user_data)

    def on_remove(
        sender: str, info: tuple[int, Layer, list[Layer]], cb_user_data: Any
    ) -> None:
        removed = info[1]
        if removed.layer_id > 0:
            for nl in node.layers:
                if nl.layer_id == removed.layer_id:
                    node.layers.remove(nl)
                    break
            else:
                return

            on_node_changed(base_tag, node, user_data)

    add_widget_table(
        node.layers,
        layer_to_row,
        columns=[µ("Layer"), µ("RTPC"), µ("Children"), ""],
        header_row=True,
        new_item=create_layer,
        on_add=on_add,
        on_remove=on_remove,
        # label=µ("Layers"),
        add_item_label=µ("+ Layer"),
    )


def _create_attributes_musicrandomsequencecontainer(
    bnk: Soundbank,
    node: MusicRandomSequenceContainer,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def on_transition_rule_changed(
        sender: str, rule: MusicTransitionRule, cb_user_data: Any
    ) -> None:
        on_node_changed(base_tag, node, user_data)

    with dpg.group():
        add_transition_matrix(
            node.music_trans_node_params.transition_rules,
            node.children.items,
            on_transition_rule_changed,
            user_data=user_data,
        )

        dpg.add_spacer(height=3)
        dpg.add_separator()
        dpg.add_spacer(height=3)

        # TODO playlist


def _create_attributes_musicswitchcontainer(
    bnk: Soundbank,
    node: MusicSwitchContainer,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def on_tree_changed(
        sender: str, tree_owner: MusicSwitchContainer, cb_user_data: Any
    ) -> None:
        on_node_changed(base_tag, node, user_data)

    def release_children(nids: Iterable[int]) -> set[int]:
        """Stop parenting nodes that no branch leads to anymore."""
        used = set(node.get_flat_tree(string_keys=False).values())
        released = {nid for nid in nids if nid > 0 and nid not in used}

        for nid in released:
            node.children.remove(nid, missing_ok=True)
            child = bnk.get(nid)
            if child and child.parent == node.id:
                child.parent = 0

        return released

    def on_branch_removed(
        sender: str, branch: DecisionTreeNode, cb_user_data: Any
    ) -> None:
        # Search for orphaned nodes and pin them
        leaves: set[int] = set()
        todo = [branch]

        while todo:
            fork = todo.pop()
            leaves.add(fork.node_id)
            todo.extend(fork.children)

        orphans = release_children(leaves)
        if not orphans:
            return

        for n in list(orphans):
            orphans.update(bnk.get_subtree(n).nodes)

        pin_nodes(orphans)
        logger.info(f"Pinned {len(orphans)} nodes which are now orphaned")
        on_structure_changed()

    def on_leaf_changed(
        sender: str, selected: int | HIRCNode, branch: DecisionTreeNode
    ) -> None:
        prev_leaf = branch.node_id
        selected = bnk.get(selected, selected)
        if isinstance(selected, HIRCNode):
            # Nodes selected by a branch are children of this container
            prev_parent = bnk.get(selected.parent)
            if (
                prev_parent
                and prev_parent is not node
                and hasattr(prev_parent, "detach")
            ):
                prev_parent.detach(selected.id)

            selected.parent = node.id
            branch.node_id = selected.id
        else:
            branch.node_id = int(selected or 0)

        if branch.node_id > 0:
            node.children.add(branch.node_id)

        orphans = release_children([prev_leaf])
        if orphans:
            pin_nodes(orphans)
            logger.info(f"Pinned {len(orphans)} nodes which are now orphaned")

        on_node_changed(base_tag, node, user_data)
        on_structure_changed()

    def is_leaf(node: HIRCNode) -> bool:
        return isinstance(
            node, (MusicSegment, MusicRandomSequenceContainer, MusicSwitchContainer)
        )

    def make_leaf(branch: DecisionTreeNode, label: str) -> None:
        nid = branch.node_id
        add_select_node(
            bnk,
            None,
            on_leaf_changed,
            node_filter=is_leaf,
            default=bnk.get(nid, nid),
            jump_to=on_node_selected,
            textbox_width=240,
            user_data=branch,
        )

    with dpg.tree_node(
        label=µ("Decision Tree"),
        default_open=True,
        span_full_width=True,
    ):
        add_decision_tree_editor(
            node,
            on_tree_changed,
            bnk=bnk,
            leaf_widget=make_leaf,
            node_filter=is_leaf,
            on_branch_removed=on_branch_removed,
            tag=f"{base_tag}/musicswitchcontainer/decision_tree",
            user_data=user_data,
        )

        dpg.add_spacer(height=3)
        add_transition_matrix(
            node.music_trans_node_params.transition_rules, node.children.items, None
        )

        dpg.add_spacer(height=3)
        dpg.add_separator()
        dpg.add_spacer(height=3)


def _create_attributes_musicsegment(
    bnk: Soundbank,
    node: MusicSegment,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def on_markers_changed(
        sender: str, segment: MusicSegment, cb_user_data: Any
    ) -> None:
        on_node_changed(base_tag, node, user_data)

    add_marker_editor(
        node,
        on_markers_changed,
        bnk=bnk,
        tag=f"{base_tag}/musicsegment/markers",
        user_data=user_data,
    )


def _create_attributes_musictrack(
    bnk: Soundbank,
    node: MusicTrack,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    user_data: Any = None,
    base_tag: str = 0,
) -> None:
    def on_source_changed(
        sender: str, info: tuple[SourceType, Path], source_index: int
    ) -> None:
        # Veeery important.... >.<
        if info[1]:
            node.set_source(source_index, info[1])
            players[source_index].set_signal_from_wav(info[1])
        on_node_changed(base_tag, node, user_data)

    def on_loop_changed(
        sender: str, loop_info: tuple[float, float], cb_user_data: Any
    ) -> None:
        loop_start, loop_end = loop_info
        segment.set_marker(MarkerId.LoopStart, loop_start)
        segment.set_marker(MarkerId.LoopEnd, loop_end)
        on_node_changed(base_tag, node, user_data)

    def on_user_markers_changed(
        sender: str, markers: dict[int, float], user_data: Any
    ) -> None:
        markers[MarkerId.LoopStart] = segment.get_marker_pos(MarkerId.LoopStart)
        markers[MarkerId.LoopEnd] = segment.get_marker_pos(MarkerId.LoopEnd)
        segment.set_markers(markers)
        on_node_changed(base_tag, node, user_data)

    def set_trims(sender: str, trims: tuple[float, float], idx: int) -> None:
        begin_trim, end_trim = trims
        node.set_trims(begin_trim, end_trim, idx)
        # Balance the trim so the track keeps starting with the segment. The
        # segment markers stay put, so they move relative to the audio.
        node.playlist[idx].play_at = -begin_trim
        players[idx].marker_offset = begin_trim
        on_node_changed(base_tag, node, user_data)

    def on_clips_changed(
        sender: str, curves: list[GraphCurve], cb_user_data: Any
    ) -> None:
        node.clip_items.clear()
        for curve in curves:
            auto_type = ClipAutomationType[curve.curve_type]
            node.clip_items.append(
                ClipAutomation(curve.target or 0, auto_type, graph_points=curve.points)
            )

        on_node_changed(base_tag, node, user_data)

    segment: MusicSegment = bnk.get(node.parent)
    players: list[add_signal_preview] = []

    if isinstance(segment, MusicSegment):
        user_markers = {m.id: m.position for m in segment.markers}
        loop_points = (
            user_markers.pop(MarkerId.LoopStart, 0.0),
            user_markers.pop(MarkerId.LoopEnd, 0.0),
        )
    else:
        user_markers = {}
        loop_points = None

    if len(node.sources) > 1:
        dpg.add_text(
            µ("Track has multiple sources, might not be handled correctly"),
            color=style.yellow,
            tag=f"{base_tag}/musictrack/multiple_tracks",
        )

    # Not sure why music tracks can have several sources or what to do
    # with loop info if that happens, but so far I didn't see that.
    # TODO Otherwise we need a player table here.
    with dpg.group():
        for i, source in enumerate(node.sources):
            path = get_sound_path(
                bnk, source.media_information.source_id, source.source_type
            )
            trims = node.get_trims(i)

            add_change_source_type(bnk, source, on_source_changed, user_data=i)
            player = add_signal_preview(
                loop_points=loop_points,
                on_loop_changed=on_loop_changed,
                user_markers=user_markers,
                on_user_markers_changed=on_user_markers_changed,
                trims=trims,
                on_trims_changed=set_trims,
                marker_offset=-node.playlist[i].play_at,
                # set_trims balances the begin trim with play_at below
                balance_trims=True,
                user_data=i,
            )
            if path:
                player.set_signal_from_wav(path)

            players.append(player)

        # Curves apply to the playlist entry at their clip_index
        clip_names = [
            f"#{i} {clip.source_id}" if clip.source_id else f"#{i} ({µ('event')})"
            for i, clip in enumerate(node.playlist)
        ]
        add_curves_table(
            [
                GraphCurve(c.auto_type.name, c.graph_points, c.clip_index)
                for c in node.clip_items
            ],
            sorted([c.name for c in ClipAutomationType]),
            on_clips_changed,
            curve_targets=clip_names,
            curve_target_label=µ("Clip"),
            label=µ("Clips"),
            add_item_label=µ("+ Add Clip"),
        )

        dpg.add_spacer(height=3)
        dpg.add_separator()
        dpg.add_spacer(height=3)


def _create_attributes_randomsequencecontainer(
    bnk: Soundbank,
    node: RandomSequenceContainer,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def create_playlist_row(item: tuple[int, int], idx: int) -> None:
        target = bnk.get(item[0])
        # TODO The playlist can't be edited here yet
        add_node_link(
            bnk,
            target,
            on_structure_changed,
            on_node_selected,
            allow_select=False,
            width=220,
            user_data=user_data,
        )

        dpg.add_input_int(
            default_value=item[1],
            min_value=0,
            min_clamped=True,
            max_value=100000,
            callback=make_setter(
                node,
                f"playlist/items:{idx}/weight",
                base_tag,
                on_node_changed,
                user_data,
            ),
            user_data=idx,
        )

    with dpg.group():
        dpg.add_combo(
            [p.name for p in PlaybackMode],
            label=µ("Playback mode", "RandomSequenceContainer"),
            default_value=PlaybackMode(node.mode).name,
            callback=make_setter(
                node,
                "mode",
                base_tag,
                on_node_changed,
                user_data,
                value_transformer=lambda v: PlaybackMode[v].value,
            ),
            tag=f"{base_tag}/randomsequencecontainer/playback_mode",
        )
        dpg.add_combo(
            [r.name for r in RandomMode],
            label=µ("Randomization", "RandomSequenceContainer"),
            default_value=RandomMode(node.random_mode).name,
            callback=make_setter(
                node,
                "random_mode",
                base_tag,
                on_node_changed,
                user_data,
                value_transformer=lambda v: RandomMode[v].value,
            ),
            tag=f"{base_tag}/randomsequencecontainer/random_mode",
        )
        dpg.add_input_int(
            label=µ("Loop count", "RandomSequenceContainer"),
            default_value=node.loop_count,
            min_value=0,
            min_clamped=True,
            callback=make_setter(
                node, "loop_count", base_tag, on_node_changed, user_data
            ),
            tag=f"{base_tag}/randomsequencecontainer/loop_count",
        )
        dpg.add_input_int(
            label=µ("Avoid repetitions", "RandomSequenceContainer"),
            default_value=node.avoid_repeat_count,
            min_value=0,
            min_clamped=True,
            callback=make_setter(
                node, "avoid_repeat_count", base_tag, on_node_changed, user_data
            ),
            tag=f"{base_tag}/randomsequencecontainer/avoid_repeat_count",
        )

        # TODO Allow adding new children (via create object dialog)
        dpg.add_spacer(height=5)
        item_weights = [(p.play_id, p.weight) for p in node.playlist.items]
        add_widget_table(
            item_weights,
            create_playlist_row,
            label=µ("Playlist", "RandomSequenceContainer"),
            header_row=True,
            columns=(µ("Item", "table"), µ("Weight", "table")),
            tag=f"{base_tag}/randomsequencecontainer/playlist",
        )

        # TODO playlist


def _create_attributes_sound(
    bnk: Soundbank,
    node: Sound,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def on_source_changed(
        sender: str, info: tuple[SourceType, Path], cb_user_data: Any
    ) -> None:
        if info[1]:
            player.set_signal_from_wav(info[1])
        on_node_changed(base_tag, node, user_data)

    source = node.bank_source_data
    path = get_sound_path(bnk, source.media_information.source_id, source.source_type)

    with dpg.group():
        add_change_source_type(bnk, node.bank_source_data, on_source_changed)
        player = add_signal_preview()
        if path:
            player.set_signal_from_wav(path)

        dpg.add_spacer(height=3)
        dpg.add_separator()
        dpg.add_spacer(height=3)


def _create_attributes_state(
    bnk: Soundbank,
    node: State,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def prop_name(prop: int) -> str:
        return PropID(prop).name if prop in PropID else f"#{prop}"

    def ref_to_row(ref: int, idx: int) -> None:
        ref_node = bnk[ref]
        states: StateChunk = ref_node.states
        controlled = {p.property for p in states.state_property_info}
        # Values for properties the referee doesn't control have no effect there
        params = [
            prop_name(p) if p in controlled else f"({prop_name(p)})"
            for p in node.parameters
        ]

        add_node_link(
            bnk, ref_node, on_structure_changed, on_node_selected, allow_select=False
        )
        dpg.add_text(", ".join(params))

    def param_to_row(param: tuple[int, float], idx: int) -> None:
        dpg.add_combo(
            [p.name for p in PropID],
            default_value=prop_name(param[0]),
            callback=on_prop_changed,
            width=-1,
            user_data=idx,
        )
        dpg.add_input_float(
            default_value=param[1],
            callback=on_param_value_changed,
            user_data=idx,
        )

    def create_param(done: Callable[[tuple[int, float]], None]) -> None:
        prop = next((p for p in PropID if p not in node.parameters), None)
        if prop is not None:
            done((int(prop), 0.0))

    def on_param_added(
        sender: str,
        info: tuple[int, tuple[int, float], list[tuple[int, float]]],
        cb_user_data: Any,
    ) -> None:
        prop_idx, value = info[1]
        node.parameters.append(prop_idx)
        node.values.append(value)
        ref_table.refresh()
        on_node_changed(base_tag, node, user_data)

    def on_param_removed(
        sender: str,
        info: tuple[int, tuple[int, float], list[tuple[int, float]]],
        cb_user_data: Any,
    ) -> None:
        param_idx = info[0]
        node.parameters.pop(param_idx)
        node.values.pop(param_idx)
        ref_table.refresh()
        on_node_changed(base_tag, node, user_data)

    def on_prop_changed(sender: str, prop_name_new: str, idx: int) -> None:
        new_val = int(PropID[prop_name_new])
        if new_val in node.parameters:
            # Reject the change, properties must be unique
            dpg.set_value(sender, prop_name(node.parameters[idx]))
        else:
            node.parameters[idx] = new_val
            ref_table.refresh()
            on_node_changed(base_tag, node, user_data)

    def on_param_value_changed(sender: str, new_val: float, idx: int) -> None:
        node.values[idx] = new_val
        on_node_changed(base_tag, node, user_data)

    referees = list(bnk.tree.predecessors(node.id))
    ref_table = add_widget_table(
        referees,
        ref_to_row,
        header_row=True,
        label=µ("References"),
        columns=[µ("Referee"), µ("Properties")],
    )

    # Row indices must match the parameter indices, so don't sort
    add_widget_table(
        list(zip(node.parameters, node.values)),
        param_to_row,
        new_item=create_param,
        on_add=on_param_added,
        on_remove=on_param_removed,
        add_item_label=µ("+ Value"),
        label=µ("Values"),
        columns=[µ("Property"), µ("Value")],
        column_weights=(100, 100),
        header_row=True,
    )


def _create_attributes_switchcontainer(
    bnk: Soundbank,
    node: SwitchContainer,
    on_node_changed: Callable[[str, HIRCNode, Any], None],
    on_node_selected: Callable[[str, HIRCNode, Any], None],
    on_structure_changed: Callable[[], None],
    pin_nodes: Callable[[list[HIRCNode]], None],
    *,
    base_tag: str = 0,
    user_data: Any = None,
) -> None:
    def on_show_empty_switches(sender: str, show: bool, node: SwitchContainer) -> None:
        for switch_tag in empty:
            dpg.configure_item(switch_tag, show=show)

    def on_paramtype_changed(sender: str, group_type: str, cb_user_data: Any) -> None:
        node.group_type = GroupType[group_type].value
        on_node_changed(base_tag, node, user_data)

    def on_groupid_changed(
        sender: str, info: tuple[Hash, str], cb_user_data: Any
    ) -> None:
        node.group_id = info[0]
        on_node_changed(base_tag, node, user_data)

    def on_default_switch_changed(
        sender: str, info: tuple[Hash, str], cb_user_data: Any
    ) -> None:
        node.default_switch = info[0]
        on_node_changed(base_tag, node, user_data)

    def on_switch_nodes_changed(
        sender: str, switch_nodes: list[HIRCNode | int], switch: SwitchPackage
    ) -> None:
        # Rows without a selected node are 0. Typed IDs are resolved so that
        # attaching can set their parent
        nodes = [bnk.get(n, n) if isinstance(n, int) else n for n in switch_nodes]
        node.set_switch_nodes(switch.switch_id, [n for n in nodes if n != 0])
        on_node_changed(base_tag, node, user_data)

    empty = []

    with dpg.group():
        dpg.add_combo(
            [t.name for t in GroupType],
            label=µ("Group Type"),
            default_value=GroupType(node.group_type).name,
            callback=on_paramtype_changed,
        )
        add_hash_widget(
            node.group_id, on_hash_changed=on_groupid_changed, hash_label=µ("Group ID")
        )
        add_hash_widget(
            node.default_switch,
            on_hash_changed=on_default_switch_changed,
            hash_label=µ("Default Switch"),
        )

        with dpg.tree_node(
            label=µ("Switches", "SwitchContainer"),
            span_full_width=True,
            tag=f"{base_tag}/switchcontainer/switches",
        ):
            for switch in node.switch_groups:
                name = lookup_name(switch.switch_id, "?")
                label = f"({len(switch.nodes)}) / {name} (#{switch.switch_id})"
                switch_tag = f"{base_tag}/node_{node.id}/switch_{switch.switch_id}"

                if not switch.nodes:
                    empty.append(switch_tag)

                with dpg.tree_node(
                    label=label,
                    show=bool(switch.nodes),
                    span_full_width=True,
                    tag=switch_tag,
                ):
                    add_nodes_table(
                        bnk,
                        [bnk.get(nid, nid) for nid in switch.nodes],
                        on_switch_nodes_changed,
                        label=None,
                        jump_to=on_node_selected,
                        user_data=switch,
                    )

        dpg.add_spacer(height=3)
        dpg.add_checkbox(
            label=µ("Show empty switches"),
            callback=on_show_empty_switches,
            default_value=False,
            user_data=node,
            tag=f"{base_tag}/switchcontainer/show_empty",
        )
