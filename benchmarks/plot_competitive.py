"""Plot the paired installed checks and verified repair timing with Matplotlib."""

from __future__ import annotations

import io
import json
from pathlib import Path
from statistics import median

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "benchmarks" / "results"
CHARTS = ROOT / "docs" / "charts"

BLUE = "#22577a"
GRAY = "#576779"
TEAL = "#0b746d"


def chart(
    filename: str,
    title: str,
    caption: str,
    xlabel: str,
    rows: list[tuple[str, float, str]],
    decimals: int,
) -> None:
    with matplotlib.rc_context(
        {
            "font.family": "DejaVu Sans",
            "font.size": 10,
            "svg.fonttype": "none",
            "svg.hashsalt": filename,
            "text.color": "#172538",
            "axes.labelcolor": "#172538",
            "xtick.color": "#405269",
            "ytick.color": "#172538",
        }
    ):
        height = 3.85 if len(rows) <= 6 else 5.0 if len(rows) <= 12 else 7.6
        fig = Figure(figsize=(8.3, height), facecolor="white")
        FigureCanvasAgg(fig)
        left = 0.245 if len(rows) <= 6 else 0.31 if len(rows) <= 12 else 0.4
        ax = fig.add_axes((left, 0.23, 0.915 - left, 0.59))
        labels, values, colors = zip(*rows, strict=True)
        bars = ax.barh(labels, values, color=colors, height=0.58, zorder=3)
        precision = 10**-decimals
        value_labels = [
            f"<{precision:.{decimals}f}" if 0 < value < precision else f"{value:.{decimals}f}"
            for value in values
        ]
        ax.bar_label(bars, labels=value_labels, padding=7)
        ax.invert_yaxis()
        ax.set(xlim=(0, max(values) * 1.2), xlabel=xlabel)
        ax.xaxis.set_major_locator(MaxNLocator(6))
        ax.grid(axis="x", color="#dce4ed", linewidth=0.8, zorder=0)
        ax.tick_params(axis="y", length=0, pad=8)
        ax.tick_params(axis="x", length=0)
        for name in ("top", "right", "bottom"):
            ax.spines[name].set_visible(False)
        ax.spines["left"].set_color("#405269")
        fig.text(0.07, 0.93, title, fontsize=16, weight="bold")
        fig.text(0.07, 0.075, caption, fontsize=9, color="#405269")
        svg = io.StringIO()
        fig.savefig(svg, format="svg", metadata={"Title": title, "Date": None})
        clean = "\n".join(line.rstrip() for line in svg.getvalue().splitlines())
        (CHARTS / f"{filename}.svg").write_text(clean + "\n", encoding="utf-8")
        fig.savefig(CHARTS / f"{filename}.png", dpi=200, metadata={"Title": title})


def plot_installed_repair(data: dict) -> None:
    names = {
        "add-httpx": "Healthy app",
        "pydantic-v2-upgrade": "Pydantic upgrade",
        "higher-order-plugins": "Three-plugin conflict",
    }
    labels = (("pip", "pip rule", BLUE), ("uv", "uv rule", GRAY), ("isora", "Isora", TEAL))
    rows = [
        (
            f"{name} / {label}",
            median(run[tool]["wall_seconds"] for run in data["cases"][key]["runs"]),
            color,
        )
        for key, name in names.items()
        for tool, label, color in labels
    ]
    chart(
        "installed_repair_comparison",
        "Repairing an already installed environment",
        f"{data['repetitions']} repetitions per case. Includes verification. Setup and downloads excluded.",
        "Median time to a verified environment (s)",
        rows,
        2,
    )


def plot_repair_complexity(data: dict) -> None:
    independent = [row for row in data["cases"] if row["family"] == "independent"]
    xs = [row["oracle_min_edits"] for row in independent]
    default = [median(run["resolver_calls"] for run in row["default"]) for row in independent]
    expanded = [
        median(run["resolver_calls"] for run in (row["expanded"] or row["default"]))
        for row in independent
    ]
    failed = [
        (x, calls)
        for x, calls, row in zip(xs, default, independent, strict=True)
        if row["default"][0]["top_plan_edits"] is None
    ]
    title = "Repair effort as required edits increase"
    with matplotlib.rc_context(
        {"font.size": 10, "svg.fonttype": "none", "svg.hashsalt": "repair-complexity"}
    ):
        fig = Figure(figsize=(8.3, 4.5), facecolor="white")
        FigureCanvasAgg(fig)
        ax = fig.add_axes((0.115, 0.22, 0.80, 0.57))
        ax.plot(xs, expanded, color=TEAL, marker="o", label="Edit limit raised to match fixture")
        ax.plot(xs, default, color=BLUE, linestyle="--", marker=".", label="Default two-edit limit")
        if failed:
            ax.scatter(
                *zip(*failed, strict=True),
                color=BLUE,
                marker="x",
                s=60,
                label="Default returned no single-environment plan",
            )
        ax.grid(axis="y", color="#dce4ed", linewidth=0.8)
        ax.set(
            xticks=xs,
            ylim=(0, max(expanded) * 1.15),
            xlabel="Minimum root edits required by fixture",
            ylabel="Median resolver calls",
        )
        ax.legend(loc="upper left", frameon=False, fontsize=9)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        fig.text(0.07, 0.91, title, fontsize=16, weight="bold", color="#172538")
        fig.text(
            0.07,
            0.07,
            f"Synthetic independent conflicts. {data['repetitions']} runs per setting. In-memory resolver.",
            fontsize=9,
            color="#405269",
        )
        fig.savefig(CHARTS / "repair_complexity.png", dpi=200, metadata={"Title": title})
        svg = io.StringIO()
        fig.savefig(svg, format="svg", metadata={"Title": title, "Date": None})
        clean = "\n".join(line.rstrip() for line in svg.getvalue().splitlines())
        (CHARTS / "repair_complexity.svg").write_text(clean + "\n", encoding="utf-8")


def plot_repair_search(data: dict) -> None:
    cases = data["cases"]
    labels = (("isora", "Isora + pip", TEAL), ("uv_enumeration", "uv enumeration", BLUE),
              ("uv_relax_once", "uv same shortcut", GRAY))  # fmt: skip
    rows = [
        (
            f"{case['min_edits']} edit{'s' if case['min_edits'] != 1 else ''} / {label}",
            case["median_seconds"][tool],
            color,
        )
        for case in cases.values()
        for tool, label, color in labels
    ]
    chart(
        "repair_search_comparison",
        "Verified repair search",
        "Synthetic local wheels. Search time includes resolution of the final requirements.",
        "Median repair search wall time (s)",
        rows,
        2,
    )


def plot_fast_complexity(data: dict) -> None:
    cases = [row for row in data["cases"] if row["family"] == "independent"]
    xs = [row["oracle_min_edits"] for row in cases]
    fast = [median(run["resolver_calls"] for run in row["first_valid"]) for row in cases]
    ranked = [(x, median(run["resolver_calls"] for run in row["expanded"] or row["default"]))
              for x, row in zip(xs, cases, strict=True)
              if row["expanded"] or row["default"][0]["top_plan_edits"] is not None]  # fmt: skip
    title = "First valid repair across independent conflicts"
    with matplotlib.rc_context(
        {"font.size": 10, "svg.fonttype": "none", "svg.hashsalt": "fast-complexity"}
    ):
        fig = Figure(figsize=(8.3, 4.5), facecolor="white")
        FigureCanvasAgg(fig)
        ax = fig.add_axes((0.115, 0.22, 0.80, 0.57))
        ax.plot(xs, fast, color=TEAL, marker="o", label="First valid plan")
        ax.plot(*zip(*ranked, strict=True), color=BLUE, marker="s",
                label="Ranked plans, expanded edit limit")  # fmt: skip
        ax.set(
            yscale="log",
            ylim=(1, 1000),
            xticks=xs,
            xlabel="Minimum root edits required by fixture",
            ylabel="Median resolver calls (log scale)",
        )
        ax.grid(axis="y", color="#dce4ed", linewidth=0.8)
        ax.legend(loc="upper right", frameon=False, fontsize=9)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        fig.text(0.07, 0.91, title, fontsize=16, weight="bold", color="#172538")
        fig.text(
            0.07,
            0.07,
            f"Synthetic fixtures. {data['repetitions']} runs per setting. Ranked search measured through six edits.",
            fontsize=9,
            color="#405269",
        )
        fig.savefig(
            CHARTS / "repair_complexity_first_valid.png", dpi=200, metadata={"Title": title}
        )
        svg = io.StringIO()
        fig.savefig(svg, format="svg", metadata={"Title": title, "Date": None})
        clean = "\n".join(line.rstrip() for line in svg.getvalue().splitlines())
        (CHARTS / "repair_complexity_first_valid.svg").write_text(clean + "\n", encoding="utf-8")


def plot_first_valid_latency(data: dict) -> None:
    labels = (("before", "Isora before", BLUE), ("after", "Isora after", TEAL),
              ("uv_same_shortcut", "uv shortcut", GRAY))  # fmt: skip
    rows = [
        (
            f"{case.split('-')[0]} {'edit' if case.startswith('1-') else 'edits'} / {label}",
            1000 * median(run[tool]["seconds"] for run in runs),
            color,
        )
        for case, runs in data["cases"].items()
        for tool, label, color in labels
    ]
    chart(
        "first_valid_latency",
        "Cold first-valid repair search",
        f"{data['repetitions']} paired runs per fixture. Identical pins revalidated by pip.",
        "Median search wall time (ms)",
        rows,
        0,
    )


def plot_remote(warm: bool) -> None:
    data = json.loads((RESULTS / f"remote_resolution{'_warm' if warm else ''}.json").read_text())
    tools = (("uv", "uv", GRAY), ("Isora native", "Isora native", TEAL))
    rows = [
        (f"{case} / {label}", values["median_ms"][key], color)
        for case, values in data.items()
        for key, label, color in tools
    ]
    state = "warm" if warm else "cold"
    chart(
        f"remote_resolution_{state}",
        f"Live PyPI resolution, {state} cache",
        "Median of 15 runs, identical pins in every run. Resolution only, no install.",
        "Median resolution time (ms)",
        rows,
        0,
    )


def plot_wheelhouse_scan() -> None:
    data = json.loads((RESULTS / "wheelhouse_native_scan.json").read_text())
    tools = (("uv", "uv", GRAY), ("Isora Python", "Isora, default reader", BLUE),
             ("Isora native", "Isora, native reader", TEAL))  # fmt: skip
    rows = [
        (f"{count} wheels / {label}", values[key], color)
        for count, values in data.items()
        for key, label, color in tools
    ]
    chart(
        "wheelhouse_first_read",
        "First resolution of a local wheelhouse",
        "Median of 31 runs. The native reader is opt-in and ties uv at 960 wheels.",
        "Median time (ms)",
        rows,
        1,
    )


def plot_native_installed() -> None:
    data = json.loads((RESULTS / "native_installed_checks_wheel.json").read_text())
    names = {"health_fixtures": "12 environments", "dense": "500 shared packages"}
    tools = (
        ("uv", "uv", GRAY),
        ("isora", "Isora, Python", BLUE),
        ("native", "Isora, native", TEAL),
    )
    rows = [
        (f"{name} / {label}", data["median_ms"][case][key], color)
        for case, name in names.items()
        for key, label, color in tools
    ]
    chart(
        "native_installed_check",
        "Checking an installed environment",
        "Median of 11 runs, Linux x86-64 native wheel. JSON and exit codes matched.",
        "Median CLI time (ms)",
        rows,
        1,
    )


def main() -> None:
    CHARTS.mkdir(parents=True, exist_ok=True)
    checks = json.loads((RESULTS / "competitive_installed_checks_optimized.json").read_text())
    tools = {
        "uv": ("uv", GRAY),
        "pipdeptree": ("pipdeptree", GRAY),
        "isora": ("Isora, optimized", TEAL),
        "isora_baseline": ("Isora, baseline", BLUE),
        "pip": ("pip", GRAY),
    }
    runs = [(case["expected"], run) for case in checks["cases"] for run in case["runs"]]
    rows = [
        (label, 1000 * median(run[tool]["seconds"] for _, run in runs), color)
        for tool, (label, color) in tools.items()
    ]
    correct = sum(
        all(item["verdict"] == expected for item in run.values()) for expected, run in runs
    )
    chart(
        "installed_check_comparison",
        "Installed dependency checks",
        f"{correct}/{len(runs)} rounds correct for every tool. "
        f"{len(checks['cases'])} fixtures, {checks['repetitions']} runs. Linux · Python {checks['python']}.",
        "Median CLI wall time (ms)",
        sorted(rows, key=lambda row: row[1]),
        1,
    )

    repair = json.loads((RESULTS / "verified_repair_boto3.json").read_text())
    stages = {
        "diagnose": "Diagnose conflict",
        "plan": "Find a repair",
        "verify": "Install and test",
        "apply_and_recheck": "Apply and recheck",
    }
    chart(
        "verified_repair_boto3",
        "Boto3 and Botocore repair",
        f"One offline run, one changed constraint, test-verified. Total {repair['wall_seconds']:.2f} s.",
        "Wall time per stage (s)",
        [
            (label, repair["seconds"][stage], TEAL if stage == "verify" else BLUE)
            for stage, label in stages.items()
        ],
        2,
    )

    workloads_path = RESULTS / "repair_workloads_pip_default.json"
    if workloads_path.is_file():
        workloads = json.loads(workloads_path.read_text())
        names = {
            "add-httpx": "Add httpx",
            "pydantic-v2-upgrade": "Pydantic v2 upgrade",
            "higher-order-plugins": "Three-plugin conflict",
        }
        runs = workloads["cases"]
        labels = (
            ("baseline", "before", BLUE),
            ("optimized", "after", TEAL),
            ("uv_install", "uv option", GRAY),
        )
        totals = [
            (f"{name} / {phase}", median(run[tool]["wall_seconds"] for run in runs[key]), color)
            for key, name in names.items()
            for tool, phase, color in labels
        ]
        installs = [
            (
                f"{name} / {phase}",
                median(
                    run[tool]["evidence"]["environments"][0]["seconds"]["install"]
                    for run in runs[key]
                ),
                color,
            )
            for key, name in names.items()
            for tool, phase, color in labels
        ]
        tail = f"{len(runs['add-httpx'])} cold runs per workload. Linux · Python {workloads['python']}."
        chart(
            "repair_workload_comparison",
            "Dependency workflows before and after",
            f"All workflows test-verified. {tail}",
            "Median end-to-end wall time (s)",
            totals,
            2,
        )
        chart(
            "repair_workload_install",
            "Fresh environment creation and installation",
            f"Same local wheelhouse. {tail}",
            "Median install stage wall time (s)",
            installs,
            2,
        )

    for filename, plotter in (
        ("remote_resolution.json", lambda _: plot_remote(False)),
        ("remote_resolution_warm.json", lambda _: plot_remote(True)),
        ("wheelhouse_native_scan.json", lambda _: plot_wheelhouse_scan()),
        ("native_installed_checks_wheel.json", lambda _: plot_native_installed()),
    ):
        if (RESULTS / filename).is_file():
            plotter(None)

    for filename, plot in (
        ("installed_repair_comparison.json", plot_installed_repair),
        ("repair_complexity.json", plot_repair_complexity),
        ("repair_search_comparison.json", plot_repair_search),
        ("first_valid_latency.json", plot_first_valid_latency),
        ("repair_complexity_first_valid.json", plot_fast_complexity),
    ):
        path = RESULTS / filename
        if path.is_file():
            plot(json.loads(path.read_text()))


if __name__ == "__main__":
    main()
