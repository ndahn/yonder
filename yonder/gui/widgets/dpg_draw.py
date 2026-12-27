import math
import dearpygui.dearpygui as dpg

from yonder.enums import CurveInterpolation
from yonder.interpolation import interpolate


def draw_constant(
    p0: tuple,
    p1: tuple = None,
    *,
    distance: float = 10**9,
    color: tuple = (255, 255, 255, 255),
    thickness: int = 1,
    parent: str = 0,
    tag: str = 0,
    **kwargs,
) -> str:
    """Hold p0[1] across the segment, then step up to p1 at the boundary."""
    if p1:
        step = (p1[0], p0[1])  # flat until the next point, then jump
        return dpg.draw_polyline(
            [p0, step, p1],
            color=color,
            thickness=thickness,
            parent=parent,
            tag=tag,
            **kwargs,
        )

    end = (p0[0] + distance, p0[1])
    return dpg.draw_line(
        p0,
        end,
        color=color,
        thickness=thickness,
        parent=parent,
        tag=tag,
        **kwargs,
    )


def curve_points(
    p0: tuple,
    p1: tuple,
    interp: CurveInterpolation = CurveInterpolation.Linear,
    segments: int = 48,
) -> list[tuple[float, float]]:
    """Points of an interpolation curve from p0 to p1, sampled from the playback
    interpolator so the editor can never disagree with what is applied to the audio.
    """
    if interp == CurveInterpolation.Constant:
        # Flat until the next point, then jump
        return [p0, (p1[0], p0[1]), p1]

    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]

    # interpolate(.., 0, 1) returns the normalized shape f(t) in [0, 1]
    pts = []
    for i in range(segments + 1):
        t = i / segments
        f = interpolate(interp, t, 0.0, 1.0)
        pts.append((p0[0] + t * dx, p0[1] + f * dy))

    return pts


def draw_curve(
    p0: tuple,
    p1: tuple = None,
    interp: CurveInterpolation = CurveInterpolation.Linear,
    *,
    color: tuple = (255, 255, 255, 255),
    thickness: int = 2,
    segments: int = 48,
    parent: str = 0,
    tag: str = 0,
    **kwargs,
) -> str:
    """Draw an interpolation curve, see `curve_points`."""
    if p1 is None or interp == CurveInterpolation.Constant:
        return draw_constant(
            p0,
            p1,
            color=color,
            thickness=thickness,
            parent=parent,
            tag=tag,
            **kwargs,
        )

    return dpg.draw_polyline(
        curve_points(p0, p1, interp, segments),
        color=color,
        thickness=thickness,
        parent=parent,
        tag=tag,
        **kwargs,
    )


def draw_circle_segment(
    center: tuple,
    radius: float,
    start_deg: float,
    end_deg: float,
    *,
    color: tuple = (255, 255, 255, 255),
    fill: tuple = (0, 0, 0, -255),
    thickness: int = 1,
    segments: int = 12,
    parent: str = 0,
    tag: str = 0,
    **kwargs,
) -> str:
    points = [center]
    step = (end_deg - start_deg) / segments

    for i in range(segments + 1):
        phi = math.radians(start_deg + i * step)
        x = center[0] + radius * math.cos(phi)
        y = center[1] + radius * math.sin(phi)
        points.append((x, y))

    # dpg doesn't close polygon outlines by itself
    points.append(center)

    return dpg.draw_polygon(
        points,
        color=color,
        fill=fill,
        thickness=thickness,
        parent=parent,
        tag=tag,
        **kwargs,
    )


def add_sector_shade(
    radius: float,
    start_deg: float,
    end_deg: float,
    *,
    parent: str,
    samples: int = 32,
) -> list[int]:
    """Fill a circle sector around the origin of a plot with shade series.

    Polygon fills don't work inside plots. Shade series fill between a lower and an
    upper line over x, so the sector is split into pieces that lie entirely left
    or right of the center. Every vertical line crosses such a piece only once.
    Returns the shade series, which still need a theme for their color.
    """
    lo, hi = sorted((start_deg, end_deg))

    # Split where the sector crosses the vertical through the center
    cuts = [lo]
    cut = 90 + 180 * (math.floor((lo - 90) / 180) + 1)
    while cut < hi:
        cuts.append(cut)
        cut += 180
    cuts.append(hi)

    def y_on_ray(deg: float, x: float, limit: float) -> float:
        phi = math.radians(deg)
        if abs(math.cos(phi)) < 1e-9:
            # Vertical rays would need an infinite tangent
            return limit if math.sin(phi) > 0 else -limit
        return x * math.tan(phi)

    series = []
    for a, b in zip(cuts, cuts[1:]):
        side = 1 if math.cos(math.radians((a + b) / 2)) > 0 else -1
        xs, lower, upper = [], [], []

        for i in range(samples + 1):
            x = side * radius * (i / samples if side > 0 else 1 - i / samples)
            limit = math.sqrt(max(radius * radius - x * x, 0.0))
            ya = y_on_ray(a, x, limit)
            yb = y_on_ray(b, x, limit)
            y0 = max(min(ya, yb), -limit)
            y1 = min(max(ya, yb), limit)
            if y0 > y1:
                # The sector doesn't reach this far
                y0 = y1

            xs.append(x)
            lower.append(y0)
            upper.append(y1)

        series.append(dpg.add_shade_series(xs, lower, y2=upper, parent=parent))

    return series
