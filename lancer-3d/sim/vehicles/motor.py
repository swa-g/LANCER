"""EV-style motor torque envelope — ported from LANCER-2D's
`ElectricMotorModel.available_torque` (constant torque below a base RPM,
constant power / field-weakening above it), plus a small resolver that
derives sensible defaults for a blueprint that predates these fields from
its existing `max_engine_force`/`top_speed` numbers, so old presets keep
driving close to their previous feel instead of needing an immediate
retune. Kept as plain functions (no class/state) — this module has no
per-vehicle persistent state, unlike LANCER-2D's OOP motor/drivetrain/
battery split (which this port deliberately doesn't carry over yet; see
AGENT-INSTRUCTIONS.md's plan for the deferred battery/drivetrain phase).
"""

from __future__ import annotations

import math

# Fraction of max_rpm used as the "base speed" (where constant-torque meets
# constant-power) when deriving defaults from a legacy blueprint — matches
# a typical EV's field-weakening point sitting well below redline.
_DEFAULT_BASE_RPM_FRAC = 0.3
_DEFAULT_SPEED_GAIN = 0.8   # 1/s; proportional-controller responsiveness


def map_throttle(curve: list, alpha: float) -> float:
    """Piecewise-linear interpolation of a throttle-sensitivity curve
    (`[[pedal, output], ...]`, pedal ascending, endpoints fixed at 0->0 and
    1->1) at raw pedal position `alpha` (0..1) — ported from LANCER-2D's
    `ElectricMotorModel.map_throttle`. An empty/falsy curve is a linear
    passthrough."""
    alpha = max(0.0, min(1.0, alpha))
    if not curve:
        return alpha
    if alpha <= curve[0][0]:
        return curve[0][1]
    if alpha >= curve[-1][0]:
        return curve[-1][1]
    for i in range(len(curve) - 1):
        x0, y0 = curve[i]
        x1, y1 = curve[i + 1]
        if x0 <= alpha <= x1:
            t = (alpha - x0) / (x1 - x0) if x1 > x0 else 0.0
            return y0 + t * (y1 - y0)
    return curve[-1][1]


def available_torque(max_torque_nm: float, max_power_kw: float, max_rpm: float, rpm: float) -> float:
    """Peak torque (Nm) the motor can produce at this |rpm| — flat
    `max_torque_nm` below the power-limited base speed, then whatever power
    at that rpm allows above it."""
    rpm = abs(rpm)
    if max_rpm > 0.0 and rpm >= max_rpm:
        return 0.0
    tau = max_torque_nm
    if rpm > 1.0 and max_power_kw > 0.0:
        omega = 2.0 * math.pi * rpm / 60.0
        tau = min(tau, (max_power_kw * 1000.0) / omega)
    return max(0.0, tau)


def resolve_motor_params(pwr: dict, wheel_radius: float) -> dict:
    """Reads max_torque_nm/max_power_kw/max_rpm/speed_gain off `pwr` if
    present; otherwise derives them from the legacy max_engine_force/
    top_speed fields every existing preset already has, so a blueprint that
    predates this feature still gets a physically-consistent envelope
    instead of crashing on a missing key."""
    if "max_torque_nm" in pwr and "max_rpm" in pwr:
        max_torque_nm = pwr["max_torque_nm"]
        max_rpm = pwr["max_rpm"]
        max_power_kw = pwr.get("max_power_kw")
        if max_power_kw is None:
            base_rpm = max_rpm * _DEFAULT_BASE_RPM_FRAC
            omega_base = 2.0 * math.pi * base_rpm / 60.0
            max_power_kw = max_torque_nm * omega_base / 1000.0
        return {
            "max_torque_nm": max_torque_nm,
            "max_power_kw": max_power_kw,
            "max_rpm": max_rpm,
            "speed_gain": pwr.get("speed_gain", _DEFAULT_SPEED_GAIN),
        }

    # Legacy derivation: no separate drivetrain ratio in this simplified
    # port (deferred, see the module docstring), so "motor rpm" == wheel
    # rpm and the old flat max_engine_force becomes the low-speed torque
    # ceiling directly (force = torque / wheel_radius).
    r = max(0.01, wheel_radius)
    max_torque_nm = pwr["max_engine_force"] * r
    top_speed = max(0.1, pwr.get("top_speed", 10.0))
    max_rpm = (top_speed / r) * 60.0 / (2.0 * math.pi)
    base_rpm = max_rpm * _DEFAULT_BASE_RPM_FRAC
    omega_base = 2.0 * math.pi * base_rpm / 60.0
    max_power_kw = max_torque_nm * omega_base / 1000.0
    return {
        "max_torque_nm": max_torque_nm,
        "max_power_kw": max_power_kw,
        "max_rpm": max_rpm,
        "speed_gain": _DEFAULT_SPEED_GAIN,
    }
