from typing import Any, Callable
from copy import deepcopy
from dearpygui import dearpygui as dpg

from yonder.enums import CurveInterpolation
from yonder.types.base_types import RTPCGraphPoint
from yonder.gui import style
from yonder.gui.localization import µ
from yonder.gui.helpers import GraphCurve
from .dpg_draw import curve_points
from .dpg_item import DpgItem


interpolation_colors = {
    CurveInterpolation.Constant: style.light_grey,
    CurveInterpolation.Linear: style.white,
    CurveInterpolation.SCurve: style.light_green,
    CurveInterpolation.InvSCurve: style.green,
    CurveInterpolation.Log1: style.pink,
    CurveInterpolation.Log3: style.purple,
    CurveInterpolation.Exp1: style.light_blue,
    CurveInterpolation.Exp3: style.blue,
    CurveInterpolation.Sine: style.light_red,
    CurveInterpolation.SineRecip: style.red,
}


class add_interpolation_curve(DpgItem):
    """An interactive piecewise interpolation curve editor for Dear PyGui.

    Renders a plot with draggable control points, drawing each segment using
    its interpolation type. A toolbar below the plot
    lets the user select the active point's interpolation mode and edit its
    x/y values numerically. Points can be added (midpoint between selected and
    next) or removed (minimum 2 points enforced).

    The curve is deep-copied on construction; mutations are internal. The
    caller receives the live ``GraphCurve`` instance on each change.

    Parameters
    ----------
    initial_curve : GraphCurve
        Curve to deep-copy as the starting state.
    on_curve_changed : callable, optional
        Fired as ``on_curve_changed(tag, curve, user_data)`` on any edit.
    x_label : str, optional
        Label of the x-axis.
    y_label : str, optional
        Label of the y-axis.
    tag : int or str, optional
        Explicit tag; auto-generated if None.
    user_data : any
        Passed through to ``on_curve_changed``.
    """

    def __init__(
        self,
        initial_curve: GraphCurve,
        on_curve_changed: Callable[[str, GraphCurve, Any], None] = None,
        *,
        x_label: str = "x",
        y_label: str = "y",
        tag: str = None,
        user_data: Any = None,
    ):
        super().__init__(tag)

        self._curve: GraphCurve = deepcopy(initial_curve)
        self._on_curve_changed = on_curve_changed
        self._x_label = x_label
        self._y_label = y_label
        self._user_data = user_data

        self._drag_points: list[int] = []
        self._selected: int = 0
        self._handler_reg: str = None

        self._build()

        with dpg.handler_registry() as reg:
            dpg.add_mouse_click_handler(callback=self._on_mouse_click)
        self._handler_reg = reg

        self.regenerate()
        # Drag points count when fitting
        dpg.fit_axis_data(self._t("xaxis"))
        dpg.fit_axis_data(self._t("yaxis"))

    # === Build =========================================================

    def _build(self) -> None:
        p0 = self._curve[0]
        with dpg.group(tag=self._tag):
            with dpg.plot(width=-1, tag=self._t("canvas")):
                dpg.add_plot_axis(
                    dpg.mvXAxis, label=self._x_label, tag=self._t("xaxis")
                )
                dpg.add_plot_axis(
                    dpg.mvYAxis, label=self._y_label, tag=self._t("yaxis")
                )

            dpg.bind_item_theme(self._t("canvas"), style.themes.plot_fit_padding)

            with dpg.group(horizontal=True):
                dpg.add_text("p0", tag=self._t("point_label"))
                dpg.add_combo(
                    sorted([c.name for c in CurveInterpolation]),
                    default_value=p0.interpolation.name,
                    width=100,
                    callback=self._on_interpolation_changed,
                    tag=self._t("point_interpolation"),
                )
                dpg.add_input_float(
                    default_value=p0.from_,
                    width=140,
                    min_value=0.0,
                    min_clamped=True,
                    callback=self._on_point_value_changed,
                    user_data="x",
                    tag=self._t("point_x"),
                )
                # Volume and attenuation curves have negative values
                dpg.add_input_float(
                    default_value=p0.to,
                    width=140,
                    callback=self._on_point_value_changed,
                    user_data="y",
                    tag=self._t("point_y"),
                )
                dpg.add_text("|")
                dpg.add_button(
                    label=µ("Add", "button"),
                    callback=self._on_add_point,
                    tag=self._t("add"),
                )
                dpg.add_button(
                    label=µ("Remove", "button"),
                    callback=self._on_remove_point,
                    tag=self._t("remove"),
                )

    # === DPG callbacks =================================================

    def _clamp_x(self, idx: int, x: float) -> float:
        # Points must stay in ascending order
        if idx > 0:
            x = max(x, self._curve[idx - 1].from_)
        if idx < len(self._curve) - 1:
            x = min(x, self._curve[idx + 1].from_)
        return x

    def _on_point_moved(self, sender: str, app_data: Any, point_idx: int) -> None:
        x, y = dpg.get_value(sender)[:2]
        x = self._clamp_x(point_idx, x)
        dpg.set_value(sender, (x, y))

        p = self._curve[point_idx]
        p.from_ = x
        p.to = y

        self._redraw()
        self.select_point(point_idx)

        if self._on_curve_changed:
            self._on_curve_changed(self._tag, self._curve, self._user_data)

    def _on_interpolation_changed(
        self, sender: str, interp: str, cb_user_data: Any
    ) -> None:
        if self._selected < 0:
            return

        p = self._curve[self._selected]
        p.interpolation = CurveInterpolation[interp]
        dpg.configure_item(
            self._drag_points[self._selected],
            label=f"p{self._selected} ({p.interpolation.name})",
            color=interpolation_colors.get(p.interpolation, style.white),
        )
        self._redraw()

        if self._on_curve_changed:
            self._on_curve_changed(self._tag, self._curve, self._user_data)

    def _on_point_value_changed(self, sender: str, value: float, field: str) -> None:
        if self._selected < 0:
            return

        if field == "x":
            value = self._clamp_x(self._selected, value)
            dpg.set_value(sender, value)
            self._curve[self._selected].from_ = value
        elif field == "y":
            self._curve[self._selected].to = value
        else:
            raise ValueError(f"Bug: unexpected field {field}")

        dpg.set_value(
            self._drag_points[self._selected], self._curve[self._selected].coords
        )
        self._redraw()

        if self._on_curve_changed:
            self._on_curve_changed(self._tag, self._curve, self._user_data)

    def _on_add_point(self) -> None:
        if self._selected < 0:
            self._selected = len(self._curve) - 1

        p0 = self._curve[self._selected].coords
        if self._selected < len(self._curve) - 1:
            p1 = self._curve[self._selected + 1].coords
        else:
            p1 = (p0[0] * 2, p0[1])

        if p0 == p1:
            x, y = p0[0] + 1.0, p0[1]
        else:
            x = (p0[0] + p1[0]) / 2
            y = (p0[1] + p1[1]) / 2

        self._curve.points.insert(
            self._selected + 1,
            RTPCGraphPoint(x, y, CurveInterpolation.Linear),
        )

        if self._on_curve_changed:
            self._on_curve_changed(self._tag, self._curve, self._user_data)

        self.select_point(self._selected + 1)
        self.regenerate()

    def _on_remove_point(self) -> None:
        if len(self._curve) <= 2:
            return

        self._curve.points.pop(self._selected)
        if self._on_curve_changed:
            self._on_curve_changed(self._tag, self._curve, self._user_data)

        self.select_point(max(0, self._selected - 1))
        self.regenerate()

    def _on_mouse_click(self) -> None:
        if not dpg.does_item_exist(self._tag):
            dpg.delete_item(self._handler_reg)
            return

        if not dpg.is_item_hovered(self._t("canvas")):
            return

        # Select a point within a few pixels of the mouse
        mx, my = dpg.get_plot_mouse_pos()
        x0, x1 = dpg.get_axis_limits(self._t("xaxis"))
        y0, y1 = dpg.get_axis_limits(self._t("yaxis"))
        w, h = dpg.get_item_rect_size(self._t("canvas"))
        tol_x = 6 * (x1 - x0) / max(w, 1)
        tol_y = 6 * (y1 - y0) / max(h, 1)

        for i, p in enumerate(self._curve):
            if abs(p.from_ - mx) <= tol_x and abs(p.to - my) <= tol_y:
                self.select_point(i)
                return

    def _redraw(self) -> None:
        """Show each segment as a line series, so the plot can pan and zoom them."""
        yaxis = self._t("yaxis")
        dpg.delete_item(yaxis, children_only=True, slot=1)

        def add_line(points: list[tuple], color: style.RGBA) -> None:
            x, y = zip(*points)
            line = dpg.add_line_series(list(x), list(y), parent=yaxis)
            dpg.bind_item_theme(line, style.themes.make_line_series_theme(color, 2))

        points = [p.coords for p in self._curve]
        first, last = points[0], points[-1]

        # The view can't leave the constraints and fitting ignores anything beyond
        # them, so the flat extensions seem endless without spoiling the fit
        reach = 10 * max(last[0] - first[0], 1.0)
        dpg.set_axis_limits_constraints(
            self._t("xaxis"), first[0] - reach, last[0] + reach
        )
        add_line([(first[0] - 2 * reach, first[1]), first], style.light_grey)
        add_line([last, (last[0] + 2 * reach, last[1])], style.light_grey)

        for i, p in enumerate(self._curve.points[:-1]):
            color = interpolation_colors.get(p.interpolation, style.white)
            add_line(curve_points(points[i], points[i + 1], p.interpolation), color)

    # === Public ========================================================

    def select_point(self, idx: int) -> None:
        """Select a control point and update the toolbar widgets."""
        p = self._curve[idx]
        self._selected = idx
        dpg.set_value(self._t("point_label"), f"p{idx}")
        dpg.set_value(self._t("point_interpolation"), p.interpolation.name)
        dpg.set_value(self._t("point_x"), p.from_)
        dpg.set_value(self._t("point_y"), p.to)

    def regenerate(self) -> None:
        """Rebuild the drag points and the drawing from the current curve."""
        for dp in self._drag_points:
            dpg.delete_item(dp)
        self._drag_points.clear()
        self._redraw()

        for i, p in enumerate(self._curve):
            color = interpolation_colors.get(p.interpolation, style.white)
            dp = dpg.add_drag_point(
                label=f"p{i} ({p.interpolation.name})",
                default_value=p.coords,
                color=color,
                thickness=3,
                callback=self._on_point_moved,
                parent=self._t("canvas"),
                user_data=i,
            )
            self._drag_points.append(dp)

    @property
    def curve(self) -> GraphCurve:
        """Live curve instance (not a copy)."""
        return self._curve

    def destroy(self) -> None:
        """Delete DPG items owned by this widget."""
        if dpg.does_item_exist(self._tag):
            dpg.delete_item(self._tag)
        if self._handler_reg and dpg.does_item_exist(self._handler_reg):
            dpg.delete_item(self._handler_reg)
