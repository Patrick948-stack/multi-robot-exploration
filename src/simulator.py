"""Grid simulator for communication-constrained multi-robot exploration.

Section numbers in comments refer to docs/simulation-plan.md.

How the file is laid out, top to bottom:
    1. Constants and small data classes
    2. Map generation (plan section 2)
    3. Start cells and sensing (plan section 3)
    4. Frontiers and goal choice (plan section 4)
    5. Communication: links, groups, map merging (plan section 5)
    6. Wasted-effort counting (plan section 7)
    7. Seeds (plan section 10)
    8. simulate(): one full trial, step by step
    9. summarize() and run_trial(): what experiment.py calls

Conventions used throughout:
- A cell is a (row, col) tuple, or a flat index row * width + col internally.
  "Flat" means the 2D grid is stretched into one long list, row after row.
  Cell (2, 3) on a grid 10 wide is flat index 2 * 10 + 3 = 23.
- Neighbors are up/down/left/right only. Diagonals do not count as neighbors.
- Time is counted in integer steps, starting at t = 0.
- Robots are indexed 0 .. N-1.

Choices made where the plan leaves room (each is marked "CHOICE" below):
- Walls are placed as random rectangular blocks (1 to 3 cells per side). A
  block that would cut off any open cell from the rest is rejected and a new
  one is drawn, so every finished map is fully connected.
- The entrance is the middle cell of the left edge, and the cells within
  3 walking steps of it are kept free of walls so robots have room to start.
- "Within 2 cells of the entrance" is measured in walking steps.
- Line of sight on a diagonal step is blocked when both cells beside the
  corner are walls (or outside the grid).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Sequence

import numpy as np
from scipy import ndimage
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components


# ---------------------------------------------------------------------------
# Cell states and fixed settings
# ---------------------------------------------------------------------------

# The three things a cell can be. These numbers are stored directly in the grids.
UNKNOWN = -1  # "this robot has not seen this cell yet". Only appears in robot maps, never in the true map
OPEN = 0      # free ground a robot can walk on
WALL = 1      # blocked
_OUTSIDE = 2  # padding value used inside the sensor only (means "off the edge of the grid")

SENSING_RADIUS = 5        # how far a robot sees, in cells, straight-line distance (section 3)
OBSTACLE_DENSITY = 0.20   # share of the grid that is wall. Main value; 0.10 and 0.30 later (Decisions)
OPEN_CELLS_PER_ROBOT = 300  # target open cells per robot (section 2)
STEP_CAP_FACTOR = 4       # run stops at 4 x F steps if not finished (section 6). F = number of open cells
START_ZONE_RADIUS = 2     # robots start within this many walking steps of the entrance (section 3)
ENTRANCE_CLEAR_RADIUS = 3  # CHOICE: no walls this close to the entrance
MAX_BLOCK_SIDE = 3        # CHOICE: wall blocks are 1x1 up to 3x3

# The two ways a robot can decide when to pick a new goal (section 4):
#   "immediate": as soon as its goal stops being a frontier (main plan)
#   "on_arrival": only once it has reached its goal (check run)
REPLAN_RULES = ("immediate", "on_arrival")
# Coverage levels whose first-reached step gets recorded (section 6). These are
# timestamps only. They never stop a run.
MILESTONES = (90, 99, 100)

# A plus-shaped pattern: a cell touches the ones above, below, left and right,
# but not the diagonal ones. Used when counting connected regions of open cells.
_FOUR_CONNECTED = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]])


class MapDisagreementError(RuntimeError):
    """Raised when two robots hold different known values for the same cell (section 5).

    This should be impossible with error-free sensing, because every robot
    reads the same true map. If it ever happens, the run stops on purpose so
    the bug can be found instead of hidden.
    """


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class TrueMap:
    """Ground truth about the world. Held by the simulator only. Robots never read it (section 2).

    A dataclass is a plain container: it just stores the three fields below.

    grid:     2D int8 array of OPEN / WALL. No UNKNOWN cells.
    entrance: the (row, col) cell robots start near.
    n_open:   F, the number of open cells (all mutually reachable).
    """

    grid: np.ndarray
    entrance: tuple[int, int]
    n_open: int

    @property
    def shape(self) -> tuple[int, int]:
        # Lets other code write true_map.shape instead of true_map.grid.shape.
        # It is (rows, columns).
        return self.grid.shape


@dataclass
class DiscoveryCounts:
    """What count_discoveries found on one step.

    repeated:             number of repeated discoveries this step. Adds to W (wasted effort)
    same_step_duplicates: cells two or more robots saw for the first time on this same step.
                          Kept out of W
    new_team_cells:       open cells the team saw for the first time this step
    repeated_cells:       flat indices of the repeated discoveries (with repeats)
    """

    repeated: int                 # adds to W
    same_step_duplicates: int     # kept out of W
    new_team_cells: int           # open cells the team saw for the first time
    repeated_cells: np.ndarray    # flat indices of repeated discoveries (with repeats)


@dataclass
class TrialResult:
    """Everything one simulated trial produces. simulate() returns one of these."""

    n_robots: int
    r_c: float
    n_open: int
    stop_reason: str                       # "full_coverage" or "step_cap"
    final_step: int                        # last step t that was run
    steps: dict[str, list]                 # one list per measurement, one entry per step
    first_step_at: dict[int, int | None]   # 90 / 99 / 100 -> step, None = not reached
    wasted_effort: int
    same_step_duplicates: int
    wasted_effort_at_90: int | None
    total_movement: int
    meetings: list[tuple[int, int, int]]   # (t, i, j) with i < j
    first_seen: np.ndarray                 # flat: step each cell was first seen by the team, -1 if never
    history: dict | None = None            # only filled when record=True


# The names of the per-step measurements, in the order they are stored in
# TrialResult.steps. Each one gets a list with one value per step.
STEP_COLUMNS = (
    "t",
    "coverage",
    "wasted_effort",
    "same_step_duplicates",
    "new_team_cells",
    "mean_degree",
    "lambda_2",
    "connected",
    "n_groups",
    "mean_information_age",
    "new_meetings",
    "moving_robots",
)


# ---------------------------------------------------------------------------
# Map generation (section 2)
# ---------------------------------------------------------------------------

def generate_map(
    n_robots: int,
    obstacle_density: float = OBSTACLE_DENSITY,
    rng: np.random.Generator | None = None,
    open_cells_per_robot: int = OPEN_CELLS_PER_ROBOT,
) -> TrueMap:
    """Build one random, fully connected map for one trial.

    Inputs
        n_robots:             int. Team size N.
        obstacle_density:     float in [0, 1). Share of all grid cells that should be wall.
        rng:                  numpy random generator, or None. Source of every random choice.
                              With None a fresh unseeded one is made, so each call differs.
                              The experiments always pass a seeded one, so a trial can replay.
        open_cells_per_robot: int. Target number of open cells for each robot.

    Returns
        A TrueMap: the grid (0 open, 1 wall), the entrance cell, and F (the open-cell count).

    What it does
        Makes a square grid of open ground, then stamps random rectangular wall
        blocks onto it until about obstacle_density of the cells are wall.

    Logic
        1. Pick the grid side so that, after the walls take their share, about
           open_cells_per_robot * n_robots cells are still open.
        2. Mark the cells near the entrance as protected. Walls never go there.
        3. Repeat: pick a random block size and position, skip it if it touches the
           protected zone or adds nothing, stamp it, then check that the open ground
           is still one connected piece. If not, undo the stamp.
        4. Stop when the wall target is reached. If the attempt limit runs out first,
           throw the whole map away and start over.
    """
    if not 0 <= obstacle_density < 1:
        raise ValueError("obstacle_density must be in [0, 1)")
    if rng is None:
        # No generator was handed in, so make a fresh one with no fixed seed.
        rng = np.random.default_rng()

    # Step 1: how big the grid must be. With side s, there are s*s cells and a
    # share `obstacle_density` of them are wall, so open cells = (1 - density) * s * s.
    # Solving (1 - density) * s * s = target_open for s gives the line below.
    # ceil rounds up because the side must be a whole number of cells.
    target_open = open_cells_per_robot * n_robots
    side = math.ceil(math.sqrt(target_open / (1 - obstacle_density)))

    # The entrance: (row, column). Middle row, column 0 = the left edge.
    # "//" is division that rounds down.
    entrance = (side // 2, 0)

    # np.indices gives two grids the same size as the map. In `rows` every cell holds
    # its own row number, and in `cols` its own column number.
    rows, cols = np.indices((side, side))

    # protected is a True/False grid, same size as the map. A cell is True when its
    # distance from the entrance is at most ENTRANCE_CLEAR_RADIUS. The distance is
    # |row difference| + |column difference|, which counts steps up/down plus across.
    protected = (np.abs(rows - entrance[0]) + np.abs(cols - entrance[1])) <= ENTRANCE_CLEAR_RADIUS

    # How many wall cells to aim for: the wall share times all cells, rounded.
    target_walls = round(obstacle_density * side * side)

    # Outer loop: keep building maps until one reaches the wall target.
    while True:
        grid = np.zeros((side, side), dtype=np.int8)   # start with all open ground (0)
        walls = 0        # wall cells placed so far
        attempts = 0     # blocks tried so far
        # Safety net so the inner loop cannot run forever if the target can't be reached.
        attempt_limit = 100 * max(target_walls, 1)

        # Inner loop: stamp blocks until there are enough walls or we run out of tries.
        while walls < target_walls and attempts < attempt_limit:
            attempts += 1
            # A random block height and width, each 1 to MAX_BLOCK_SIDE.
            # The +1 is there because integers(low, high) never returns `high` itself.
            h = int(rng.integers(1, MAX_BLOCK_SIDE + 1))
            w = int(rng.integers(1, MAX_BLOCK_SIDE + 1))
            # Random top-left corner (r0, c0), chosen so the whole block stays on the grid.
            # The last allowed start row is side - h, and the +1 is for the same reason as above.
            r0 = int(rng.integers(0, side - h + 1))
            c0 = int(rng.integers(0, side - w + 1))
            # `region` is just an address: rows r0 up to (not including) r0 + h, and
            # columns c0 up to (not including) c0 + w. Nothing is changed yet.
            region = (slice(r0, r0 + h), slice(c0, c0 + w))
            # Rule 1: if any cell of the block is protected, drop this block and try another.
            if protected[region].any():
                continue
            block = grid[region]          # a view into grid: writing into block writes into grid
            newly = block == OPEN         # True where the block would turn open ground into wall
            added = int(newly.sum())      # how many cells this block would really add (True counts as 1)
            # Rule 2: if every cell is already wall, stamping changes nothing. Skip it.
            if added == 0:
                continue
            block[newly] = WALL           # stamp the wall onto the real grid
            # Rule 3: count how many separate connected clumps of open cells there are now.
            # label() returns (labelled picture, number of clumps). The underscore means
            # "ignore the picture, I only want the count".
            _, n_parts = ndimage.label(grid == OPEN, structure=_FOUR_CONNECTED)
            if n_parts != 1:              # would disconnect the open space: reject block
                block[newly] = OPEN       # undo the stamp, using `newly` to know which cells changed
                continue
            walls += added
        if walls >= target_walls:
            break
        # Could not reach the density without disconnecting: reject whole map.
        # (The loop goes around again and builds a fresh one.)

    return TrueMap(grid=grid, entrance=entrance, n_open=int((grid == OPEN).sum()))


def _walking_distances(grid: np.ndarray, source: tuple[int, int]) -> np.ndarray:
    """BFS walking distance from source over open cells; -1 where unreachable.

    Inputs
        grid:   2D array of OPEN / WALL cells.
        source: (row, col) cell to measure from.

    Returns
        A 2D int array the same size as grid. Each cell holds the number of steps
        needed to walk there from source, moving up/down/left/right over open
        cells only. Cells that cannot be reached hold -1.

    Logic
        Breadth-first search (BFS): start at the source, then visit its neighbours,
        then their neighbours, and so on. The first time a cell is reached is by
        the shortest path, so its distance is its parent's distance plus 1.
    """
    h, w = grid.shape
    dist = np.full((h, w), -1, dtype=np.int64)   # -1 = not reached yet
    dist[source] = 0
    queue = deque([source])                       # cells waiting to have their neighbours checked
    while queue:
        r, c = queue.popleft()
        for nr, nc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            # Only step onto cells that are on the grid, open, and not reached before.
            if 0 <= nr < h and 0 <= nc < w and grid[nr, nc] == OPEN and dist[nr, nc] < 0:
                dist[nr, nc] = dist[r, c] + 1
                queue.append((nr, nc))
    return dist


def choose_start_cells(
    true_map: TrueMap,
    n_robots: int,
    rng: np.random.Generator,
    radius: int = START_ZONE_RADIUS,
) -> tuple[list[tuple[int, int]], int]:
    """Place robots on distinct open cells near the entrance (section 3).

    Inputs
        true_map: TrueMap. Used only to find the entrance and the open cells.
        n_robots: int. How many start cells to pick.
        rng:      numpy random generator. Picks which cells in the zone are used.
        radius:   int. Starting size of the zone, in walking steps from the entrance.

    Returns
        (starts, final_radius). `starts` is a list of n_robots distinct (row, col)
        cells. `final_radius` is the zone size actually used, so it can be recorded.

    What it does
        The zone is every open cell within `radius` walking steps of the entrance.
        If it has fewer than N cells it grows one step at a time until it does.
        Then N distinct cells are drawn at random from the zone.

    Logic
        Uses the true map because this is the simulator setting up the trial,
        before any robot exists. Robots are not reading the truth here.
    """
    dist = _walking_distances(true_map.grid, true_map.entrance)
    # Count cells that are reachable (dist >= 0) and close enough (dist <= radius).
    # If there are fewer than robots, widen the zone by one step and count again.
    while ((dist >= 0) & (dist <= radius)).sum() < n_robots:
        radius += 1
    # Flat indices of the zone cells. ravel() stretches the 2D mask into one long list.
    zone = np.flatnonzero(((dist >= 0) & (dist <= radius)).ravel())
    # Pick n_robots different cells from the zone. replace=False means no cell is picked twice.
    chosen = rng.choice(zone, size=n_robots, replace=False)
    width = true_map.shape[1]
    # divmod(x, width) turns a flat index back into (row, col).
    return [tuple(int(v) for v in divmod(int(x), width)) for x in chosen], radius


# ---------------------------------------------------------------------------
# Sensing (section 3)
# ---------------------------------------------------------------------------

def bresenham(r1: int, c1: int) -> list[tuple[int, int]]:
    """Cells on Bresenham's line from (0, 0) to (r1, c1), both ends included.

    Inputs
        r1, c1: int. The end point, as a row and column offset from (0, 0).

    Returns
        A list of (row, col) offsets, starting at (0, 0) and ending at (r1, c1),
        that approximate a straight line between them on a grid.

    What it does
        Decides which grid cells a straight line passes through. The sensor uses
        this to ask "what is in the way between the robot and that cell?".

    Logic
        Classic Bresenham algorithm. `err` tracks how far the true line has drifted
        from the cells chosen so far. Each loop moves one step in the column
        direction, the row direction, or both, to keep the drift small.
    """
    dc, dr = abs(c1), -abs(r1)       # absolute distances (dr is stored negative on purpose, the algorithm needs that)
    sc = 1 if c1 > 0 else -1         # direction of travel across columns
    sr = 1 if r1 > 0 else -1         # direction of travel down rows
    err = dc + dr                    # running error term
    r = c = 0
    cells = [(0, 0)]
    while (r, c) != (r1, c1):
        e2 = 2 * err
        if e2 >= dr:                 # line is far enough off that a column step is needed
            err += dr
            c += sc
        if e2 <= dc:                 # same idea for a row step
            err += dc
            r += sr
        cells.append((r, c))
    return cells


class Sensor:
    """Error-free range sensor with line of sight, cached per cell.

    This is the simulator's model of what a robot can see. It is the one place
    that reads the true grid on behalf of robots. It answers only one question:
    "which cells are visible from this position?" It returns cell numbers, never
    cell contents. The contents are copied into a robot's own map in simulate().

    The map never changes during a trial, so what is visible from a cell is
    worked out once and reused.

    Setup work done once in __init__: list every cell offset within the sensing
    radius, and for each one, the cells lying between the robot and it.
    """

    def __init__(self, true_map: TrueMap, radius: int = SENSING_RADIUS):
        """Prepare the sensor for one map.

        Inputs
            true_map: TrueMap. The map this sensor will look at.
            radius:   int. Sensing radius in cells.

        Builds (and stores on self)
            _padded:  the true grid with a border `radius` cells wide filled with _OUTSIDE,
                      so looking past the edge never goes out of bounds.
            _targets: array of (dr, dc) offsets within the circle of the given radius.
            _mids:    for each target, the offsets of cells strictly between robot and target.
            _corners: for each target, pairs of corner cells to check on diagonal steps.
            _cache:   remembers the answer for each position already asked about.
        """
        self.radius = radius
        self.shape = true_map.shape
        h, w = self.shape
        # A bigger grid, filled with "outside", with the real map pasted into the middle.
        self._padded = np.full((h + 2 * radius, w + 2 * radius), _OUTSIDE, dtype=np.int8)
        self._padded[radius:radius + h, radius:radius + w] = true_map.grid
        self._cache: dict[int, np.ndarray] = {}

        targets, mids, corners = [], [], []
        # Go through every offset in a square of side 2*radius + 1 around the robot.
        for dr in range(-radius, radius + 1):
            for dc in range(-radius, radius + 1):
                # Keep only offsets inside the circle (Pythagoras: dr^2 + dc^2 <= radius^2).
                # This is what limits sensing to the radius.
                if dr * dr + dc * dc > radius * radius:
                    continue
                line = bresenham(dr, dc)          # cells from the robot to this offset
                targets.append((dr, dc))
                mids.append(line[1:-1])           # the cells strictly between (drop both ends)
                pairs = []
                for (ar, ac), (br, bc) in zip(line, line[1:]):
                    # A diagonal step changes both row and column. The two cells beside the
                    # corner are (ar, bc) and (br, ac). If both are blocked, the view is blocked.
                    if ar != br and ac != bc:          # diagonal step: check the corner
                        pairs.append(((ar, bc), (br, ac)))
                corners.append(pairs)
        k = len(targets)
        max_mid = max(1, max(len(m) for m in mids))
        max_cor = max(1, max(len(p) for p in corners))
        # Different targets have different numbers of middle cells, but numpy wants a
        # rectangular array. Short lists are padded with (0, 0), the robot's own cell.
        # That cell is always open, so the padding never blocks anything.
        # Pad with the robot's own cell (0, 0), which is always open and never blocks.
        self._targets = np.array(targets, dtype=np.int64)
        self._mids = np.zeros((k, max_mid, 2), dtype=np.int64)
        self._corners = np.zeros((k, max_cor, 2, 2), dtype=np.int64)
        for i, m in enumerate(mids):
            if m:
                self._mids[i, :len(m)] = m
        for i, p in enumerate(corners):
            if p:
                self._corners[i, :len(p)] = p

    def visible(self, position: tuple[int, int]) -> np.ndarray:
        """Flat indices of every cell visible from position (own cell included).

        Inputs
            position: (row, col) of the robot.

        Returns
            A sorted numpy array of flat cell indices. These are cell NUMBERS, not
            cell contents. Every one is within the sensing radius and has a clear
            line of sight.

        Rules
        - Candidates are all cells within `radius` straight-line distance.
        - A wall or the grid edge on the line of sight blocks everything behind
          it, but the first wall along a line is itself seen.
        - CHOICE: on a diagonal step, the view is blocked when both cells beside
          the corner block.

        Logic
        - The answer is always built from the circle of offsets made in __init__,
          then filtered, so nothing outside the radius can ever be returned.
        - For each candidate, look at the cells between robot and candidate. If any
          is not open, the candidate is hidden.
        """
        h, w = self.shape
        # Position turned into a single cell number, used as the cache key.
        key = position[0] * w + position[1]
        cached = self._cache.get(key)
        if cached is not None:
            return cached                 # already worked out for this cell
        # The padded grid has a border of `radius` cells, so the robot's position in
        # the padded grid is shifted by `radius` in both directions.
        pr, pc = position[0] + self.radius, position[1] + self.radius
        pad = self._padded
        # For every candidate: is any cell strictly between us and it NOT open? (wall or edge)
        mid_block = (pad[pr + self._mids[..., 0], pc + self._mids[..., 1]] != OPEN).any(axis=1)
        # For every diagonal step on the way: are the two cells beside the corner blocked?
        a = pad[pr + self._corners[:, :, 0, 0], pc + self._corners[:, :, 0, 1]] != OPEN
        b = pad[pr + self._corners[:, :, 1, 0], pc + self._corners[:, :, 1, 1]] != OPEN
        # The view is cut only when BOTH corner cells are blocked on some step.
        corner_block = (a & b).any(axis=1)
        # What is at each candidate itself. Used only to throw out cells off the edge.
        target_vals = pad[pr + self._targets[:, 0], pc + self._targets[:, 1]]
        # A candidate is visible if nothing blocks the way, and it is on the real grid.
        # A wall at the candidate itself is still visible: only cells between are checked.
        ok = ~mid_block & ~corner_block & (target_vals != _OUTSIDE)
        # Turn the kept offsets back into real (row, col), then into flat cell numbers.
        rows = position[0] + self._targets[ok, 0]
        cols = position[1] + self._targets[ok, 1]
        flat = np.sort(rows * w + cols)
        self._cache[key] = flat           # remember for next time
        return flat


def sense(true_map: TrueMap, position: tuple[int, int], radius: int = SENSING_RADIUS) -> set[tuple[int, int]]:
    """Convenience wrapper: the set of (row, col) cells visible from position.

    Inputs
        true_map: TrueMap. position: (row, col) of the robot. radius: int.

    Returns
        A set of (row, col) tuples.

    What it does
        Builds a Sensor, asks which cells are visible, and converts the flat cell
        numbers into (row, col) pairs. Handy for tests and quick checks.
        simulate() does NOT use it. simulate() builds one Sensor and reuses it.
    """
    width = true_map.shape[1]
    # divmod(x, width) gives (row, col) from a flat index.
    return {tuple(int(v) for v in divmod(int(x), width)) for x in Sensor(true_map, radius).visible(position)}


# ---------------------------------------------------------------------------
# Frontiers and goal choice (section 4)
# ---------------------------------------------------------------------------

def find_frontiers(own_map: np.ndarray) -> np.ndarray:
    """Boolean mask of frontier cells on one robot's 2D map.

    Inputs
        own_map: 2D array. One robot's own map, with values UNKNOWN / OPEN / WALL.

    Returns
        A True/False array the same size. True marks a frontier cell.

    What it does
        A frontier is a known OPEN cell with at least one UNKNOWN up/down/left/right
        neighbor. Cells outside the grid do not count as unknown.
        In words: a frontier is the edge of what the robot knows, where it could
        walk and discover something new.

    Logic
        Instead of looping over cells, shift the "is unknown" mask one step in each
        direction. If the cell above is unknown, the cell below it gets marked, and
        so on. A cell is a frontier when it is open and at least one shift marked it.
    """
    unknown = own_map == UNKNOWN
    has_unknown_neighbor = np.zeros_like(unknown)
    has_unknown_neighbor[1:, :] |= unknown[:-1, :]   # the cell above is unknown
    has_unknown_neighbor[:-1, :] |= unknown[1:, :]   # the cell below is unknown
    has_unknown_neighbor[:, 1:] |= unknown[:, :-1]   # the cell to the left is unknown
    has_unknown_neighbor[:, :-1] |= unknown[:, 1:]   # the cell to the right is unknown
    return (own_map == OPEN) & has_unknown_neighbor


def is_frontier(own_map_flat: np.ndarray, cell: int, shape: tuple[int, int]) -> bool:
    """Whether one flat cell is a frontier on a flat robot map.

    Inputs
        own_map_flat: 1D array. One robot's map stretched into a single list.
        cell:         int. Flat index of the cell to test.
        shape:        (rows, cols) of the grid.

    Returns
        True if the cell is OPEN and has an UNKNOWN neighbour above, below, left or right.

    What it does
        Same rule as find_frontiers but for one cell. It is quicker when only one
        answer is needed. The r > 0 style checks stop it from looking off the grid.
    """
    if own_map_flat[cell] != OPEN:
        return False
    h, w = shape
    r, c = divmod(cell, w)
    return (
        (r > 0 and own_map_flat[cell - w] == UNKNOWN)        # cell above
        or (r < h - 1 and own_map_flat[cell + w] == UNKNOWN)  # cell below
        or (c > 0 and own_map_flat[cell - 1] == UNKNOWN)      # cell to the left
        or (c < w - 1 and own_map_flat[cell + 1] == UNKNOWN)  # cell to the right
    )


def choose_goal(
    own_map_flat: np.ndarray,
    position: int,
    shape: tuple[int, int],
    rng: np.random.Generator,
) -> tuple[int | None, list[int]]:
    """Pick the nearest reachable frontier on the robot's own map.

    Inputs
        own_map_flat: 1D array. The robot's own map (never the true map).
        position:     int. Flat index of where the robot is now.
        shape:        (rows, cols) of the grid.
        rng:          this robot's own random generator, used only to break ties.

    Returns
        (goal, path). `goal` is the flat index of the chosen frontier, or None if
        no frontier can be reached. `path` is the list of flat cells to step
        through, ending at the goal. Empty if there is no goal.

    Rules
    - BFS from the robot's position over known OPEN cells only.
    - Ties between equally near frontiers are broken with the robot's own rng
      (only drawn from when there is a tie).
    - Ties between equal-length paths: fixed neighbor order up, down, left,
      right; the first cell to reach a square is its parent.
    - No coordination with other robots; several may pick the same frontier.

    Logic
        Search outward from the robot one ring at a time. Ring 0 is the robot's own
        cell, ring 1 its neighbours, ring 2 theirs, and so on. The first ring that
        contains a frontier holds the nearest frontiers. Each cell remembers which
        cell it was reached from (its parent), so the path is rebuilt by walking
        back from the goal to the robot.
    """
    h, w = shape
    # bytes give very fast lookups: open_b[cell] is nonzero if the cell is known open.
    open_b = (own_map_flat == OPEN).tobytes()
    frontier_b = find_frontiers(own_map_flat.reshape(shape)).ravel().tobytes()
    parent = {position: -1}       # cell -> the cell we came from. Also doubles as the "visited" list
    level = [position]            # the current ring of cells being explored
    found: list[int] = []
    while level:
        # Any frontier in this ring? If so, these are the nearest ones, so stop searching.
        found = [x for x in level if frontier_b[x]]
        if found:
            break
        nxt = []                  # the next ring
        for x in level:
            r, c = divmod(x, w)
            # Neighbours are tried in the fixed order up, down, left, right.
            # A neighbour is added only if it is on the grid, known open, and not visited.
            if r > 0:
                y = x - w         # cell above
                if open_b[y] and y not in parent:
                    parent[y] = x
                    nxt.append(y)
            if r < h - 1:
                y = x + w         # cell below
                if open_b[y] and y not in parent:
                    parent[y] = x
                    nxt.append(y)
            if c > 0:
                y = x - 1         # cell to the left
                if open_b[y] and y not in parent:
                    parent[y] = x
                    nxt.append(y)
            if c < w - 1:
                y = x + 1         # cell to the right
                if open_b[y] and y not in parent:
                    parent[y] = x
                    nxt.append(y)
        level = nxt
    if not found:
        return None, []           # nothing reachable is a frontier
    # One nearest frontier: take it. Several: pick one at random with this robot's own rng.
    goal = found[0] if len(found) == 1 else found[int(rng.integers(len(found)))]
    # Walk back from the goal to the robot using the parent links, then reverse.
    path = []
    x = goal
    while x != position:
        path.append(x)
        x = parent[x]
    path.reverse()
    return goal, path


# ---------------------------------------------------------------------------
# Communication (section 5)
# ---------------------------------------------------------------------------

def compute_links(positions: np.ndarray | Sequence[tuple[int, int]], r_c: float) -> np.ndarray:
    """N x N boolean adjacency matrix of direct links.

    Inputs
        positions: N robot positions, each (row, col).
        r_c:       float. Communication range in cells. May be 0 or infinity.

    Returns
        An N x N True/False matrix. Entry [i, j] is True when robots i and j can
        talk directly. It is symmetric, and the diagonal is False.

    Rules
    - Robots i != j are linked when straight-line distance < r_c (strictly).
    - r_c = 0: no links at all, even for robots in the same cell.
    - r_c = inf: every pair linked.
    - Walls do not block links.

    Logic
        Compare squared distances to the squared range, which avoids square roots.
    """
    p = np.asarray(positions, dtype=float).reshape(-1, 2)
    n = len(p)
    if r_c <= 0:
        return np.zeros((n, n), dtype=bool)
    # p[:, None, :] - p[None, :, :] makes every pairwise difference at once (an N x N x 2 array).
    # Squaring and summing the last axis gives each pair's squared distance.
    d2 = ((p[:, None, :] - p[None, :, :]) ** 2).sum(axis=-1)
    adj = d2 < r_c ** 2
    np.fill_diagonal(adj, False)   # a robot is not linked to itself
    return adj


def compute_groups(adjacency: np.ndarray) -> list[np.ndarray]:
    """Connected groups (direct links or chains of links).

    Inputs
        adjacency: N x N True/False link matrix from compute_links.

    Returns
        A list of arrays. Each array holds the robot numbers of one group.

    What it does
        Every robot is in exactly one group; an isolated robot is a group of one.
        If A talks to B and B talks to C, then A, B and C are one group even
        though A and C are not linked directly.
    """
    n_groups, labels = connected_components(csr_matrix(adjacency), directed=False)
    return [np.flatnonzero(labels == k) for k in range(n_groups)]


def merge_maps(maps: np.ndarray | Sequence[np.ndarray]) -> np.ndarray:
    """Combine the maps of one group into a single map.

    Inputs
        maps: the robots' maps for one group, stacked as rows (one row per robot).

    Returns
        One merged map holding everything any robot in the group knows.

    Rules
    - A known cell replaces an UNKNOWN cell.
    - Two maps disagreeing about a known cell raises MapDisagreementError.
    - The result does not depend on the order of `maps`, and merging a map
      with itself changes nothing.

    Logic
        UNKNOWN is -1, which is smaller than OPEN (0) and WALL (1). So taking the
        maximum cell by cell keeps any known value over an unknown one. To catch
        disagreements, compute the minimum of the KNOWN values (unknown replaced by
        a big number first). If a cell has known values and min differs from max,
        two robots disagree.
    """
    stack = np.asarray(maps)
    if stack.shape[0] == 1:
        return stack[0].copy()
    hi = stack.max(axis=0)
    # Replace UNKNOWN by 2 (bigger than any real value) so it is ignored by the minimum.
    lo = np.where(stack == UNKNOWN, WALL + 1, stack).min(axis=0)
    # lo <= WALL means at least one robot knows this cell. lo != hi means another
    # robot holds a different value for it.
    if ((lo <= WALL) & (lo != hi)).any():
        raise MapDisagreementError("robots disagree about a known cell")
    return hi


def merge_timestamps(u: np.ndarray, group: Sequence[int]) -> None:
    """Share teammate timestamps within one group (in place).

    Inputs
        u:     N x N int array. u[i, j] is the newest timestamp from robot j that
               robot i holds, i.e. the last step at which i knows j's state.
        group: the robot numbers in one connected group.

    Returns
        Nothing. It changes `u` directly.

    What it does
        u[i, j] is the newest timestamp from robot j that robot i holds. Every
        robot's own entry u[i, i] must already be set to the current step. After
        the merge every member holds the newest u[., j] known to anyone in the
        group, so same-group robots are current with each other and relayed
        updates keep their original timestamp.

    Logic
        For each column j, take the maximum over the group's rows, and give that
        row to every member.
    """
    g = np.asarray(group)
    u[g] = u[g].max(axis=0)


def algebraic_connectivity(adjacency: np.ndarray) -> float:
    """lambda_2: second-smallest eigenvalue of the Laplacian L = D - A.

    Inputs
        adjacency: N x N True/False link matrix.

    Returns
        A float. It is 0 when the network is split into separate groups and grows
        as the network becomes better connected. It is NaN for a single robot.

    Logic
        A is the adjacency matrix and D is a diagonal matrix of each robot's number
        of links. L = D - A. eigvalsh returns the eigenvalues in increasing order,
        so index [1] is the second smallest.
    """
    n = len(adjacency)
    if n < 2:
        return float("nan")
    a = adjacency.astype(float)
    laplacian = np.diag(a.sum(axis=1)) - a
    return float(np.linalg.eigvalsh(laplacian)[1])


# ---------------------------------------------------------------------------
# Wasted effort (section 7)
# ---------------------------------------------------------------------------

def count_discoveries(
    newly_seen_open: Sequence[np.ndarray],
    first_seen: np.ndarray,
    t: int,
) -> DiscoveryCounts:
    """Count repeated discoveries and same-step duplicates for one step.

    Inputs
        newly_seen_open: one array per robot. Each holds the flat indices of OPEN
                         cells that robot newly saw this step.
        first_seen:      flat int array over all cells. The step each cell was first
                         seen by anyone on the team, or -1 if nobody has yet.
                         This function updates it in place.
        t:               int. The current step.

    Returns
        A DiscoveryCounts with: repeated (adds to W), same_step_duplicates,
        new_team_cells, and repeated_cells.

    Must run after sensing and BEFORE any sharing.

    newly_seen_open[i] holds the flat indices of OPEN cells robot i observed
    with its own sensor this step that were UNKNOWN on its own map just before
    sensing.

    - Repeated discovery (adds 1 to W): such a cell that some robot already
      observed on an earlier step (0 <= first_seen < t). Each robot-cell pair
      counts once, because the cell is known to that robot from then on.
    - Same-step duplicates (kept out of W): for each cell first observed by
      the team at step t, (number of robots newly observing it) - 1.

    Updates first_seen in place for cells the team saw for the first time.

    Logic
        Put all robots' new cells in one list. A cell with an earlier first_seen
        value is a repeat. A cell with first_seen -1 is new to the team. If several
        robots see the same new cell on the same step, one counts as new and the
        rest are same-step duplicates.
    """
    if len(newly_seen_open) == 0:
        return DiscoveryCounts(0, 0, 0, np.empty(0, dtype=np.int64))
    cells = np.concatenate(newly_seen_open)      # every robot's new cells in one long list
    if cells.size == 0:
        return DiscoveryCounts(0, 0, 0, np.empty(0, dtype=np.int64))
    seen_before = first_seen[cells]              # for each cell: when the team first saw it (-1 if never)
    # Seen by the team on an EARLIER step (not this one): a repeated discovery.
    repeated_mask = (seen_before >= 0) & (seen_before < t)
    brand_new = cells[seen_before < 0]           # cells nobody on the team had seen before
    # unique_new: each brand-new cell once. counts: how many robots saw it this step.
    unique_new, counts = np.unique(brand_new, return_counts=True)
    first_seen[unique_new] = t                   # record the step they were first seen
    return DiscoveryCounts(
        repeated=int(repeated_mask.sum()),
        same_step_duplicates=int((counts - 1).sum()),   # one sighting is the real discovery, the rest are duplicates
        new_team_cells=int(unique_new.size),
        repeated_cells=cells[repeated_mask],
    )


# ---------------------------------------------------------------------------
# Seeds (section 10)
# ---------------------------------------------------------------------------

def trial_seeds(master_seed: int, n_robots: int, trial_index: int):
    """Separate seed streams for one (N, trial) pair.

    Inputs
        master_seed: int. The one seed that fixes the whole experiment.
        n_robots:    int. Team size.
        trial_index: int. Which trial this is (0, 1, 2, ...).

    Returns
        (map_seed, start_seed, [robot_seed, ...]): one seed for the map, one for the
        start cells, and one per robot for tie-breaking.

    The streams depend only on the master seed, N and the trial index, never
    on r_c or the replanning rule, so trial k uses the same map, start cells
    and tie-breaking at every radius (paired comparisons, section 1).
    Returns (map_seed, start_seed, [robot_seed, ...]).

    Logic
        A SeedSequence turns (master seed, N, trial) into a family of independent
        seeds. spawn(3) splits it into map, start and robots. The robots part is
        split again into one seed per robot.
    """
    root = np.random.SeedSequence(master_seed, spawn_key=(n_robots, trial_index))
    map_seq, start_seq, robots_seq = root.spawn(3)
    return map_seq, start_seq, robots_seq.spawn(n_robots)


def make_trial_inputs(
    master_seed: int,
    n_robots: int,
    trial_index: int,
    obstacle_density: float = OBSTACLE_DENSITY,
    open_cells_per_robot: int = OPEN_CELLS_PER_ROBOT,
):
    """Map, start cells, per-robot seeds and start-zone radius for one trial.

    Inputs
        master_seed, n_robots, trial_index: as in trial_seeds.
        obstacle_density:     float. Wall share for the map.
        open_cells_per_robot: int. Open-cell target per robot.

    Returns
        (true_map, starts, robot_seeds, zone_radius).

    What it does
        Builds everything a trial needs before any robot moves. The communication
        range r_c is not an input here, so the same trial number gives the same
        map and start cells at every range.
    """
    map_seq, start_seq, robot_seqs = trial_seeds(master_seed, n_robots, trial_index)
    true_map = generate_map(n_robots, obstacle_density, np.random.default_rng(map_seq), open_cells_per_robot)
    starts, zone_radius = choose_start_cells(true_map, n_robots, np.random.default_rng(start_seq))
    return true_map, starts, robot_seqs, zone_radius


# ---------------------------------------------------------------------------
# One trial
# ---------------------------------------------------------------------------

def simulate(
    true_map: TrueMap,
    starts: Sequence[tuple[int, int]],
    robot_seeds: Sequence,
    r_c: float,
    replan: str = "immediate",
    sensing_radius: int = SENSING_RADIUS,
    step_cap_factor: int = STEP_CAP_FACTOR,
    record: bool = False,
    watch: int = 0,
    on_step: Callable[..., None] | None = None,
    on_frame: Callable[..., None] | None = None,
) -> TrialResult:
    """Run one exploration trial.

    Inputs
        true_map:        TrueMap. The world.
        starts:          list of N distinct (row, col) start cells.
        robot_seeds:     list of N seeds, one random generator per robot.
        r_c:             float. Communication range in cells.
        replan:          "immediate" or "on_arrival" (see below).
        sensing_radius:  int. How far robots see.
        step_cap_factor: the run stops at step_cap_factor * F at the latest.
        record:          bool. Keep extra history for animation.
        watch:           int. Which robot's own map to record when record=True.
        on_step, on_frame: optional callbacks, used by tests and the dashboard.

    Returns
        A TrialResult with the per-step measurements and the trial totals.

    replan: "immediate" (main plan: pick a new goal as soon as the current one
            stops being a frontier) or "on_arrival" (check run: only after
            arriving).
    record: keep positions, links, goals and repeated discoveries at each
            step, plus the own map of robot `watch`, for animation.
    on_step: optional callback on_step(t, maps, u, adjacency) called after the
            sharing phase each step; used by the tests.
    on_frame: optional observer called with the true map, robot positions, links,
              discovery records and current metrics after each step. Treat the
              arrays passed to the observer as read-only.

    Logic
        Each step t runs the same eight stages in order:
            (1) move  (2) sense  (3) count discoveries  (4) links and groups
            (5) share maps  (6) record numbers  (7) stop check  (8) choose goals
        The only stage that touches the true map on a robot's behalf is (2), and
        it goes through the Sensor.
    """
    if replan not in REPLAN_RULES:
        raise ValueError(f"replan must be one of {REPLAN_RULES}")
    n = len(starts)
    if len(set(map(tuple, starts))) != n:
        raise ValueError("start cells must be distinct")
    h, w = true_map.shape
    shape = (h, w)
    truth = true_map.grid.ravel()      # the true map as one flat list, for fast indexing
    f_open = true_map.n_open
    sensor = Sensor(true_map, sensing_radius)

    # --- Setup ---------------------------------------------------------------
    # One row per robot, one column per cell. Everything starts UNKNOWN.
    maps = np.full((n, h * w), UNKNOWN, dtype=np.int8)     # each robot's own map
    positions = [r * w + c for r, c in starts]             # flat cell number for each robot
    rngs = [np.random.default_rng(s) for s in robot_seeds] # one random generator per robot
    goals: list[int | None] = [None] * n                   # each robot's current goal cell
    paths: list[deque] = [deque() for _ in range(n)]       # cells each robot still has to walk through
    u = np.zeros((n, n), dtype=np.int64)                   # timestamps, all start at 0
    diag = np.arange(n)
    first_seen = np.full(h * w, -1, dtype=np.int64)        # team record

    # Running totals and per-step lists.
    steps = {k: [] for k in STEP_COLUMNS}
    covered = 0       # open cells the team has seen so far
    wasted = 0        # W: repeated discoveries so far
    duplicates = 0    # same-step duplicates so far
    movement = 0      # total number of single-cell moves made
    prev_adj = None   # link matrix of the previous step, to spot new meetings
    meetings: list[tuple[int, int, int]] = []
    first_step_at: dict[int, int | None] = {m: None for m in MILESTONES}
    wasted_at_90 = None
    cap = step_cap_factor * f_open    # the last step allowed
    history = None
    if record:
        history = {"positions": [], "links": [], "goals": [], "repeated": [], "maps": []}

    t = 0
    while True:
        # (1) Move: all robots at once, one cell along their planned path.
        # No move at t = 0. Robots sense first from their start cells.
        moving = 0
        if t > 0:
            for i in range(n):
                if paths[i]:
                    positions[i] = paths[i].popleft()
                    moving += 1
            movement += moving

        # (2) Sense: every robot adds what it sees to its own map.
        newly_open = []
        for i in range(n):
            # vis = flat numbers of the cells this robot can see from where it stands.
            vis = sensor.visible(divmod(positions[i], w))
            # Of those, keep the ones this robot does not know yet.
            new = vis[maps[i, vis] == UNKNOWN]
            # Copy the true value into the robot's own map, only at those cells.
            maps[i, new] = truth[new]
            # Remember the open ones among them, for the wasted-effort count.
            newly_open.append(new[truth[new] == OPEN])
            # Walls count as observed in the team record but not toward W.
            new_walls = new[(truth[new] == WALL) & (first_seen[new] < 0)]
            first_seen[new_walls] = t

        # (3) Count new and repeated discoveries BEFORE sharing.
        # The lists of newly seen cells were made in stage (2), before any maps are merged in stage (5).
        found = count_discoveries(newly_open, first_seen, t)
        covered += found.new_team_cells
        wasted += found.repeated
        duplicates += found.same_step_duplicates

        # (4) Links and groups. A link absent on the previous step is a meeting
        #     (links already present at t = 0 do not count).
        pos_rc = np.array([divmod(p, w) for p in positions])   # positions as (row, col) pairs
        adj = compute_links(pos_rc, r_c)
        groups = compute_groups(adj)
        new_meetings = 0
        if prev_adj is not None:
            # Pairs linked now but not last step. triu(k=1) keeps each pair once (i < j).
            formed = np.argwhere(np.triu(adj & ~prev_adj, k=1))
            new_meetings = len(formed)
            meetings.extend((t, int(i), int(j)) for i, j in formed)
        prev_adj = adj

        # (5) Share maps and timestamps within each group.
        u[diag, diag] = t     # every robot knows its own state as of now
        for g in groups:
            if len(g) > 1:
                maps[g] = merge_maps(maps[g])
                merge_timestamps(u, g)
        if on_step is not None:
            on_step(t, maps, u, adj)

        # (6) Update information ages and record this step.
        steps["t"].append(t)
        steps["coverage"].append(covered / f_open)
        steps["wasted_effort"].append(wasted)
        steps["same_step_duplicates"].append(duplicates)
        steps["new_team_cells"].append(found.new_team_cells)
        steps["mean_degree"].append(float(adj.sum()) / n)          # average number of links per robot
        steps["lambda_2"].append(algebraic_connectivity(adj))
        steps["connected"].append(len(groups) == 1 if n > 1 else float("nan"))   # one group = whole team connected
        steps["n_groups"].append(len(groups))
        steps["mean_information_age"].append(
            # (t - u) is how old each robot's knowledge of each teammate is.
            # The diagonal is 0, so dividing by n*(n-1) averages over the pairs i != j.
            float((t - u).sum()) / (n * (n - 1)) if n > 1 else float("nan")
        )
        steps["new_meetings"].append(new_meetings)
        steps["moving_robots"].append(moving)
        if on_frame is not None:
            on_frame(true_map, pos_rc, adj, first_seen, found.repeated_cells,
                     {key: values[-1] for key, values in steps.items()})
        # Record the first step at which each coverage milestone is reached.
        # covered * 100 >= m * f_open is "covered / f_open >= m / 100" without division.
        for m in MILESTONES:
            if first_step_at[m] is None and covered * 100 >= m * f_open:
                first_step_at[m] = t
                if m == 90:
                    wasted_at_90 = wasted
        if record:
            history["positions"].append(pos_rc.copy())
            history["links"].append(np.argwhere(np.triu(adj, k=1)))
            history["goals"].append([None if g is None else divmod(g, w) for g in goals])
            history["repeated"].append(found.repeated_cells.copy())
            history["maps"].append(maps[watch].copy())

        # (7) Stop check, using the simulator's own record only.
        # Robots never decide to stop. The simulator stops the run from its own count.
        if covered == f_open:
            stop_reason = "full_coverage"
            break
        if t >= cap:
            stop_reason = "step_cap"
            break

        # (8) Choose new goals where needed.
        for i in range(n):
            g = goals[i]
            # A new goal is needed if the robot has none yet, or has arrived at its goal.
            need = g is None or positions[i] == g
            # Under "immediate" replanning, also pick a new goal as soon as the
            # current one is no longer a frontier (someone has uncovered around it).
            if not need and replan == "immediate":
                need = not is_frontier(maps[i], g, shape)
            if need:
                # Only this robot's own map goes in. It never sees the true map.
                goals[i], path = choose_goal(maps[i], positions[i], shape, rngs[i])
                paths[i] = deque(path)
        t += 1

    if record:
        history["true_map"] = true_map
        history["starts"] = list(starts)
        history["sensing_radius"] = sensing_radius
        history["watch"] = watch

    return TrialResult(
        n_robots=n,
        r_c=r_c,
        n_open=f_open,
        stop_reason=stop_reason,
        final_step=t,
        steps=steps,
        first_step_at=first_step_at,
        wasted_effort=wasted,
        same_step_duplicates=duplicates,
        wasted_effort_at_90=wasted_at_90,
        total_movement=movement,
        meetings=meetings,
        first_seen=first_seen,
        history=history,
    )


# ---------------------------------------------------------------------------
# Per-trial summary and the worker entry point used by experiment.py
# ---------------------------------------------------------------------------

def summarize(result: TrialResult) -> dict:
    """One row of per-trial results (section 7). N = 1 network measures are NaN.

    Inputs
        result: a TrialResult from simulate().

    Returns
        A dict of single numbers describing the whole trial: F, stop reason, number
        of steps, final coverage, W and W per open cell, the 90/99/100% times, and
        the network measures averaged over the run (mean degree, lambda_2,
        connected fraction, information age, meeting counts).

    Logic
        Mostly averages of the per-step lists. With one robot there is no network,
        so the network measures are NaN (not a number) instead of 0.
    """
    n = result.n_robots
    s = result.steps
    f_open = result.n_open
    nan = float("nan")
    row = {
        "F": f_open,
        "stop_reason": result.stop_reason,
        "steps": result.final_step,
        "final_coverage": s["coverage"][-1],
        "W": result.wasted_effort,
        "W_per_F": result.wasted_effort / f_open,     # wasted effort scaled by map size, so runs of different size compare
        "W90_per_F": nan if result.wasted_effort_at_90 is None else result.wasted_effort_at_90 / f_open,
        "same_step_duplicates": result.same_step_duplicates,
        "total_movement": result.total_movement,
    }
    for m in MILESTONES:
        v = result.first_step_at[m]
        row[f"t{m}"] = nan if v is None else v
    if n > 1:
        pairs = n * (n - 1) / 2      # number of distinct robot pairs
        lam = np.array(s["lambda_2"], dtype=float)
        # by_pair: for each robot pair, the steps at which they met.
        by_pair: dict[tuple[int, int], list[int]] = {}
        for t, i, j in result.meetings:
            by_pair.setdefault((i, j), []).append(t)
        # Gaps between consecutive meetings of the same pair.
        gaps = [b - a for times in by_pair.values() for a, b in zip(times, times[1:])]
        row.update(
            mean_degree=float(np.mean(s["mean_degree"])),
            lambda_2=float(lam.mean()),
            lambda_2_over_N=float(lam.mean()) / n,
            connected_fraction=float(np.mean(s["connected"])),
            information_age=float(np.mean(s["mean_information_age"])),
            meetings=len(result.meetings),
            meetings_per_pair_per_100=len(result.meetings) / pairs / max(result.final_step, 1) * 100,
            mean_time_between_meetings=float(np.mean(gaps)) if gaps else nan,
            # Share of pairs that met fewer than twice (so they have no gap to measure).
            share_pairs_under_2_meetings=sum(1 for i in range(n) for j in range(i + 1, n)
                                             if len(by_pair.get((i, j), [])) < 2) / pairs,
        )
    else:
        row.update(mean_degree=0.0, lambda_2=nan, lambda_2_over_N=nan, connected_fraction=nan,
                   information_age=nan, meetings=nan, meetings_per_pair_per_100=nan,
                   mean_time_between_meetings=nan, share_pairs_under_2_meetings=nan)
    return row


def run_trial(
    n_robots: int,
    r_c: float,
    trial_index: int,
    master_seed: int,
    obstacle_density: float = OBSTACLE_DENSITY,
    open_cells_per_robot: int = OPEN_CELLS_PER_ROBOT,
    replan: str = "immediate",
    sensing_radius: int = SENSING_RADIUS,
    step_cap_factor: int = STEP_CAP_FACTOR,
    return_map: bool = False,
    on_frame: Callable[..., None] | None = None,
) -> dict:
    """Run one trial from seeds and return plain, picklable results.

    Inputs
        n_robots, r_c, trial_index, master_seed: which trial to run.
        obstacle_density, open_cells_per_robot:   map settings.
        replan, sensing_radius, step_cap_factor:  robot and stopping settings.
        return_map: bool. Also return the grid, entrance and starts.
        on_frame:   optional observer passed through to simulate().

    Returns
        A dict with "summary" (one row of results plus the trial's settings),
        "steps" (the per-step lists), and optionally "map".

    What it does
        The one function experiment.py calls for each trial. It builds the
        inputs from the seeds, runs simulate(), and packages the results as plain
        Python values so they can be sent between processes and saved to files.
    """
    true_map, starts, robot_seeds, zone_radius = make_trial_inputs(
        master_seed, n_robots, trial_index, obstacle_density, open_cells_per_robot
    )
    result = simulate(true_map, starts, robot_seeds, r_c, replan, sensing_radius,
                      step_cap_factor, on_frame=on_frame)
    summary = {
        "N": n_robots,
        "r_c": r_c,
        "trial": trial_index,
        "replan": replan,
        "obstacle_density": obstacle_density,
        "grid_rows": true_map.shape[0],
        "grid_cols": true_map.shape[1],
        "start_zone_radius": zone_radius,
        "start_cells": ";".join(f"{r},{c}" for r, c in starts),
        **summarize(result),      # the ** copies every entry of the summary row into this dict
    }
    out = {"summary": summary, "steps": result.steps}
    if return_map:
        out["map"] = {"grid": true_map.grid, "entrance": true_map.entrance, "starts": starts}
    return out
