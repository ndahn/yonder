from typing import Any, Callable
import math
from dearpygui import dearpygui as dpg

from yonder.types import Attenuation
from yonder.gui import style
from yonder.gui.localization import µ
from .dpg_draw import draw_circle_segment
from .dpg_item import DpgItem


class add_attenuation_plot(DpgItem):
    def __init__(
        self,
        attenuations: Attenuation | list[Attenuation] = None,
        on_position_changed: Callable[[str, tuple[float, float], Any], None] = None,
        *,
        distance: float = 0.0,
        angle: float = 0.0,
        max_distance: float = 100.0,
        rotation_offset: float = 90.0,
        allow_position_change: bool = True,
        tag: str = None,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)
        self._user_data = user_data

        if not attenuations:
            attenuations = []
        elif isinstance(attenuations, Attenuation):
            attenuations = [attenuations]

        self._attenuations: list[Attenuation] = attenuations
        self._on_position_changed = on_position_changed
        self._rotation_offset = rotation_offset
        self._allow_position_change = allow_position_change
        self._dirty: bool = True
        self._first_draw: bool = True

        self._max_distance = max_distance

        self._build()
        self.set_distance_angle(distance, angle, False)

    # === Build =========================================================

    def _build(self) -> None:
        with dpg.group(tag=self._tag):
            with dpg.plot(
                width=240,
                height=240,
                no_box_select=True,
                no_frame=True,
                no_inputs=True,
                # no_menus=True,
                # no_title=True,
                equal_aspects=True,
                tag=self._t("canvas"),
            ):
                dpg.add_plot_axis(
                    dpg.mvXAxis,
                    no_label=True,
                    no_menus=True,
                    no_tick_labels=True,
                    tag=self._t("xaxis"),
                )
                dpg.set_axis_limits(
                    dpg.last_item(), -self._max_distance, self._max_distance
                )
                dpg.add_plot_axis(
                    dpg.mvYAxis,
                    no_label=True,
                    no_menus=True,
                    no_tick_labels=True,
                    tag=self._t("yaxis"),
                )
                dpg.set_axis_limits(
                    dpg.last_item(), -self._max_distance, self._max_distance
                )

                dpg.add_custom_series(
                    [0.0, self._max_distance, self._max_distance * 2],
                    [0.0, self._max_distance, self._max_distance * 2],
                    2,
                    callback=self._render_background,
                    parent=self._t("xaxis"),
                    tag=self._t("background_series"),
                )

                dpg.add_drag_point(
                    color=style.red,
                    default_value=(0, 0),
                    callback=self._on_point_moved,
                    tag=self._t("drag_point"),
                )
                with dpg.group(parent=dpg.last_item()):
                    dpg.add_button(
                        label=µ("Reset"), callback=lambda s, a, u: self.reset()
                    )

            dpg.bind_item_theme(self._t("canvas"), style.themes.plot_fit_padding)
            dpg.add_text("0m / 0°", tag=self._t("info_text"))

    # === DPG callbacks =================================================

    def _on_point_moved(self, sender: str, app_data: Any, cb_user_data: Any) -> None:
        x, y = dpg.get_value(sender)[:2]
        dist = math.sqrt(x * x + y * y)
        phi = math.atan2(y, x)

        if dist > self._max_distance:
            dist = self._max_distance
            x = dist * math.cos(phi)
            y = dist * math.sin(phi)
            dpg.set_value(sender, (x, y))

        angle = self._cone_angle(math.degrees(phi))
        dpg.set_value(self._t("info_text"), f"{dist:.1f}m / {angle:.0f}°")

        if self._on_position_changed:
            self._on_position_changed(self._tag, (dist, angle), self._user_data)

    def _cone_angle(self, phi: float) -> float:
        """Turn a plot angle into one relative to the cone's axis, in [-180, 180)."""
        return (phi - self._rotation_offset + 180) % 360 - 180

    def _render_background(self, sender: str, series_data: list, ud: Any) -> None:
        # Save some cpu cycles when no updates are needed
        if not (
            self._dirty or self._first_draw or dpg.is_item_visible(self._t("canvas"))
        ):
            return

        # Allow for a second render pass after startup to settle axis ranges
        if self._first_draw:
            self._first_draw = False
        else:
            self._dirty = False

        # Drawing happens in pixels, the first two points are (0, 0) and
        # (max_distance, max_distance) in plot units
        transformed_x = series_data[1]
        transformed_y = series_data[2]
        center = (transformed_x[0], transformed_y[0])
        radius = transformed_x[1] - transformed_x[0]

        dpg.delete_item(sender, children_only=True, slot=2)
        dpg.push_container_stack(sender)
        dpg.draw_circle(center, radius, thickness=1)

        # The pixel y axis points down, so plot angles are mirrored
        axis = -self._rotation_offset
        px, py = dpg.get_value(self._t("drag_point"))[:2]
        angle = abs(self._cone_angle(math.degrees(math.atan2(py, px))))
        alpha_per_cone = 96 / len(self._attenuations) if self._attenuations else 96

        for att in self._attenuations:
            if att.is_cone_enabled:
                cone = att.cone_params
                inner_half = cone.inside_degrees / 2
                outer_half = cone.outside_degrees / 2
                # Highlight the part of the cone the listener is in
                inside = angle <= inner_half
                in_transition = not inside and angle <= outer_half

                draw_circle_segment(
                    center,
                    radius,
                    axis - outer_half,
                    axis + outer_half,
                    fill=(255, 255, 255, 127 if in_transition else alpha_per_cone),
                )
                draw_circle_segment(
                    center,
                    radius,
                    axis - inner_half,
                    axis + inner_half,
                    fill=(192, 192, 192, 127 if inside else alpha_per_cone),
                    thickness=2,
                )

        dpg.pop_container_stack()

    # === Public ========================================================

    def add_attenuation(self, attenuation: Attenuation) -> int:
        self._attenuations.append(attenuation)
        self._dirty = True
        return len(self._attenuations) - 1

    def remove_attenuation(self, idx: int) -> None:
        self._attenuations.pop(idx)
        self._dirty = True

    def clear(self) -> None:
        self._attenuations.clear()
        self._dirty = True

    def set_distance_angle(
        self, dist: float, angle: float, fire_callback: bool = True
    ) -> None:
        # Degrees relative to the cone's axis, like the position callback reports them
        phi = math.radians(angle + self._rotation_offset)
        x = dist * math.cos(phi)
        y = dist * math.sin(phi)
        dpg.set_value(self._t("drag_point"), (x, y))

        if fire_callback and self._on_position_changed:
            self._on_position_changed(self.tag, (dist, angle), self._user_data)

    def reset(self, fire_callback: bool = True) -> None:
        self.set_distance_angle(0, 0, fire_callback)

    def destroy(self):
        self._attenuations.clear()
        return super().destroy()
