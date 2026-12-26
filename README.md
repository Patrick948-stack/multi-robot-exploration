<p align="center">
  <img src="img/mars-rover-mission-at-sunset.png" alt="A team of rovers exploring a Martian landscape at sunset" width="800">
</p>

<p align="center"><sub><i>Illustration generated with AI.</i></sub></p>

# Multi-Robot Exploration: Communication and Wasted Effort

**In one sentence:** when a team of robots maps an unknown place but can only talk at short range, how does the changing pattern of who can talk to whom determine how much work gets done twice?

This is undergraduate research at Lehigh University, supervised by Prof. Hsuan-Wei Lee. All of the work is done in grid simulations; there is no hardware involved.

| If you want to... | Go to |
| --- | --- |
| Understand the idea | [The setup](#the-setup) and [The question](#the-question) |
| See how far along the project is | [Where things stand](#where-things-stand) |
| Check the method | [How the simulation works](#how-the-simulation-works), [What is measured](#what-is-measured) and [Scope and limits](#scope-and-limits) |
| Run it yourself | [Setup](#setup), then the [dashboard](#experiment-dashboard-fieldwork) or the [command line](#running-it-from-the-command-line) |

**About the images.** Pictures captioned "Illustration generated with AI" are there to build intuition. Figures captioned "Drawn by the project's code" are computed with the simulator's own functions. Neither kind is an experimental result.

## The setup

Imagine a team of robots sent into a building, a cave, the surface of a new planet, or any other unexplored terrain with no map. Each robot explores on its own and can share what it has learned only with teammates close enough to communicate with.

<p align="center">
  <img src="img/01_rover_team_concept.png" alt="Three rovers near a cave entrance joined by glowing communication links, with a fourth rover far away on its own" width="800">
</p>

<p align="center"><sub><i>Three nearby robots exchange what they know. The fourth, in the distance, keeps exploring without the team's latest map. Illustration generated with AI.</i></sub></p>

The goal is to map the terrain as efficiently as possible, but limited communication gets in the way: a robot that is out of range of its teammates can end up mapping ground that another robot has already explored, without knowing it. This project studies that duplicated work.

The same problem could come up wherever a team has to explore without reliable long-range communication:

<p align="center">
  <img src="img/04_applications_panel.png" alt="Three example settings: disaster response in a ruined building, cave exploration, and planetary exploration" width="700">
</p>

<p align="center"><sub><i>Settings that motivate the question. The simulator uses a simplified grid world and does not model any of these places. Illustration generated with AI.</i></sub></p>

## The question

> **How does the communication network's connectivity over time determine how much exploration effort is wasted?**

The question has three parts, taken one at a time below: what *wasted effort* is, what *connectivity* is, and why *over time* matters.

### Wasted effort: exploring what a teammate already explored

A robot can only learn what its teammates have found by communicating with them. If it hasn't heard from a teammate, it may map an area that teammate already covered.

<p align="center">
  <img src="img/futuristic-robot-coverage-map.png" alt="Two groups of robots on a grid with walls. On the left, three robots are linked by communication lines. On the right, two unlinked robots have overlapping sensing areas, with the overlap highlighted in orange" width="800">
</p>

<p align="center"><sub><i>Left: linked robots share maps, so they know what has already been explored. Right: robots out of range cannot share, so both explore the same area (orange). That is wasted effort. Illustration generated with AI.</i></sub></p>

### Connectivity: the team as a network

At any moment, the team's communication can be drawn as a network. Each robot is a node (a point), and two robots are linked when they are within communication range.

A standard measure of how well connected such a network is, the **algebraic connectivity (λ₂, "lambda two")** [1], is a single number calculated from the pattern of links. It is zero when the team is split into groups that cannot reach each other, and it grows as the robots become more strongly linked.

<p align="center">
  <img src="img/explain-lambda2.png" alt="Four networks of four robots. Split into two pairs: lambda two is 0. Chain: 0.59. Ring: 2. Fully linked: 4" width="850">
</p>

<p align="center"><sub><i>The same four robots, linked in four ways. More links that hold the team together mean a higher λ₂. Drawn by the project's code.</i></sub></p>

### Over time: why one snapshot is not enough

λ₂ describes the network at a single instant. As robots move, links form and break, so what a robot knows depends on the whole history of contacts, not just on who is in range right now.

Here is a made-up example with two robots. In both cases they are linked for exactly 10 of 100 steps, so the average λ₂ is identical. What differs is *when* those 10 steps happen.

<p align="center">
  <img src="img/explain-snapshot-vs-history.png" alt="Two contact schedules, each linked for 10 of 100 steps with average lambda two of 0.2. One long contact gives an average information age of 20.2 steps. Ten short contacts give 4.2 steps" width="850">
</p>

<p align="center"><sub><i>Blue bars mark the steps when the two robots are linked. <b>Information age</b> is how many steps ago a robot last had an update from its teammate: it climbs while they are apart and drops to zero when they link. Drawn by the project's code from invented contact times.</i></sub></p>

One long contact leaves the robots with information that is about five times older, on average, than ten short ones (20.2 steps against 4.2). Average λ₂ cannot see that difference.

### The hypothesis

We expect temporal measures to explain wasted effort better than snapshot measures.

| | Snapshot measures | Temporal measures |
| --- | --- | --- |
| **What they ask** | How well linked is the team right now? | How has information reached each robot so far? |
| **Examples** | λ₂, average number of links | Information age, how often robots meet |
| **What they miss** | The order and timing of contacts | The detailed shape of the network at any one moment |


## Where things stand

- **Done:** the simulator, the sweep runner, the analysis scripts, the run animator, and **Fieldwork**, a local dashboard for running and inspecting experiments. All 38 automated tests pass, including both sanity checks below.
- **In progress:** reviewing the code to make sure it matches the simulation plan and the goals of the experiment, before any results are collected.
- **Next:** once the review is done, run the small `core` sweep (team sizes 1, 2 and 4 at the two communication extremes), then the `pilot` sweep (the full design at 20 trials per setting), and review the pilot with Prof. Lee before committing to the full 100-trial `main` sweep.

No results have been reported yet. Numbers in the example figures and screenshots below come from single runs or short test runs, and are not findings. Every design decision, and the reasoning behind it, is in the full plan: [`docs/simulation-plan.md`](docs/simulation-plan.md).

## How the simulation works

Each trial is a single exploration run on a single map. This section follows a trial from the inside out: the world, one robot, the team, and then one full step.

### The world

<p align="center">
  <img src="img/03_simulation_setup_panel.png" alt="A grid world with wall blocks and three robots, each with a colored sensing area, beside a list: unknown terrain, multiple robots, limited-range communication, and maps shared only with nearby robots" width="750">
</p>

<p align="center"><sub><i>The ingredients of a trial. The robots are spread out here so they are easy to see; in the simulator they all start near one entrance. Illustration generated with AI.</i></sub></p>

- **The grid** is made of cells, each either open or a wall. Walls are random rectangular blocks covering about 20% of the grid, and any block that would cut off part of the open space is rejected and redrawn. Each trial index gets its own newly generated map.
- **The size** is set so there are about 300 open cells per robot, which keeps the area each robot is responsible for roughly constant as the team grows.
- **Time** advances in discrete steps. On each step, every robot either moves one cell (up, down, left or right) or stays where it is.

### One robot: sense, then head for the nearest frontier

Each robot keeps **its own map**, where every cell is known to be open, known to be a wall, or still unknown. It repeats two actions.

1. **Sense.** The robot observes every cell within 5 cells of it that is in its line of sight, which is traced with Bresenham's line algorithm (a standard method for drawing straight lines on a grid) [2]. Walls block the view.
2. **Decide.** It heads for the nearest **frontier**: a known open cell next to an unknown one, or in plain words, the closest edge of what it knows [3]. "Nearest" means fewest steps, found by breadth-first search (checking cells in order of walking distance) over the cells it knows are open.

<p align="center">
  <img src="img/explain-sense-and-frontier.png" alt="Left: a robot's sensing circle with visible open cells in blue and walls hiding what is behind them. Right: the same robot's own map with frontier cells in green and a path to the nearest one" width="850">
</p>

<p align="center"><sub><i>One robot at step 10 of a real trial. Left: the true map, faded wherever the robot cannot currently see. Right: everything it has learned so far, with the edge of its knowledge in green. Drawn by the project's code.</i></sub></p>

Decisions are deliberately simple. Robots do not coordinate, so several may choose the same frontier, and a robot picks a new goal as soon as its current one stops being a frontier. This keeps the experiment clean: duplicated work should depend on what the robots *know*, not on a clever strategy for spreading them out. Robots also know their exact positions, sense without error, and do not collide, so differences between ranges come from communication rather than noise.

### The team: links, groups and shared maps

**Communication is the only way information moves between robots.** Two robots are linked when the straight-line distance between them is less than the communication range r_c. Robots joined by a link, or by a chain of links through other robots, form a **group**, and every robot in a group receives the group's combined map each step.

<p align="center">
  <img src="img/explain-groups-and-relay.png" alt="Robots A, B and C form a chain, with B in range of both A and C; D is alone. Before sharing each robot knows only its own map. After sharing A, B and C each hold all three maps while D still has only its own" width="700">
</p>

<p align="center"><sub><i>A and C are not in range of each other, but B relays for them, so all three end up with the same map. D learns nothing new. Drawn by the project's code.</i></sub></p>

### One step, in order

<p align="center">
  <img src="img/explain-step-order.png" alt="Loop of six stages: move, sense, count repeats, link, share, then record and plan, returning to move" width="850">
</p>

<p align="center"><sub><i>The order of events within one step. Drawn by the project's code.</i></sub></p>

The order matters. Repeats are counted *after* sensing but *before* sharing, so the count reflects what each robot knew when it looked.

**A run ends** when the team as a whole has observed every open cell, or after a step limit of four times the number of open cells, whichever comes first.

### What is varied

- **Team size** N ∈ {1, 2, 4, 8, 16, 32}.
- **Communication range** r_c ∈ {0, 3, 6, 12, unlimited}, measured in cells. A range of 0 means no communication at all; an unlimited range means every robot is always linked to every other.
- **At least 100 trials** for each combination.

Trials are **paired** across ranges: for a given team size, trial *k* uses the same map, starting cells and random seeds at every range, so the only setting that differs is r_c. It is like giving the same exam under different conditions, so that a harder map cannot be mistaken for the effect of communication.

<p align="center">
  <img src="img/explain-same-map-three-ranges.png" alt="The same map explored by four robots at three ranges. No communication: W is 2,077, done at step 208. Range 6: W is 1,222, done at step 239. Unlimited: W is 0, done at step 156" width="900">
</p>

<p align="center"><sub><i>One paired trial: four robots, one map, three ranges. Orange cells were rediscovered at least once. A single run shown to explain the design, not a finding. Drawn by the project's code.</i></sub></p>

Two things to notice. W can be larger than the number of open cells (1,217 here), because several robots can each rediscover the same cell. And in this one run, range 6 wasted less effort than no communication yet took longer to finish, which is why wasted effort and completion time are measured separately.

### What is measured

**Wasted effort (W)** is the main outcome: the running count of repeated discoveries. A repeated discovery happens when a robot observes an open cell that is unknown on its own map, even though another robot already observed that cell on an earlier step. Four cases show where the line is drawn:

<p align="center">
  <img src="img/explain-wasted-effort.png" alt="Four cases for robots A and B. First discovery: W plus 0. Repeated discovery, where B sees a cell A saw earlier and never shared: W plus 1. Already shared: W plus 0. Seen on the same step: W plus 0" width="850">
</p>

<p align="center"><sub><i>Only the orange case adds to W. Drawn by the project's code.</i></sub></p>

Results are reported as W/F, wasted effort divided by the number of open cells F. F counts every cell on the true map that isn't a wall, whether or not a robot has seen it yet. Dividing by F makes team sizes easier to compare, because larger teams explore larger maps.

The other measures describe progress and the network that might explain W:

| Measure | Plain meaning | How it is computed |
| --- | --- | --- |
| **Coverage** | How much of the map the team has found | Fraction of open cells observed by at least one robot, over time |
| **Mean degree** | How many teammates a robot can talk to directly | Average number of direct links per robot |
| **Algebraic connectivity (λ₂)** | How strongly the team holds together right now | Second-smallest eigenvalue of the network's Laplacian matrix L = D − A |
| **Connected fraction** | How often the whole team is in one group | Share of steps in which every robot can reach every other through links |
| **Information age** | How out of date a robot's news from a teammate is | Steps since the newest update that robot *i* holds from robot *j* was made (relayed updates keep their original time), averaged over all ordered pairs |
| **Meetings** | How often robots come back into contact | Number of times a link forms between two robots that were not linked on the previous step |

<details>
<summary><b>The same definitions in mathematical form</b></summary>

<br>

Symbols used throughout:

- $N$ is the number of robots, and $i$ and $j$ each stand for one robot.
- $t$ is the current step.
- $r_c$ is the communication range.

**Wasted effort**

$$W(t) = \sum_{s \le t} \ \sum_{i=1}^{N} \ \Big\vert \left\lbrace c \in S_i(s) \setminus K_i(s) \ : \ \tau(c) \lt s \right\rbrace \Big\vert$$

- $s$ is any step from 0 up to the current step $t$.
- $c$ is a single cell.
- $S_i(s)$ is the set of open cells robot $i$ senses at step $s$.
- $K_i(s)$ is the set of open cells already on robot $i$'s own map just before it senses at step $s$.
- $\setminus$ means "without", so $S_i(s) \setminus K_i(s)$ is the cells robot $i$ senses that are new to it.
- $\tau(c)$ is the step at which any robot on the team first observed cell $c$.
- The colon means "such that", and the vertical bars mean "how many cells are in this set".

*In words:* at each step, for each robot, count the open cells that are new to that robot but were already seen by a teammate on an earlier step. Add up those counts over all robots and all steps so far.

**Algebraic connectivity**

$$L(t) = D(t) - A(t), \qquad 0 = \lambda_1(t) \le \lambda_2(t) \le \dots \le \lambda_N(t)$$

- $A(t)$ is the $N \times N$ table of links: $A_{ij}(t) = 1$ if two different robots $i$ and $j$ are less than $r_c$ apart, and $0$ otherwise.
- $D(t)$ has each robot's number of links on its diagonal and $0$ everywhere else.
- $L(t)$ is the Laplacian matrix, which combines the two.
- $\lambda_1(t)$ to $\lambda_N(t)$ are the eigenvalues of $L(t)$, sorted from smallest to largest.

*In words:* write the network as a matrix, find its eigenvalues, and take the second smallest, $\lambda_2(t)$. The smallest is always 0. The second is 0 when the team is split into separate groups and positive when every robot can reach every other through links. It is not defined for a single robot.

**Information age**

$$a_{ij}(t) = t - u_{ij}(t), \qquad \bar{a}(t) = \frac{1}{N(N-1)} \sum_{i \ne j} a_{ij}(t)$$

- $u_{ij}(t)$ is the step at which the newest update robot $i$ holds from robot $j$ was made. Relayed updates keep their original step, and every value starts at 0.
- $a_{ij}(t)$ is the age of that update, in steps.
- $\bar{a}(t)$ is the average age over the whole team.
- $i \ne j$ means every ordered pair of different robots. There are $N(N-1)$ of them.

*In words:* for each robot, ask how many steps old its latest news from each teammate is, then average over all pairs. It is 0 when the whole team is connected, and it is not defined for a single robot.

</details>

### Checks before collecting results

The simulator has to pass two sanity checks before its results can be trusted. They sit at the two extremes of communication, where the right answer is known in advance.

- **With r_c = 0,** every robot should behave exactly as it would if it were exploring alone.
- **With unlimited range,** every robot should hold the same map after each sharing step, as if the whole team shared a single map, and W should be 0.

### How the question will be answered

The main figure will show wasted effort per open cell (W/F) against communication range, with one line for each team size. The key comparison is then whether information age predicts wasted effort better than λ₂ does, using rank correlation, R² and, as the main basis, prediction on held-out trials. Results will be reported as medians with 25th and 75th percentiles, together with the share of runs that finished. The held-out and time-window analyses wait until the pilot has been reviewed; the details are in the [full plan](docs/simulation-plan.md).

### Scope and limits

The model is simplified on purpose, and that limits what it can show.

- **Steps are not seconds.** Turning, acceleration and computing time are not modeled, so there are no claims about real-world duration.
- **Communication is idealized.** Within a group, maps are shared instantly and without loss, delay or bandwidth limits, and walls do not block links.
- **Sensing and positioning are error-free.**
- **Larger teams get larger maps.** Comparisons across N therefore reflect both team size and map size.
- **λ₂ is not directly comparable across team sizes,** so comparisons are made within each N, and λ₂/N is reported as well.
- **The network measures are associations.** Changing r_c on paired maps estimates its effect within this simulator, but a link between information age and W would not by itself prove that one causes the other.
- **W is not all waste.** It counts repeated discoveries, not extra travel or energy.

## What's in the repo

```text
configs/   experiment settings, one JSON file per sweep
docs/      simulation plan and a beginner's guide to the code
figures/   plots and animations made from results
img/       illustrations, explanatory figures and dashboard screenshots
results/   raw and summarized trial output
src/       simulator code
tests/     automated checks
```

Inside `src/`:

- `simulator.py` is the simulation itself: map generation, sensing, frontier choice, communication, map sharing and the wasted-effort count.
- `experiment.py` runs a whole sweep of trials in parallel and saves the results.
- `analysis.py` turns a results folder into figures and summary tables.
- `animate.py` draws a single run as an animated GIF.
- `dashboard.py` serves the local experiment dashboard.
- `readme_figures.py` redraws the explanatory figures in this README (`img/explain-*.png`).

`tests/` holds three groups of checks: `test_sanity_checks.py` (the two checks described above), `test_components.py` (map generation, movement, sensing, frontiers, goal choice, links and the wasted-effort count) and `test_dashboard.py` (the dashboard produces the same trials as the command line).

## Tools

Python, NumPy, SciPy, matplotlib, pandas, and pytest. The dashboard uses only Python's standard library web server and plain HTML, CSS and JavaScript, so it needs nothing beyond `requirements.txt`. [FFmpeg](https://ffmpeg.org) is optional; with it, exploration videos are saved as MP4 instead of GIF.

## Setup

You need Python 3.10 or newer. From the project folder, create a virtual environment and install the dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate      # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Then run the automated checks, which include the sanity checks above:

```bash
pytest
```

## Experiment dashboard (Fieldwork)

Fieldwork is a local web dashboard for running trials, watching them, and digging into saved results without touching the command line. With the virtual environment active, start it:

```bash
python src/dashboard.py
```

Open [Fieldwork on localhost](http://127.0.0.1:8765) and keep the terminal running while you use it. Use `--port` to serve on a different port.

The dashboard calls the same code as the command line (`simulator.py`, `experiment.py`, `analysis.py` and `animate.py`) with the same seed rules, so the same settings and software version reproduce the same trial either way.

### Workspace: live trial

<p align="center">
  <img src="img/dashboard-live-trial.jpg" alt="Fieldwork workspace running a live trial with four robots at communication range 6: a grid map with robots, sensing circles, trails and orange repeated-discovery cells, a row of measurements, and a chart of repeated discoveries over time" width="1000">
</p>

<p align="center"><sub><i>Four robots at range 6, paused at step 84 of 239. Orange cells are repeated discoveries; the chart below tracks W over the whole run, with a marker at the step shown.</i></sub></p>

- Pick a team size, communication range and trial number, then **Run trial** to watch the robots explore step by step.
- The header shows coverage, repeated discoveries (W, and W per open cell), the current step against the step cap, and how many separate communication groups the team is split into.
- Toggle map layers: repeated discoveries, communication links, trails and sensing circles.
- Drag the timeline, click the graph, or use the arrow keys to go back to any step. **Follow live** jumps back to the newest step.
- **Play** replays the run. Pick a speed from 0.25× to 8×, like a video player (1× is 20 steps per second, the pace of a live trial). Shortcuts: Space or K plays and pauses, Shift+< and Shift+> change the speed. The speed you pick is remembered.
- **Hover** over any cell or robot for details at the step shown:
  - a **cell** tells you what its color means right now: whether the team has seen it and when, whether it is a wall, and, for an orange cell, when it was first seen and when a robot rediscovered it;
  - a **robot** tells you which teammates it is linked to, which robots share its map this step, how long ago it last had contact if it is on its own, and whether it moved.
- **True map** shows the simulator's full map beside the team's view (or below it on a narrow screen), with the robots on both. Comparing the two shows how much of the real layout the team has found so far. The robots never see the true map.
- **Over time** charts coverage, repeated discoveries, mean information age, algebraic connectivity (λ₂) or the number of connected groups.
- **Save map** and **Save graph** export a PNG captioned with the settings and the step shown. When the true map is on, the saved map includes it.

<p align="center">
  <img src="img/dashboard-true-map-hover.jpg" alt="Fieldwork live trial at step 60 with the true map shown beside the team's view, playback speed set to 2x, and a tooltip over robot 1 explaining it has no links, last had contact 41 steps ago, and is standing on a repeated-discovery cell" width="1000">
</p>

<p align="center"><sub><i>The same trial at step 60, with the true map on the right. Hovering over robot 1 shows it has been out of contact for 41 steps and is standing on a cell it rediscovered.</i></sub></p>

- Settings that differ from the plan (replanning rule, obstacle density, open cells per robot, sensing radius, step cap, seed) sit under **Plan settings**, which shows how many have been changed. **Reset to plan values** puts them back.

### Workspace: sweep

<p align="center">
  <img src="img/dashboard-sweep.jpg" alt="Fieldwork sweep mode with the core preset selected and a progress bar showing 84 of 120 trials finished" width="1000">
</p>

<p align="center"><sub><i>The <code>core</code> preset running: 3 team sizes × 2 ranges × 20 trials = 120 runs.</i></sub></p>

**Sweep** runs many trials in parallel. Pick a preset from `configs/`, or type comma-separated team sizes and ranges and the number of trials per setting. The form shows how many runs that adds up to; follow the progress bar or open the run log, then **Open results** when it finishes.

### Results

<p align="center">
  <img src="img/dashboard-results.jpg" alt="Fieldwork Results with a list of saved runs, the settings of the selected core sweep, a Compare settings table of wasted effort per open cell by team size and range, and the start of the sortable trials table" width="1000">
</p>

<p align="center"><sub><i>The finished <code>core</code> sweep. The yellow banner appears because this test run was made with uncommitted code changes.</i></sub></p>

<p align="center">
  <img src="img/fieldwork-results.jpg" alt="Fieldwork Results showing saved runs, sweep settings, and tables comparing coverage and repeated discoveries across communication ranges" width="1000">
</p>

<p align="center"><sub><i>Results for a four-trial example sweep, with settings and individual trials in one view.</i></sub></p>

**Results** lists every saved run, from the dashboard and from command-line sweeps in `results/`. For the selected run it shows:

- its settings, master seed, runtime and the code version it ran on, with a warning when the code had uncommitted edits or when trials failed or hit the step cap;
- **Compare settings**: median wasted effort per open cell (with the 25th–75th percentile), the share of trials that reached full coverage, and median steps to 90% coverage, for each team size and range;
- **Trials**: every trial, sortable by any column and filterable by team size and range.

**Load settings** copies the run's settings back into the workspace.

### Inspecting a trial

<p align="center">
  <img src="img/dashboard-trial-detail.jpg" alt="Selected trial detail: a table comparing the same map at range 0 and unlimited range, and an exploration video with the team view next to robot 0's own map" width="1000">
</p>

<p align="center"><sub><i>Trial 0 with four robots. On the same map, no communication cost 676 repeated discoveries; unlimited range cost none.</i></sub></p>

<p align="center">
  <img src="img/fieldwork-trial-detail.jpg" alt="Fieldwork trial details showing the same map at two communication ranges, and a preview of the exploration video" width="1000">
</p>

<p align="center"><sub><i>A selected trial with its paired comparison across ranges and its exploration video preview.</i></sub></p>

Selecting a trial shows the same map, starting cells and robot seeds at every communication range, side by side, so the effect of range can be read directly. **Render video** reruns the trial from its seed and saved settings and draws the team's view next to one chosen robot's own map. A video is saved only when the rerun matches the recorded starting cells, open-cell count, coverage milestones, repeats, step count and stop reason, and the dashboard says so ("Saved summary matches"). **Load trial settings** opens the trial in the live workspace.

### Figures

<p align="center">
  <img src="img/dashboard-figures.jpg" alt="Generated figures for the core sweep: wasted effort per open cell against communication range, coverage over time for each team size, steps to 90, 99 and 100 percent coverage, and information age and algebraic connectivity plotted against wasted effort" width="1000">
</p>

<p align="center"><sub><i>Figures generated from the <code>core</code> sweep (a small test run, not a result).</i></sub></p>

**Generate figures** runs `analysis.py` on the selected sweep and shows the plots in place, with download links for each figure, the summary table and the rank correlations. The page also links the raw data files.

Dashboard runs are saved under `results/dashboard/`, which git ignores; run the configs from the command line for results you want to keep in the repo.

## Running it from the command line

**Run a sweep.** Each file in `configs/` describes one set of trials, all with master seed 2026:

| Config | Team sizes | Ranges | Trials each | Purpose |
| --- | --- | --- | --- | --- |
| `core.json` | 1, 2, 4 | 0, unlimited | 20 | Small first check on small maps (100 open cells per robot) |
| `pilot.json` | 1–32 | 0, 3, 6, 12, unlimited | 20 | The full design at pilot scale |
| `main.json` | 1–32 | 0, 3, 6, 12, unlimited | 100 | The main experiment |
| `check_on_arrival.json` | 1–32 | 0, 3, 6, 12, unlimited | 100 | Robots pick a new goal only after arriving; paired with `main` |
| `density_10.json` | 1–32 | 0, 3, 6, 12, unlimited | 100 | Robustness check at 10% obstacles |
| `density_30.json` | 1–32 | 0, 3, 6, 12, unlimited | 100 | Robustness check at 30% obstacles |

```bash
python src/experiment.py configs/pilot.json
```

Results go to `results/pilot/`:

- `trials.csv`: one row per trial.
- `steps.csv.gz`: every step of every trial.
- `maps/`: the maps and starting cells that were used.
- `manifest.json`: the seed, software versions and git commit.

**Make the figures.**

```bash
python src/analysis.py results/pilot
```

This writes the following to `figures/pilot/`:

- the main figure (wasted effort per open cell against communication range, one line per team size)
- coverage curves
- steps to 90, 99 and 100% coverage
- information age and λ₂ plotted against wasted effort
- summary tables

**Watch a single run.**

```bash
python src/animate.py --robots 4 --range 6
```

This saves a GIF and a final-frame PNG to `figures/animations/`. The left panel shows the whole team: the cells seen so far, each robot's sensing circle, and its communication links. Cells where a repeated discovery happened are shaded orange. The right panel shows one robot's own map, so you can watch it fill in when that robot meets its teammates. Use `--range unlimited` for full communication and `--trial` to pick a different map.

## Reproducibility

Every random choice in the project comes from a single recorded master seed (a starting number for the random number generator). From it, separate random streams are drawn for map generation, starting positions, and each robot's tie-breaking between equally good goals. Each trial's seed is assigned before any trial runs, so running the trials in a different order, or in parallel, gives exactly the same results.

## Further reading

- [`docs/simulation-plan.md`](docs/simulation-plan.md): the full plan, the decisions behind it, and the questions that are still open.
- [`docs/how-the-simulation-was-built.md`](docs/how-the-simulation-was-built.md): a beginner-friendly walkthrough of the code, explaining how each part works and why it was built that way, with screenshots.

## References

1. M. Fiedler, "Algebraic connectivity of graphs," *Czechoslovak Mathematical Journal*, vol. 23, no. 2, pp. 298–305, 1973. [doi:10.21136/CMJ.1973.101168](https://doi.org/10.21136/CMJ.1973.101168)
2. J. E. Bresenham, "Algorithm for computer control of a digital plotter," *IBM Systems Journal*, vol. 4, no. 1, pp. 25–30, 1965.
3. B. Yamauchi, "A frontier-based approach for autonomous exploration," in *Proc. IEEE CIRA*, pp. 146–151, 1997. [IEEE Xplore](https://ieeexplore.ieee.org/document/613851)

Three further papers shaped the design choices recorded in the [simulation plan](docs/simulation-plan.md):

- J. Faigl and M. Kulich, "On benchmarking of frontier-based multi-robot exploration strategies," in *Proc. European Conference on Mobile Robots (ECMR)*, pp. 1–8, 2015. [doi:10.1109/ECMR.2015.7324183](https://doi.org/10.1109/ECMR.2015.7324183)
- Y. Xu et al., "Explore-Bench: Data sets, metrics and evaluations for frontier-based and deep-reinforcement-learning-based autonomous exploration," in *Proc. IEEE ICRA*, pp. 6225–6231, 2022. [doi:10.1109/ICRA46639.2022.9812344](https://doi.org/10.1109/ICRA46639.2022.9812344)
- K. Pongsirijinda et al., "MEF-Explore: Communication-constrained multi-robot entropy-field-based exploration," *IEEE Transactions on Automation Science and Engineering*, vol. 22, pp. 16062–16078, 2025. [doi:10.1109/TASE.2025.3575237](https://doi.org/10.1109/TASE.2025.3575237)

## License

Released under the MIT License. See [`LICENSE`](LICENSE).
