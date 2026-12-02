"""5-terminal Center-Tap Transformer component (`p1, p2, s1, ct, s2`) without Qt."""

from __future__ import annotations

import math

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import parse_engineering_value


class CenterTapTransformer(Component):
    """5-pin center-tapped transformer (`p1`, `p2`, `s1`, `ct`, `s2`).

    Secondary terminals ``s1`` and ``s2`` produce anti-phase half-winding voltages
    relative to the center-tap ``ct``:
        ``v_s1 - v_ct = +n_half * (v_p1 - v_p2)``
        ``v_s2 - v_ct = -n_half * (v_p1 - v_p2)``
    where ``n_half = 0.5 * sqrt(l_secondary_total / l_primary)``.
    """

    DEFAULT_L_PRIMARY: float = 10.0
    DEFAULT_L_SECONDARY_TOTAL: float = 2.5
    DEFAULT_COUPLING_K: float = 0.999
    DEFAULT_R_WINDING: float = 0.1

    def __init__(
        self,
        name: str,
        node_p1: str,
        node_p2: str,
        node_s1: str,
        node_ct: str,
        node_s2: str,
        *,
        l_primary: float | str = DEFAULT_L_PRIMARY,
        l_secondary_total: float | str = DEFAULT_L_SECONDARY_TOTAL,
        coupling_k: float | str = DEFAULT_COUPLING_K,
        r_winding: float | str = DEFAULT_R_WINDING,
        is_ideal: bool = True,
        label: str | None = None,
        show_value: bool = True,
    ) -> None:
        lp_val = parse_engineering_value(l_primary)
        ls_val = parse_engineering_value(l_secondary_total)
        k_val = parse_engineering_value(coupling_k)
        rw_val = parse_engineering_value(r_winding)

        if lp_val <= 0.0:
            raise ValueError(
                f"CenterTapTransformer {name!r}: l_primary must be > 0 H (got {lp_val})."
            )
        if ls_val <= 0.0:
            raise ValueError(
                f"CenterTapTransformer {name!r}: l_secondary_total must be > 0 H (got {ls_val})."
            )
        if not (0.0 < k_val <= 1.0):
            raise ValueError(
                f"CenterTapTransformer {name!r}: coupling_k must be in (0, 1] (got {k_val})."
            )
        if rw_val <= 0.0:
            raise ValueError(
                f"CenterTapTransformer {name!r}: r_winding must be > 0 ohm (got {rw_val})."
            )

        super().__init__(
            name,
            (node_p1, node_p2, node_s1, node_ct, node_s2),
            label=label,
            show_value=show_value,
        )
        self.l_primary: float = lp_val
        self.l_secondary_total: float = ls_val
        self.coupling_k: float = k_val
        self.r_winding: float = rw_val
        self.is_ideal: bool = bool(is_ideal)

        self.set_max_ratings(max_power=500.0, max_voltage=400.0, max_current=20.0)
        self.i_mag_prev: float = 0.0
        self.v_prev_primary: float = 0.0
        self.v_s1_ct: float = 0.0
        self.v_s2_ct: float = 0.0
        self.i_secondary_top: float = 0.0
        self.i_secondary_bot: float = 0.0

    @property
    def component_type(self) -> str:
        return "center_tap_transformer"

    @property
    def node_p1(self) -> str:
        return self.nodes[0]

    @property
    def node_p2(self) -> str:
        return self.nodes[1]

    @property
    def node_s1(self) -> str:
        return self.nodes[2]

    @property
    def node_ct(self) -> str:
        return self.nodes[3]

    @property
    def node_s2(self) -> str:
        return self.nodes[4]

    @property
    def turns_ratio(self) -> float:
        """Full secondary-to-primary turns ratio `sqrt(L_s_total / L_p)`."""
        return math.sqrt(self.l_secondary_total / max(self.l_primary, 1e-12))

    @property
    def half_turns_ratio(self) -> float:
        """Half-winding turns ratio `0.5 * turns_ratio * (1 if ideal else k)`."""
        k_eff = 1.0 if self.is_ideal else self.coupling_k
        return 0.5 * self.turns_ratio * k_eff

    @property
    def display_value(self) -> str:
        n_total = self.turns_ratio
        if n_total >= 1.0:
            return f"1:{n_total:g} CT"
        inv = 1.0 / max(n_total, 1e-9)
        return f"{inv:g}:1 CT"

    def reset_state(self) -> None:
        super().reset_state()
        self.i_mag_prev = 0.0
        self.v_prev_primary = 0.0
        self.v_s1_ct = 0.0
        self.v_s2_ct = 0.0
        self.i_secondary_top = 0.0
        self.i_secondary_bot = 0.0

    def companion_stamp(
        self,
        *,
        dt: float = 0.0,
        method: str = "trapezoidal",
        mode: str = "dc",
    ) -> tuple[list[list[float]], list[float]]:
        """Return 5x5 MNA conductance matrix and RHS for `(p1, p2, s1, ct, s2)`."""
        _ = method
        mat = [[0.0] * 5 for _ in range(5)]
        rhs = [0.0] * 5

        nh = self.half_turns_ratio
        r_half = max(0.5 * self.r_winding, 1e-4)
        g_half = 1.0 / r_half

        # Upper half-winding: s1 wrt ct = +nh * (p1 - p2)
        c_top = (nh, -nh, -1.0, 1.0, 0.0)
        # Lower half-winding: ct wrt s2 = +nh * (p1 - p2) => s2 wrt ct = -nh * (p1 - p2)
        c_bot = (nh, -nh, 0.0, -1.0, 1.0)

        for vec in (c_top, c_bot):
            for i in range(5):
                vi = vec[i]
                if vi == 0.0:
                    continue
                for j in range(5):
                    vj = vec[j]
                    if vj != 0.0:
                        mat[i][j] += g_half * vi * vj

        # Primary magnetizing inductance companion in transient + minimal DC bleed
        g_pri_bleed = 1e-6 if self.is_ideal else (1.0 / max(self.r_winding * 100.0, 10.0))
        if mode != "dc" and dt > 0.0:
            g_mag = dt / max(self.l_primary, 1e-12)
            g_tot = g_mag + g_pri_bleed
            mat[0][0] += g_tot
            mat[1][1] += g_tot
            mat[0][1] -= g_tot
            mat[1][0] -= g_tot
            rhs[0] -= self.i_mag_prev
            rhs[1] += self.i_mag_prev
        else:
            mat[0][0] += g_pri_bleed
            mat[1][1] += g_pri_bleed
            mat[0][1] -= g_pri_bleed
            mat[1][0] -= g_pri_bleed

        # Tiny high-impedance isolation bleed (p2 <-> ct) so isolated grounds never singularixe
        g_iso = 1e-9
        mat[1][1] += g_iso
        mat[3][3] += g_iso
        mat[1][3] -= g_iso
        mat[3][1] -= g_iso
        return mat, rhs

    def ac_admittance_matrix(self, omega: float) -> list[list[complex]]:
        """Return 5x5 complex nodal admittance matrix at angular frequency `omega`."""
        mat: list[list[complex]] = [[0j] * 5 for _ in range(5)]
        nh = self.half_turns_ratio
        r_half = max(0.5 * self.r_winding, 1e-4)
        g_half = complex(1.0 / r_half)

        c_top = (nh, -nh, -1.0, 1.0, 0.0)
        c_bot = (nh, -nh, 0.0, -1.0, 1.0)
        for vec in (c_top, c_bot):
            for i in range(5):
                vi = vec[i]
                if vi == 0.0:
                    continue
                for j in range(5):
                    vj = vec[j]
                    if vj != 0.0:
                        mat[i][j] += g_half * vi * vj

        z_mag = complex(max(self.r_winding, 1e-4), omega * max(self.l_primary, 1e-12))
        y_mag = 1.0 / z_mag
        mat[0][0] += y_mag
        mat[1][1] += y_mag
        mat[0][1] -= y_mag
        mat[1][0] -= y_mag

        g_iso = complex(1e-9)
        mat[1][1] += g_iso
        mat[3][3] += g_iso
        mat[1][3] -= g_iso
        mat[3][1] -= g_iso
        return mat

    def update_companion_state(
        self,
        node_voltages: dict[str, float],
        *,
        dt: float = 0.0,
        method: str = "trapezoidal",
        mode: str = "dc",
    ) -> float:
        """Update winding voltages, magnetizing current state, and primary current telemetry."""
        _ = method
        vp1 = float(node_voltages.get(self.node_p1, 0.0))
        vp2 = float(node_voltages.get(self.node_p2, 0.0))
        vs1 = float(node_voltages.get(self.node_s1, 0.0))
        vct = float(node_voltages.get(self.node_ct, 0.0))
        vs2 = float(node_voltages.get(self.node_s2, 0.0))

        v_p = vp1 - vp2
        v_top = vs1 - vct
        v_bot = vs2 - vct
        nh = self.half_turns_ratio
        r_half = max(0.5 * self.r_winding, 1e-4)
        g_half = 1.0 / r_half

        i_top_out = g_half * (nh * v_p - v_top)
        i_bot_out = g_half * (-nh * v_p - v_bot)

        if mode != "dc" and dt > 0.0:
            self.i_mag_prev += (dt / max(self.l_primary, 1e-12)) * v_p
        self.v_prev_primary = v_p
        self.v_s1_ct = v_top
        self.v_s2_ct = v_bot
        self.i_secondary_top = i_top_out
        self.i_secondary_bot = i_bot_out

        i_pri = nh * (i_top_out - i_bot_out) + self.i_mag_prev
        self.voltage = v_p
        self.current = i_pri
        self.power = abs(v_p * i_pri)
        return self.current
