"""Draw the explanatory figures used in the README.

Usage:
    python src/readme_figures.py            # writes img/explain-*.png

These figures teach the method; they are not experimental results. Wherever a
figure shows a number or a map, it is computed by simulator.py rather than
typed in, so the figures stay consistent with the code:

- explain-sense-and-frontier.png: a real robot map, frontiers and chosen path
- explain-step-order.png:         the order of events within one step
- explain-groups-and-relay.png:   links, groups and relayed maps
- explain-wasted-effort.png:      which observations add to W
- explain-lambda2.png:            algebraic connectivity of four small networks
- explain-snapshot-vs-history.png: equal average lambda_2, different information age
- explain-same-map-three-ranges.png: one paired trial at three ranges
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Patch

import simulator as sim
from animate import SEEN_RGB, UNSEEN_RGB, WALL_RGB, WASTED_RGB, robot_image, team_image

ROOT = Path(__file__).resolve().parent.parent
MASTER_SEED = 2026  # same as every file in configs/

INK, MUTED, RULE = "#191919", "#5c5c5c", "#d9dbe0"
BLUE, ORANGE, VIOLET = "#257de0", "#f47230", "#6a4ce2"
PALE_BLUE, PALE_ORANGE, PALE_GREY = "#e8f1fc", "#fdebe1", "#f3f4f6"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 11, "text.color": INK,
    "axes.titlesize": 12, "axes.titleweight": "bold", "axes.edgecolor": RULE,
    "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
    "figure.facecolor": "white", "savefig.facecolor": "white",
})


def save(fig, out: Path, name: str) -> None:
    fig.savefig(out / name, dpi=170, bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)
    print(f"Saved {out / name}")


def map_axes(ax, shape) -> None:
    h, w = shape
    ax.set(xticks=[], yticks=[], xlim=(-0.5, w - 0.5), ylim=(h - 0.5, -0.5), aspect="equal")


def blank_axes(ax, width, height) -> None:
    ax.set(xlim=(0, width), ylim=(0, height), aspect="equal")
    ax.axis("off")


def robot(ax, x, y, label, color=BLUE, r=0.32) -> None:
    ax.add_patch(Circle((x, y), r, facecolor=color, edgecolor="white", lw=2, zorder=5))
    ax.text(x, y, label, color="white", ha="center", va="center", weight="bold", zorder=6)


def draw_sense_and_frontier(out: Path, step: int = 10) -> None:
    true_map, starts, seeds, _ = sim.make_trial_inputs(MASTER_SEED, 1, 0)
    hist = sim.simulate(true_map, starts, seeds, 0, record=True).history
    shape, width = true_map.shape, true_map.shape[1]
    row, col = (int(v) for v in hist["positions"][step][0])
    own = hist["maps"][step]
    visible = sim.Sensor(true_map).visible((row, col))
    frontier = sim.find_frontiers(own.reshape(shape))
    goal, path = sim.choose_goal(own, row * width + col, shape, np.random.default_rng(0))

    fig, axes = plt.subplots(1, 2, figsize=(10, 5.5))
    truth_img = robot_image(true_map.grid).reshape(-1, 3)
    faded = truth_img * 0.45 + 0.55 * UNSEEN_RGB
    faded[visible] = truth_img[visible]
    open_visible = visible[true_map.grid.ravel()[visible] == sim.OPEN]
    faded[open_visible] = matplotlib.colors.to_rgb("#bcd8f7")
    axes[0].imshow(faded.reshape(*shape, 3), interpolation="nearest")
    axes[0].add_patch(Circle((col, row), sim.SENSING_RADIUS, fill=False, color=BLUE, lw=1.8))
    axes[0].set_title("1. Sense: what the robot can see now")

    own_img = robot_image(own.reshape(shape))
    own_img[frontier] = matplotlib.colors.to_rgb("#8ddccb")
    axes[1].imshow(own_img, interpolation="nearest")
    points = [(row, col)] + [divmod(cell, width) for cell in path]
    axes[1].plot([p[1] for p in points], [p[0] for p in points], color=BLUE, lw=2.5)
    axes[1].plot(goal % width, goal // width, marker="X", ms=12, color=INK, mec="white", mew=1.2, ls="")
    axes[1].set_title("2. Decide: its own map so far")
    for ax in axes:
        map_axes(ax, shape)
        ax.plot(col, row, "o", ms=11, color=BLUE, mec="white", mew=1.8)

    robot_key = plt.Line2D([], [], marker="o", color=BLUE, mec="white", ms=11, ls="", label="Robot")
    wall_key = Patch(color=WALL_RGB, label="Wall")
    axes[0].legend(handles=[
        robot_key, wall_key, Patch(color="#bcd8f7", label="Visible open cell"),
        plt.Line2D([], [], color=BLUE, lw=1.8, label="Sensing radius (5 cells)"),
    ], loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=2, frameon=False, fontsize=10)
    axes[1].legend(handles=[
        Patch(facecolor=SEEN_RGB, edgecolor="#b5b8bf", label="Known open"),
        Patch(color=UNSEEN_RGB, label="Unknown"), Patch(color="#8ddccb", label="Frontier"),
        plt.Line2D([], [], marker="X", color=BLUE, mfc=INK, mec="white", ms=11, lw=2.5,
                   label="Path to nearest frontier"),
    ], loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=2, frameon=False, fontsize=10)
    fig.tight_layout()
    save(fig, out, "explain-sense-and-frontier.png")


def draw_step_order(out: Path) -> None:
    fig, ax = plt.subplots(figsize=(10, 4.2))
    blank_axes(ax, 20, 9.4)
    ax.set_ylim(0.8, 8.7)
    boxes = [
        ("1. Move", "Every robot moves one\ncell, or stays put", PALE_GREY, RULE),
        ("2. Sense", "Each robot adds what\nit sees to its own map", PALE_GREY, RULE),
        ("3. Count repeats", "Was a cell new to this\nrobot, but not to the team?", PALE_ORANGE, ORANGE),
        ("4. Link", "Find who is in range\nand form the groups", PALE_BLUE, BLUE),
        ("5. Share", "Each group merges its\nmaps and timestamps", PALE_BLUE, BLUE),
        ("6. Record, then plan", "Log measures, test for the\nend, choose new goals", PALE_GREY, RULE),
    ]
    xs, w, h = [0.1, 7.1, 14.1], 5.8, 2.8
    spots = [(x, 5.7) for x in xs] + [(x, 1.0) for x in reversed(xs)]
    for (x, y), (title, body, fill, edge) in zip(spots, boxes):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.3",
                                    facecolor=fill, edgecolor=edge, lw=1.5))
        ax.text(x + w / 2, y + 2.1, title, ha="center", va="center", weight="bold", fontsize=12.5)
        ax.text(x + w / 2, y + 0.95, body, ha="center", va="center", fontsize=10.5, color=MUTED)
    arrows = [((5.95, 7.1), (7.05, 7.1)), ((12.95, 7.1), (14.05, 7.1)), ((17, 5.6), (17, 3.9)),
              ((14.05, 2.4), (12.95, 2.4)), ((7.05, 2.4), (5.95, 2.4)), ((3, 3.9), (3, 5.6))]
    for a, b in arrows:
        ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=17, color=INK, lw=1.6))
    ax.text(3.3, 4.75, "next step", va="center", color=MUTED)
    ax.text(16.7, 4.75, "repeats are counted before sharing", va="center", ha="right", color=MUTED)
    save(fig, out, "explain-step-order.png")


def draw_groups_and_relay(out: Path) -> None:
    r_c = 6
    names = "ABCD"
    xy = np.array([(2, 3), (7, 5), (12, 3), (20, 4)], dtype=float)
    adj = sim.compute_links(xy, r_c)
    groups = sim.compute_groups(adj)
    # One made-up cell per robot, merged with the simulator's own merge rule.
    before = np.full((4, 4), sim.UNKNOWN, dtype=np.int8)
    np.fill_diagonal(before, sim.OPEN)
    after = before.copy()
    for g in groups:
        after[g] = sim.merge_maps(after[g])

    fig, (ax, table) = plt.subplots(2, 1, figsize=(10, 6.6), height_ratios=[1.55, 1])
    blank_axes(ax, 25, 11.8)
    ax.set_ylim(-3.2, 12.6)
    ax.add_patch(Circle(xy[1], r_c, facecolor=PALE_BLUE, edgecolor=BLUE, lw=1.3, ls=(0, (5, 3))))
    for i, j in np.argwhere(np.triu(adj)):
        ax.plot(*zip(xy[i], xy[j]), color=BLUE, lw=3)
    for i, name in enumerate(names):
        robot(ax, *xy[i], name, VIOLET if i == 3 else BLUE, r=0.85)
    ax.text(7, 11.6, "B's communication range", ha="center", color=MUTED)
    ax.text(7, 1.3, "A and C are too far\napart to link", ha="center", va="center", color=MUTED, fontsize=10.5)
    ax.text(20, 1.7, "D is out of range\nof everyone", ha="center", va="center", color=MUTED)
    ax.text(7, -2.7, "Group 1: A, B, C", ha="center", weight="bold")
    ax.text(20, -2.7, "Group 2: D alone", ha="center", weight="bold")

    blank_axes(table, 25, 8)
    for x0, title, maps in ((1.2, "Maps before sharing", before), (14.2, "Maps after sharing", after)):
        table.text(x0 + 4.7, 7.4, title, ha="center", weight="bold")
        for i, name in enumerate(names):
            y = 5.4 - 1.6 * i
            table.text(x0, y + 0.55, f"{name} knows", va="center")
            for j in range(4):
                known = maps[i, j] != sim.UNKNOWN
                color = (VIOLET if j == 3 else BLUE) if known else PALE_GREY
                table.add_patch(plt.Rectangle((x0 + 4 + 1.5 * j, y), 1.35, 1.1, facecolor=color))
                if known:
                    table.text(x0 + 4.68 + 1.5 * j, y + 0.52, f"{names[j]}'s", color="white",
                               ha="center", va="center", fontsize=9.5, weight="bold")
    table.add_patch(FancyArrowPatch((11.6, 3.6), (13.6, 3.6), arrowstyle="-|>", mutation_scale=20, color=INK, lw=1.8))
    fig.subplots_adjust(hspace=0.05)
    save(fig, out, "explain-groups-and-relay.png")


def draw_wasted_effort(out: Path) -> None:
    # (title, step A sees the cell, step the maps are shared, step B sees it, explanation)
    cases = [
        ("First discovery", 12, None, None, "Nobody had seen the cell before.\nThis is useful work."),
        ("Repeated discovery", 12, None, 40, "A had already seen it, but B's own\nmap still says \"unknown\"."),
        ("Already shared", 12, 25, 40, "B got the cell from A at step 25,\nso it is not new to B at step 40."),
        ("Same step", 12, None, 12, "Neither could have known. Logged\nseparately as a same-step duplicate."),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(10, 6.3))
    for ax, (title, a, shared, b, why) in zip(axes.flat, cases):
        # Replay the case for a single open cell with the simulator's own counter.
        cell, none = np.array([0]), np.empty(0, dtype=np.int64)
        first_seen, w_total, b_knows = np.array([-1]), 0, False
        for t in range(50):
            b_knows |= t == shared
            seen = [cell if t == a else none, cell if t == b and not b_knows else none]
            w_total += sim.count_discoveries(seen, first_seen, t).repeated
        ax.set(xlim=(-8, 54), ylim=(-3.1, 2.7))
        ax.axis("off")
        ax.add_patch(FancyBboxPatch((-7, -3), 60, 5.6, boxstyle="round,pad=0,rounding_size=0.8",
                                    mutation_aspect=0.1, facecolor=PALE_ORANGE if w_total else PALE_GREY,
                                    edgecolor=ORANGE if w_total else RULE, lw=1.5))
        ax.text(-5, 2.0, title, weight="bold", fontsize=12.5, va="center")
        ax.text(51, 2.0, f"W + {w_total}", weight="bold", fontsize=12.5, va="center", ha="right",
                color="#b8430a" if w_total else MUTED)
        for y, name in ((0.95, "A"), (-0.45, "B")):
            ax.text(-5, y, name, va="center", weight="bold")
            ax.plot([-1, 50], [y, y], color="#b5b8bf", lw=1.5, zorder=1)
        ax.plot(a, 0.95, "o", ms=12, color=BLUE, mec="white", mew=1.5)
        ax.text(a + 2, 1.27, f"sees cell, step {a}", fontsize=9.5, color=MUTED, va="center")
        if shared:
            ax.add_patch(FancyArrowPatch((shared, 0.95), (shared, -0.4), arrowstyle="-|>", mutation_scale=15, color=BLUE, lw=2))
            ax.text(shared + 1.2, 0.3, "maps shared, step 25", fontsize=9.5, color=MUTED, va="center")
        if b is not None:
            ax.plot(b, -0.45, "o", ms=12, color=ORANGE if w_total else BLUE, mec="white", mew=1.5)
            right = b < 30
            ax.text(b + 2 if right else b - 2, -0.83, f"sees cell, step {b}", fontsize=9.5, color=MUTED,
                    va="center", ha="left" if right else "right")
        ax.text(-5, -2.05, why, fontsize=10.5, va="center", linespacing=1.35)
    fig.subplots_adjust(wspace=0.04, hspace=0.06)
    save(fig, out, "explain-wasted-effort.png")


def draw_lambda2(out: Path) -> None:
    pos = np.array([(0, 1), (1, 1), (1, 0), (0, 0)], dtype=float)
    ring = [(0, 1), (1, 2), (2, 3), (3, 0)]
    networks = [
        ("Split", [(0, 1), (2, 3)], "Two pairs that cannot\nreach each other"),
        ("Chain", ring[:3], "Connected, but one lost\nlink splits the team"),
        ("Ring", ring, "Any single link\ncan fail safely"),
        ("Fully linked", ring + [(0, 2), (1, 3)], "Every robot talks\nto every other"),
    ]
    fig, axes = plt.subplots(1, 4, figsize=(10, 3.7))
    for ax, (title, edges, note) in zip(axes, networks):
        adj = np.zeros((4, 4), dtype=bool)
        for i, j in edges:
            adj[i, j] = adj[j, i] = True
            ax.plot(*zip(pos[i], pos[j]), color=BLUE, lw=3, zorder=1)
        lam = max(0.0, sim.algebraic_connectivity(adj))
        ax.scatter(*pos.T, s=330, color=BLUE, edgecolors="white", linewidths=2, zorder=2)
        ax.set(xlim=(-0.35, 1.35), ylim=(-1.35, 1.35), aspect="equal", title=title)
        ax.axis("off")
        ax.text(0.5, -0.5, f"λ₂ = {lam:.2f}".replace(".00", ""), ha="center", va="center", fontsize=15, weight="bold")
        ax.text(0.5, -0.98, note, ha="center", va="center", fontsize=10, color=MUTED)
    fig.tight_layout(w_pad=0.5)
    save(fig, out, "explain-lambda2.png")


def draw_snapshot_vs_history(out: Path) -> None:
    horizon = 100
    schedules = [("One long contact", set(range(45, 55))), ("Ten short contacts", set(range(5, 100, 10)))]
    linked_adj = np.array([[False, True], [True, False]])
    fig, axes = plt.subplots(2, 2, figsize=(10, 5.3), sharex=True, sharey="row", height_ratios=[0.22, 1])
    for k, (title, contacts) in enumerate(schedules):
        u, ages, lams, meetings, previous = np.zeros((2, 2), dtype=np.int64), [], [], 0, None
        for t in range(horizon):
            linked = t in contacts
            u[[0, 1], [0, 1]] = t
            if linked:
                sim.merge_timestamps(u, [0, 1])
            meetings += bool(linked and previous is False)
            previous = linked
            ages.append((t - u).sum() / 2)
            lams.append(sim.algebraic_connectivity(linked_adj & linked))
        strip, ax = axes[0, k], axes[1, k]
        for t in contacts:
            strip.axvspan(t, t + 1, color=BLUE, lw=0)
        strip.set(yticks=[], xlim=(0, horizon), title=title)
        strip.tick_params(length=0)
        strip.set_facecolor(PALE_GREY)
        ax.step(range(horizon), ages, where="post", color=BLUE, lw=2)
        ax.axhline(np.mean(ages), color=MUTED, lw=1.5, ls=(0, (6, 4)))
        # Sit the label where the curve is not: in the contact gap, or above the peaks.
        x, y = (47, np.mean(ages) + 0.8) if k == 0 else (1, 11)
        ax.text(x, y, f"average {np.mean(ages):.1f}", color=INK, weight="bold", va="bottom", fontsize=10.5)
        ax.set(xlabel="step", ylim=(0, 53))
        ax.grid(axis="y", color="#eceef1", lw=0.8)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        strip.spines[:].set_visible(False)
        plural = "meeting" if meetings == 1 else "meetings"
        ax.text(0.5, -0.27, f"Average λ₂ = {np.mean(lams):.1f}   |   {meetings} {plural}",
                transform=ax.transAxes, ha="center", va="top", fontsize=11.5)
    axes[0, 0].set_ylabel("linked", rotation=0, ha="right", va="center")
    axes[1, 0].set_ylabel("information age (steps)")
    fig.tight_layout(h_pad=0.6, w_pad=2)
    save(fig, out, "explain-snapshot-vs-history.png")


def draw_same_map_three_ranges(out: Path, n_robots: int = 4, trial: int = 0) -> None:
    true_map, starts, seeds, _ = sim.make_trial_inputs(MASTER_SEED, n_robots, trial)
    shape = true_map.shape
    fig, axes = plt.subplots(1, 3, figsize=(10, 4.4))
    for ax, r_c in zip(axes, (0, 6, math.inf)):
        res = sim.simulate(true_map, starts, seeds, r_c, record=True)
        assert res.stop_reason == "full_coverage"
        wasted = np.zeros(true_map.grid.size, dtype=bool)
        wasted[np.concatenate(res.history["repeated"]).astype(np.int64)] = True
        ax.imshow(team_image(true_map.grid, res.first_seen.reshape(shape), wasted.reshape(shape), res.final_step),
                  interpolation="nearest")
        final = res.history["positions"][-1]
        links = res.history["links"][-1]
        ax.add_collection(LineCollection([[final[i][::-1], final[j][::-1]] for i, j in links], colors=BLUE, linewidths=1.8))
        ax.plot(final[:, 1], final[:, 0], "o", ms=8, color=BLUE, mec="white", mew=1.3, ls="")
        map_axes(ax, shape)
        name = {0: "No communication", 6: "Range of 6 cells"}.get(r_c, "Unlimited range")
        ax.set_title(name)
        ax.set_xlabel(f"W = {res.wasted_effort:,}   |   done at step {res.final_step}", color=INK, fontsize=11, labelpad=7)
        print(f"  r_c={r_c}: F={true_map.n_open} W={res.wasted_effort} steps={res.final_step} {res.stop_reason}")
    fig.legend(handles=[
        Patch(color=WASTED_RGB, label="Rediscovered at least once"),
        Patch(facecolor=SEEN_RGB, edgecolor="#b5b8bf", label="Never rediscovered"),
        Patch(color=WALL_RGB, label="Wall"),
        plt.Line2D([], [], marker="o", color=BLUE, mec="white", ms=9, lw=1.8, label="Robot and link"),
    ], loc="lower center", ncol=4, frameon=False, fontsize=10)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    save(fig, out, "explain-same-map-three-ranges.png")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=ROOT / "img")
    out = p.parse_args(argv).out
    out.mkdir(parents=True, exist_ok=True)
    for draw in (draw_sense_and_frontier, draw_step_order, draw_groups_and_relay, draw_wasted_effort,
                 draw_lambda2, draw_snapshot_vs_history, draw_same_map_three_ranges):
        draw(out)


if __name__ == "__main__":
    main()
