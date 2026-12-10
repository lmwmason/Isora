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
        height = 3.85 if len(rows) <= 6 else 5.0
        fig = Figure(figsize=(8.3, height), facecolor="white")
        FigureCanvasAgg(fig)
        left = 0.245 if len(rows) <= 6 else 0.31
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


if __name__ == "__main__":
    main()
