"""Post-processing: histories, constraint margins, open-loop verification, files and plots."""
import csv
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from . import models as M
from . import verify

BLUE, ORANGE, AQUA, INK, INK2, GRID = "#257de0", "#f47230", "#00b894", "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "text.color": INK, "axes.grid": True, "grid.color": GRID,
                     "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.titlesize": 9.5, "axes.titlelocation": "left", "lines.linewidth": 2, "savefig.dpi": 150})


def iip(frame, r, v):
    """Drag-free Keplerian impact point (lat, lon); NaN when the orbit does not intersect the surface."""
    R = frame.ecef0 + frame.C @ r
    w = np.array([0, 0, M.OMEGA])
    V = frame.C @ v + np.cross(w, R)
    d, h = np.linalg.norm(R), np.cross(R, V)
    lat_deg, lon_deg, _ = M.ecef_to_geodetic(R)
    rs = np.linalg.norm(M.geodetic_to_ecef(lat_deg, lon_deg, 0.0))
    if d <= rs:
        return M.ecef_to_geodetic(R)[:2]
    ev = np.cross(V, h) / M.MU - R / d
    e, p = np.linalg.norm(ev), h @ h / M.MU
    a = p / (1 - e * e)
    if e >= 1 or a * (1 - e) >= rs:
        return np.nan, np.nan
    nu0 = np.arctan2((R @ V) * np.sqrt(p / M.MU) / d, p / d - 1)
    nu1 = -np.arccos(np.clip((p / rs - 1) / e, -1, 1))              # descending crossing
    mean = lambda nu: (lambda E: E - e * np.sin(E))(2 * np.arctan(np.sqrt((1 - e) / (1 + e)) * np.tan(nu / 2)))
    t = ((mean(nu1) - mean(nu0)) % (2 * np.pi)) * np.sqrt(a ** 3 / M.MU)
    P = ev / e
    Q = np.cross(h / np.linalg.norm(h), P)
    X = rs * (np.cos(nu1) * P + np.sin(nu1) * Q)
    c, s = np.cos(M.OMEGA * t), np.sin(M.OMEGA * t)
    return M.ecef_to_geodetic(np.array([c * X[0] + s * X[1], -s * X[0] + c * X[1], X[2]]))[:2]


SUMMARY_SCHEMA_VERSION = 1
COLS = ["phase", "t_s", "lat_deg", "lon_deg", "alt_m", "downrange_m", "speed_m_s", "fpa_deg", "mass_kg", "throttle",
        "axial_accel_g", "q_Pa", "mach", "alpha_deg", "q_alpha_Pa_deg", "heat_flux_W_m2", "pitch_deg",
        "iip_lat_deg", "iip_lon_deg"]

QUANT = {"dynamic_pressure_Pa": "q_Pa", "heat_flux_W_m2": "heat_flux_W_m2", "axial_accel_g": "axial_accel_g",
         "q_alpha_Pa_deg": "q_alpha_Pa_deg"}


def histories(res):
    fr, out = res.mission.fr, {}
    last = res.phases["s2_burn2"].r[:, -1]
    z0 = fr.R0 / np.linalg.norm(fr.R0)                          # downrange angle is measured from the pad radius
    hor = last - (last @ z0) * z0
    hor /= np.linalg.norm(hor)
    t, tsep = 0.0, res.phases["rise"].T + res.phases["ascent"].T
    for n, d in res.phases.items():
        if n == "flip":
            t = tsep
        kq = res.mission.phase(n).heat_k
        F = res.mission.np_rhs(n)
        rows = []
        for i, s in enumerate(d.s):
            r, v, b, m, th = d.r[:, i], d.v[:, i], d.b[:, i], d.m[i], d.th[i]
            la, lo, h = fr.to_geodetic(r)
            R = fr.R0 + r
            up = np.array(M.up(fr, r)).ravel()
            rho, p, a = M.us76(h)
            V = np.linalg.norm(v)
            at = verify.path_quantities(fr, F, kq, np.r_[r, v, m], b, th)
            al = np.degrees(np.arccos(np.clip(abs(v @ b) / V, 0, 1))) if V > 0.5 else 0.0
            rows.append([n, t + s * d.T, la, lo, h,
                         M.RE * np.arctan2(R @ hor, R @ z0), V, np.degrees(np.arcsin(np.clip(v @ up / V, -1, 1))) if V > 0.5 else 90.0,
                         m, th, at["axial_accel_g"], at["dynamic_pressure_Pa"], V / a, al, at["q_alpha_Pa_deg"],
                         at["heat_flux_W_m2"], np.degrees(np.arcsin(np.clip(b @ up, -1, 1))), *iip(fr, r, v)])
        out[n] = {c: np.array([x[j] for x in rows]) for j, c in enumerate(COLS)}
        t += d.T
    return out


def open_loop(res):
    """Fly the optimised controls from lift-off without corrections. Differences are relative to the optimiser."""
    mis, ph = res.mission, res.phases
    out, y = {}, verify.node(ph["rise"], 0)
    for n in ("rise", "ascent"):
        y = verify.propagate_phase(mis.np_rhs(n), ph[n], y)
    meco = y
    stack2 = mis.masses.stage2_wet_kg + res.payload_kg
    y = np.r_[meco[:6], stack2]
    for n in mis.ascent[2:]:
        if n == "s2_burn2":
            y = y - np.r_[np.zeros(6), res.cfg.stage2.fairing_mass_kg]
        y = verify.propagate_phase(mis.np_rhs(n), ph[n], y)
    ref = np.r_[ph[n].r[:, -1], ph[n].v[:, -1]]
    out["insertion_position_error_m"] = float(np.linalg.norm(y[:3] - ref[:3]))
    out["insertion_velocity_error_m_s"] = float(np.linalg.norm(y[3:6] - ref[3:]))
    if mis.back:
        y = np.r_[meco[:6], meco[6] - stack2]
        for n in mis.back:
            y = verify.propagate_phase(mis.np_rhs(n), ph[n], y)
        out["touchdown_position_error_m"] = float(np.linalg.norm(y[:3] - ph[n].r[:, -1]))
        out["touchdown_velocity_error_m_s"] = float(np.linalg.norm(y[3:6] - ph[n].v[:, -1]))
    return out


def summary(res, H):
    c, mis, ph = res.cfg, res.mission, res.phases
    price = res.stats["payload_per_percent_kg"]
    limits = []
    for x in c.path_constraints.limits:
        used = [n for n in x.phases if n in H]
        if not used:
            continue
        peak = {n: res.peaks[n][x.quantity] for n in used}
        n = max(peak, key=lambda phase: peak[phase])
        limits.append(dict(id=x.id, quantity=x.quantity, limit=x.value, peak=peak[n], peak_phase=n,
                           active=peak[n] > 0.995 * x.value, payload_gain_per_percent_kg=price[x.id]))
    not_applied = {x.id: [phase for phase in x.phases if phase not in H] for x in c.path_constraints.limits}
    not_applied = {limit_id: phases for limit_id, phases in not_applied.items() if phases}
    covered = {(x.quantity, n) for x in c.path_constraints.limits for n in x.phases}
    free = {q: {n: res.peaks[n][q] for n in H if (q, n) not in covered} for q in QUANT}
    phases = []
    for n, d in ph.items():
        phases.append(dict(phase=n, start_s=float(H[n]["t_s"][0]), duration_s=float(d.T),
                           propellant_kg=float(d.m[0] - d.m[-1]), end_altitude_km=float(H[n]["alt_m"][-1] / 1e3),
                           end_speed_m_s=float(H[n]["speed_m_s"][-1])))
    J = H["s2_burn2"]                                           # starts at fairing jettison
    free_molecular = np.array([0.5 * M.us76(h)[0] for h in J["alt_m"]]) * J["speed_m_s"] ** 3
    s = dict(schema_version=SUMMARY_SCHEMA_VERSION, provenance=res.provenance, case=c.name, mode=mis.mode, payload_kg=res.payload_kg, liftoff_mass_kg=float(ph["rise"].m[0]),
             meco=dict(time_s=float(H["ascent"]["t_s"][-1]), speed_m_s=float(H["ascent"]["speed_m_s"][-1]),
                       flight_path_deg=float(H["ascent"]["fpa_deg"][-1]),
                       altitude_km=float(H["ascent"]["alt_m"][-1] / 1e3)),
             phases=phases,
             fairing=dict(time_s=float(J["t_s"][0]), altitude_km=float(J["alt_m"][0] / 1e3),
                          flux_at_jettison_W_m2=float(free_molecular[0]),
                          peak_flux_after_W_m2=float(free_molecular.max()), limit_W_m2=c.ascent.fairing_heat_flux_W_m2),
             limits=limits, limits_not_applied=not_applied, unconstrained_peaks=free,
             open_loop_check=open_loop(res), solver=res.stats)
    if mis.back:
        L = H["landing"]
        s["return_propellant_kg"] = float(ph["flip"].m[0] - ph["landing"].m[-1])
        s["landing_site"] = dict(lat_deg=float(L["lat_deg"][-1]), lon_deg=float(L["lon_deg"][-1]),
                                 distance_from_launch_km=float(L["downrange_m"][-1] / 1e3))
    return s


def _groups(flight):
    """(label, colour, phase names) of the three curves in every plot, without those that are not flown."""
    curves = (("Stage 1 ascent", BLUE, "stack"), ("Stage 2", AQUA, "stage2"), ("Stage 1 return", ORANGE, "stage1"))
    groups = [(label, colour, [name for name, phase in flight.items() if phase.vehicle == vehicle])
              for label, colour, vehicle in curves]
    return [group for group in groups if group[2]]


def plot(res, H, out):
    flight = res.mission.flight
    cat = lambda ns, k: np.concatenate([H[n][k] for n in ns])
    title = f"{res.cfg.name}, {res.mission.mode}: payload {res.payload_kg / 1e3:.2f} t"
    # --- flight profile ---
    fig, ax = plt.subplots(figsize=(9, 5))
    for lab, c, ns in _groups(flight):
        ax.plot(cat(ns, "downrange_m") / 1e3, cat(ns, "alt_m") / 1e3, color=c, label=lab)
    burns = [name for name, phase in flight.items() if phase.is_return and phase.engines_running]
    for n in burns:
        ax.plot(H[n]["downrange_m"] / 1e3, H[n]["alt_m"] / 1e3, color=ORANGE, lw=5, solid_capstyle="butt",
                label="Return burn" if n == burns[0] else None)
    ref = [name for name, phase in flight.items() if phase.vehicle != "stage2"]
    x, y = cat(ref, "downrange_m") / 1e3, cat(ref, "alt_m") / 1e3
    pad = 0.12 * max(np.ptp(x), y.max())
    ax.set(xlim=(x.min() - pad, x.max() + 2.5 * pad), ylim=(0, y.max() * 1.15), xlabel="Downrange distance [km]",
           ylabel="Altitude [km]")
    ax.set_title(title, fontsize=11)
    ax.legend(frameon=False, loc="best")
    fig.tight_layout(), fig.savefig(out / "profile.png"), plt.close(fig)
    # --- histories ---
    panels = [("alt_m", 1e3, "Altitude [km]"), ("speed_m_s", 1e3, "Earth-relative speed [km/s]"),
              ("mass_kg", 1e3, "Mass [t]"), ("throttle", 1, "Throttle per engine [-]"),
              ("q_Pa", 1e3, "Dynamic pressure [kPa]"), ("heat_flux_W_m2", 1e3, "Stagnation heat flux [kW/m²]"),
              ("axial_accel_g", 1, "Sensed axial acceleration [g]"), ("pitch_deg", 1, "Body-axis pitch [deg]")]
    fig, axs = plt.subplots(4, 2, figsize=(10, 11), sharex=True)
    for ax, (k, sc, lab) in zip(axs.flat, panels, strict=False):
        for name, c, ns in _groups(flight):
            ax.plot(cat(ns, "t_s"), cat(ns, k) / sc, color=c, label=name)
            for x in res.cfg.path_constraints.limits:
                for n in set(x.phases) & set(ns) if QUANT[x.quantity] == k else ():
                    ax.plot(H[n]["t_s"][[0, -1]], [x.value / sc] * 2, color=c, lw=1, ls="--")
        ax.set_title(lab)
    for ax in axs[-1]:
        ax.set_xlabel("Time from lift-off [s]")
    h, l = axs[0, 0].get_legend_handles_labels()
    h.append(plt.Line2D([], [], color=INK2, lw=1, ls="--")), l.append("Limit")
    fig.suptitle(title, x=0.01, ha="left", fontsize=11)
    fig.legend(h, l, frameon=False, ncol=4, loc="upper right")
    fig.tight_layout(rect=(0, 0, 1, 0.985)), fig.savefig(out / "histories.png"), plt.close(fig)


def write(res, out):
    """Write summary, trajectory and plots. Returns the summary."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    H = histories(res)
    s = summary(res, H)
    (out / "summary.json").write_text(json.dumps(s, indent=2))
    with open(out / "trajectory.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for h in H.values():
            w.writerows(zip(*[h[c] for c in COLS], strict=True))
    plot(res, H, out)
    return s


def text(s):
    L = [f"\n{s['case']} [{s['mode']}]", f"  payload {s['payload_kg']:.0f} kg, lift-off mass {s['liftoff_mass_kg'] / 1e3:.1f} t",
         "  MECO {time_s:.1f} s, {speed_m_s:.0f} m/s, {flight_path_deg:.1f} deg, {altitude_km:.1f} km".format(**s["meco"])]
    L.append("  fairing {time_s:.1f} s, {altitude_km:.1f} km, flux {flux_at_jettison_W_m2:.0f} of "
             "{limit_W_m2:.0f} W/m2 at jettison, {peak_flux_after_W_m2:.0f} peak after".format(**s["fairing"]))
    if "return_propellant_kg" in s:
        L.append(f"  return propellant {s['return_propellant_kg'] / 1e3:.1f} t, landing "
                 f"{s['landing_site']['distance_from_launch_km']:.1f} km downrange")
    L.append(f"  {'phase':<11}{'start s':>9}{'dur s':>8}{'prop t':>9}{'alt km':>8}{'m/s':>7}")
    L += [f"  {p['phase']:<11}{p['start_s']:9.1f}{p['duration_s']:8.1f}{p['propellant_kg'] / 1e3:9.2f}"
          f"{p['end_altitude_km']:8.1f}{p['end_speed_m_s']:7.0f}" for p in s["phases"]]
    L.append(f"  {'path constraint':<18}{'peak':>10}{'limit':>10}  {'in phase':<10}{'payload for +1 %':>17}")
    L += [f"  {x['id']:<18}{x['peak']:10.4g}{x['limit']:10.4g}  {x['peak_phase']:<10}"
          + (f"{x['payload_gain_per_percent_kg']:14.2f} kg" if x["active"] else f"{'not active':>17}")
          for x in s["limits"]]
    L += [f"  limit {limit_id} not applied in {', '.join(phases)}: not flown"
          for limit_id, phases in s["limits_not_applied"].items()]
    L += [f"  open loop {k}: {v:.3g}" for k, v in s["open_loop_check"].items()]
    return "\n".join(L)


def plot_compare(rows, out, name):
    fig, ax = plt.subplots(figsize=(7, 0.8 + 0.6 * len(rows)))
    y = np.arange(len(rows))[::-1]
    v = [r["payload_kg"] / 1e3 for r in rows]
    ax.barh(y, v, height=0.5, color=BLUE)
    for a, b in zip(y, v, strict=True):
        ax.text(b + 0.01 * max(v), a, f"{b:.1f} t", va="center")
    ax.set_yticks(y, [r["mode"] for r in rows]), ax.grid(False), ax.set_xticks([])
    ax.spines[:].set_visible(False)
    ax.set_title(f"{name}: payload by recovery mode")
    fig.tight_layout(), fig.savefig(out), plt.close(fig)


def plot_sweep(x, y, label, out, name):
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(x, np.array(y) / 1e3, color=BLUE, marker="o", ms=6)
    ax.set(xlabel=label, ylabel="Payload [t]")
    ax.set_title(name)
    fig.tight_layout(), fig.savefig(out), plt.close(fig)
