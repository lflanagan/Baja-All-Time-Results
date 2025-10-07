"""
Build interactive Plotly visualizations for the all-time Baja results workbook.

Example:
    python visualize_baja_results.py Baja_Results_All_Time.xlsx --output baja_dashboard.html
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Iterable, List, Tuple

try:
    import pandas as pd
    import plotly.express as px
    import plotly.graph_objects as go
    import plotly.io as pio
except ImportError as exc:  # pragma: no cover
    missing = exc.name or "required packages"
    raise SystemExit(
        f"Missing dependency: {missing}. Install the requirements with "
        "'pip install pandas plotly'."
    ) from exc


def load_results(workbook_path: Path) -> pd.DataFrame:
    """Return tidy competition results from the Excel workbook."""
    sheets = pd.read_excel(
        workbook_path,
        sheet_name=None,
        dtype={"Canonical_Team": "string", "Overall (1000)": "float64"},
    )
    frames: List[pd.DataFrame] = []
    for competition, raw in sheets.items():
        if raw.empty:
            continue
        frame = raw.rename(columns={"Overall (1000)": "Score"}).copy()
        frame = frame.dropna(subset=["Canonical_Team", "Score"])
        frame["Canonical_Team"] = frame["Canonical_Team"].str.strip()
        frame["Score"] = pd.to_numeric(frame["Score"], errors="coerce")
        frame = frame.dropna(subset=["Score"])
        frame["Competition"] = competition
        match = re.search(r"(\d{4})$", competition)
        if match:
            frame["Year"] = match.group(1)
            frame["Event"] = competition[: match.start()].strip()
        else:
            frame["Year"] = pd.NA
            frame["Event"] = competition
        frame["Rank"] = frame["Score"].rank(method="dense", ascending=False).astype(int)
        frames.append(
            frame[
                [
                    "Competition",
                    "Event",
                    "Year",
                    "Canonical_Team",
                    "Score",
                    "Rank",
                ]
            ]
        )
    if not frames:
        raise ValueError(f"No results found in {workbook_path}.")
    combined = pd.concat(frames, ignore_index=True)
    combined["Year"] = pd.to_numeric(combined["Year"], errors="coerce").astype("Int64")
    return combined


def build_competition_bar(results: pd.DataFrame, top_n: int = 15) -> go.Figure:
    """Create a bar chart with a competition selector for top teams."""
    competitions = (
        results.loc[:, ["Year", "Competition"]]
        .drop_duplicates()
        .sort_values(["Year", "Competition"], ascending=[False, True])
    )
    ordered_competitions = competitions["Competition"].tolist()
    figure = go.Figure()

    for idx, competition in enumerate(ordered_competitions):
        subset = (
            results[results["Competition"] == competition]
            .nlargest(top_n, "Score")
            .sort_values("Score")
        )
        bar = go.Bar(
            x=subset["Score"],
            y=subset["Canonical_Team"],
            orientation="h",
            visible=idx == 0,
            name=competition,
            customdata=subset[["Rank"]].to_numpy(),
            hovertemplate="<b>%{y}</b><br>Score: %{x:.2f}<br>Rank: %{customdata[0]}<extra></extra>",
        )
        figure.add_trace(bar)

    buttons = []
    for idx, competition in enumerate(ordered_competitions):
        button_visibility = [False] * len(ordered_competitions)
        button_visibility[idx] = True
        buttons.append(
            {
                "label": competition,
                "method": "update",
                "args": [
                    {"visible": button_visibility},
                    {"title": f"Top {top_n} teams · {competition}"},
                ],
            }
        )

    figure.update_layout(
        title=f"Top {top_n} teams · {ordered_competitions[0]}",
        xaxis_title="Score",
        yaxis_title="Team",
        yaxis=dict(autorange="reversed"),
        updatemenus=[
            {
                "buttons": buttons,
                "direction": "down",
                "showactive": True,
                "x": 0,
                "xanchor": "left",
                "y": 1.15,
                "yanchor": "top",
            }
        ],
        height=700,
    )
    return figure


def build_team_trends(results: pd.DataFrame, tracked_teams: int = 10) -> go.Figure:
    """Create a line chart showing score trends for consistently strong teams."""
    top_teams = (
        results.groupby("Canonical_Team")["Score"]
        .mean()
        .nlargest(tracked_teams)
        .index
        .tolist()
    )
    subset = (
        results[results["Canonical_Team"].isin(top_teams)]
        .dropna(subset=["Year"])
        .sort_values(["Canonical_Team", "Year", "Competition"])
    )
    figure = px.line(
        subset,
        x="Year",
        y="Score",
        color="Canonical_Team",
        markers=True,
        hover_data={"Competition": True, "Rank": True, "Year": True},
    )
    figure.update_layout(
        title=f"Average leaders over time · top {tracked_teams} teams",
        xaxis_title="Season",
        yaxis_title="Score",
        xaxis=dict(dtick=1),
        height=600,
        legend_title="Canonical Team",
    )
    return figure


def build_summary_table(results: pd.DataFrame, top_n: int = 20) -> go.Figure:
    """Create a summary table highlighting top programs."""
    summary = (
        results.groupby("Canonical_Team")
        .agg(
            Events=("Competition", "nunique"),
            Starts=("Competition", "count"),
            Average_Score=("Score", "mean"),
            Best_Score=("Score", "max"),
        )
        .sort_values(["Average_Score", "Best_Score"], ascending=[False, False])
        .head(top_n)
        .reset_index()
    )
    summary["Average_Score"] = summary["Average_Score"].round(2)
    summary["Best_Score"] = summary["Best_Score"].round(2)

    table = go.Table(
        header=dict(
            values=["Team", "Events", "Starts", "Average Score", "Best Score"],
            fill_color="#1f77b4",
            font=dict(color="white", size=12),
            align="left",
        ),
        cells=dict(
            values=[
                summary["Canonical_Team"],
                summary["Events"],
                summary["Starts"],
                summary["Average_Score"],
                summary["Best_Score"],
            ],
            align="left",
        ),
    )
    figure = go.Figure(data=[table])
    figure.update_layout(
        title=f"Top {top_n} programs by average score",
        height=600,
        margin=dict(l=0, r=0, t=60, b=0),
    )
    return figure


def write_dashboard(
    figures: Iterable[Tuple[str, str, go.Figure]], output_path: Path
) -> None:
    """Serialize figures into a single self-contained HTML dashboard."""
    figures_list = list(figures)
    sections = []
    for index, (element_id, heading, figure) in enumerate(figures_list):
        include_plotlyjs = "inline" if index == 0 else False
        figure_html = pio.to_html(
            figure,
            full_html=False,
            include_plotlyjs=include_plotlyjs,
            div_id=element_id,
        )
        sections.append(
            f'<section class="card"><h2>{heading}</h2>{figure_html}</section>'
        )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Baja SAE All-Time Results</title>
  <style>
    :root {{
      color-scheme: light dark;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background-color: #0e1117;
      color: #f0f3fb;
      line-height: 1.5;
    }}
    body {{
      margin: 0;
      padding: 2rem;
      display: grid;
      gap: 2rem;
    }}
    h1 {{
      font-size: clamp(2rem, 1.4rem + 2vw, 3rem);
      margin: 0;
    }}
    h2 {{
      font-size: 1.4rem;
      margin: 0 0 1rem 0;
    }}
    .card {{
      background: rgba(26, 32, 44, 0.85);
      border-radius: 1rem;
      padding: 1.5rem;
      box-shadow: 0 20px 35px rgba(0, 0, 0, 0.25);
    }}
    @media (max-width: 768px) {{
      body {{
        padding: 1rem;
      }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>Baja SAE · All-Time Results Dashboard</h1>
    <p>Select a competition to view top finishers, explore longitudinal performance, and scan the most consistent programs.</p>
  </header>
  {"".join(sections)}
</body>
</html>
"""
    output_path.write_text(html, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build interactive visualizations from the Baja all-time results workbook."
    )
    parser.add_argument(
        "workbook",
        type=Path,
        help="Path to Baja_Results_All_Time.xlsx",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("baja_dashboard.html"),
        help="Destination HTML file (default: baja_dashboard.html)",
    )
    parser.add_argument(
        "--top-bar",
        type=int,
        default=15,
        help="Number of teams to display in the competition bar chart (default: 15)",
    )
    parser.add_argument(
        "--top-trend",
        type=int,
        default=10,
        help="Number of teams tracked in the score trend visualization (default: 10)",
    )
    parser.add_argument(
        "--top-table",
        type=int,
        default=20,
        help="Number of teams to include in the summary table (default: 20)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    workbook_path = args.workbook.expanduser().resolve()
    if not workbook_path.exists():
        raise SystemExit(f"Workbook not found: {workbook_path}")

    results = load_results(workbook_path)

    figures = [
        ("competition-bar", "Competition leaderboard", build_competition_bar(results, args.top_bar)),
        ("team-trends", "Multi-year score trends", build_team_trends(results, args.top_trend)),
        ("team-summary", "Most consistent programs", build_summary_table(results, args.top_table)),
    ]
    write_dashboard(figures, args.output.expanduser())
    print(f"Wrote dashboard to {args.output.resolve()}")


if __name__ == "__main__":
    main()
