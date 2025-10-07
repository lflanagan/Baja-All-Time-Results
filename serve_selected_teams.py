"""
Serve a Plotly page on localhost that charts specific team performances over time.

Example:
    python serve_selected_teams.py Baja_Results_All_Time.xlsx --port 8050
"""

from __future__ import annotations

import argparse
import json
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable, List

try:
    import pandas as pd
    import plotly.io as pio
    import plotly.graph_objects as go
except ImportError as exc:  # pragma: no cover
    missing = exc.name or "required packages"
    raise SystemExit(
        f"Missing dependency: {missing}. Install the requirements with "
        "'pip install pandas plotly'."
    ) from exc

from visualize_baja_results import load_results

DEFAULT_TEAMS = [
    "Baja ETS",
    "Michigan Baja Racing",
    "Cornell Baja Racing",
    "CWRU Motorsports",
]

TEAM_COLOR_OVERRIDES = {
    "Michigan Baja Racing": "#1f77b4",
    "Cornell Baja Racing": "#d62728",
    "Baja ETS": "#2ca02c",
    "CWRU Motorsports": "#63b3ed",
}

COLOR_CYCLE = [
    "#1f77b4",
    "#ff7f0e",
    "#2ca02c",
    "#d62728",
    "#9467bd",
    "#8c564b",
    "#e377c2",
    "#7f7f7f",
    "#bcbd22",
    "#17becf",
    "#636efa",
    "#ef553b",
    "#00cc96",
    "#ab63fa",
    "#ffa15a",
    "#19d3f3",
    "#ff6692",
    "#b6e880",
    "#ff97ff",
    "#fecb52",
]


def build_filtered_trends(
    results: pd.DataFrame, teams: Iterable[str]
) -> tuple[go.Figure, dict]:
    """Create the competition/season layout plus datasets for interactive toggles."""
    team_totals = (
        results.groupby("Canonical_Team")["Score"]
        .sum()
        .sort_values(ascending=False)
    )
    ranked_team_list = team_totals.index.tolist()
    if not ranked_team_list:
        raise SystemExit("No teams found in the workbook.")

    requested = {team for team in teams if team in ranked_team_list}
    if not requested:
        requested = set(ranked_team_list[: min(6, len(ranked_team_list))])

    subset = results[results["Canonical_Team"].isin(ranked_team_list)].copy()
    subset = subset.dropna(subset=["Year"])
    subset["Year"] = subset["Year"].astype(int)

    ordered_competitions = (
        subset[["Competition", "Year"]]
        .drop_duplicates()
        .sort_values(["Year", "Competition"])
    )
    categories: List[str] = ordered_competitions["Competition"].tolist()
    subset["Competition"] = pd.Categorical(
        subset["Competition"], categories=categories, ordered=True
    )
    subset = subset.sort_values(["Competition", "Canonical_Team"])
    subset["RankLabel"] = subset["Rank"].astype(int).astype(str)
    subset["PointsBehind"] = (
        subset.groupby("Competition", observed=False)["Score"].transform("max")
        - subset["Score"]
    ).round(2)
    subset["PointsBehindText"] = subset["PointsBehind"].apply(
        lambda val: f"{val:.2f}"
    )

    season = (
        subset.groupby(["Canonical_Team", "Year"], as_index=False, observed=False)["Score"]
        .sum()
        .rename(columns={"Score": "SeasonScore"})
    )
    if not season.empty:
        season = season.sort_values(["Year", "Canonical_Team"])
        season["Rank"] = (
            season.groupby("Year")["SeasonScore"]
            .rank(method="dense", ascending=False)
            .astype(int)
        )
        season["YearLabel"] = season["Year"].astype(str)
        season["RankLabel"] = season["Rank"].astype(str)
        season_order = sorted({label for label in season["YearLabel"]}, key=lambda val: int(val))
    else:
        season_order: List[str] = []

    team_colors: dict[str, str] = {}
    palette_index = 0
    for team in ranked_team_list:
        if team in TEAM_COLOR_OVERRIDES:
            team_colors[team] = TEAM_COLOR_OVERRIDES[team]
        else:
            team_colors[team] = COLOR_CYCLE[palette_index % len(COLOR_CYCLE)]
            palette_index += 1

    figure = go.Figure()
    figure.update_layout(
        title="Selected team performance over time",
        xaxis=dict(
            title="Competition",
            type="category",
            tickangle=-20,
            categoryorder="array",
            categoryarray=categories,
        ),
        yaxis=dict(title="Score"),
        height=650,
        template="plotly_dark",
        margin=dict(l=60, r=40, t=70, b=80),
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="center",
            x=0.5,
            font=dict(size=12),
            bgcolor="rgba(15,23,42,0.6)",
        ),
    )

    team_dataset: dict[str, dict] = {}
    for team in ranked_team_list:
        team_comp = subset[subset["Canonical_Team"] == team]
        comp_custom = [
            [int(year), int(rank), float(pb)]
            for year, rank, pb in zip(
                team_comp["Year"],
                team_comp["Rank"],
                team_comp["PointsBehind"],
            )
        ]
        comp_payload = {
            "x": team_comp["Competition"].tolist(),
            "y": [round(float(score), 2) for score in team_comp["Score"]],
            "custom": comp_custom,
            "rank": team_comp["RankLabel"].tolist(),
            "pbText": team_comp["PointsBehindText"].tolist(),
        }

        if not season.empty:
            team_season = season[season["Canonical_Team"] == team]
        else:
            team_season = pd.DataFrame()
        if not team_season.empty:
            season_custom = [
                [int(year), int(rank)]
                for year, rank in zip(team_season["Year"], team_season["Rank"])
            ]
            season_payload = {
                "x": team_season["YearLabel"].tolist(),
                "y": [round(float(score), 2) for score in team_season["SeasonScore"]],
                "custom": season_custom,
                "rank": team_season["RankLabel"].tolist(),
            }
        else:
            season_payload = {"x": [], "y": [], "custom": [], "rank": []}

        team_dataset[team] = {
            "color": team_colors.get(team),
            "competition": comp_payload,
            "season": season_payload,
        }

    has_pb = any(len(data["competition"]["pbText"]) for data in team_dataset.values())

    team_info = [
        {
            "name": team,
            "total": round(float(team_totals[team]), 2),
            "default": team in requested,
            "color": team_colors.get(team, "#63b3ed"),
        }
        for team in ranked_team_list
    ]

    config = {
        "teams": team_info,
        "dataset": {
            "teams": team_dataset,
            "competitionOrder": categories,
            "seasonOrder": season_order,
        },
        "hasPb": bool(has_pb),
        "seasonAvailable": bool(season_order),
    }
    return figure, config


def create_page_html(figure: go.Figure, config: dict) -> str:
    """Embed Plotly HTML inside a simple styled page with interactive toggles."""
    figure_html = pio.to_html(
        figure,
        full_html=False,
        include_plotlyjs="inline",
        div_id="team-trends",
    )
    config_json = json.dumps(config, separators=(",", ":"))
    control_rows = []
    for info in config["teams"]:
        team_name = html.escape(info["name"])
        total = f"{info['total']:,.2f}"
        checked_attr = " checked" if info["default"] else ""
        color_value = html.escape((info.get("color") or "#63b3ed").lower())
        control_rows.append(
            "      <label>"
            f"<input type=\"checkbox\" class=\"team-toggle\" data-team=\"{team_name}\"{checked_attr} />"
            f"<input type=\"color\" class=\"team-color\" data-team=\"{team_name}\" value=\"{color_value}\" />"
            f"<span class=\"team-name\">{team_name}</span>"
            f"<span class=\"team-total\">{total}</span>"
            "</label>"
        )
    team_controls = "\n".join(control_rows)
    pb_available = bool(config.get("hasPb"))
    pb_attributes = "" if pb_available else "disabled"
    season_attributes = "" if config.get("seasonAvailable") else "disabled"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Baja SAE · Selected Team Performance</title>
  <style>
    :root {{
      color-scheme: light dark;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      background: #0f172a;
      color: #e2e8f0;
    }}
    body {{
      margin: 0;
      padding: 2rem;
      display: flex;
      flex-direction: column;
      gap: 2rem;
    }}
    .controls {{
      display: grid;
      gap: 1rem;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      align-items: start;
    }}
    fieldset {{
      border: 1px solid rgba(148, 163, 184, 0.35);
      border-radius: 0.75rem;
      padding: 1rem 1.25rem;
      display: grid;
      gap: 0.5rem;
      background: rgba(30, 41, 59, 0.8);
    }}
    fieldset.team-list {{
      max-height: min(60vh, 420px);
      overflow-y: auto;
      padding-right: 1rem;
    }}
    fieldset legend {{
      padding: 0 0.5rem;
      font-weight: 600;
      color: #f1f5f9;
    }}
    label {{
      display: flex;
      align-items: center;
      gap: 0.5rem;
      font-size: 0.95rem;
      color: #cbd5f5;
    }}
    label input[type="checkbox"] {{
      accent-color: #38bdf8;
      width: 1rem;
      height: 1rem;
    }}
    .team-color {{
      width: 1.5rem;
      height: 1.5rem;
      border: none;
      background: transparent;
      padding: 0;
      cursor: pointer;
    }}
    .team-name {{
      flex: 1 1 auto;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}
    .team-total {{
      font-size: 0.85rem;
      color: #94a3b8;
      font-variant-numeric: tabular-nums;
    }}
    .hint {{
      margin: 0;
      font-size: 0.8rem;
      color: #94a3b8;
    }}
    header {{
      max-width: 900px;
    }}
    h1 {{
      margin: 0 0 0.5rem 0;
      font-size: clamp(2rem, 2vw + 1.5rem, 3rem);
    }}
    p {{
      margin: 0;
      color: #cbd5f5;
    }}
    section {{
      background: rgba(30, 41, 59, 0.9);
      border-radius: 1rem;
      padding: 1.5rem;
      box-shadow: 0 24px 40px rgba(15, 23, 42, 0.45);
    }}
  </style>
</head>
<body>
  <header>
    <h1>Baja SAE Performance Spotlight</h1>
    <p>Results from bajasae.net. Message @liam.f on Discord if there are any discrepancies. Note: Team and school names change over time, so you may observe the same team under different names. I only made an effort to merge team names for Michigan, ETS, RIT, CWRU, Cornell, and Blue Jay, but if there are other teams that should be merged, please let me know.</p>
  </header>
  <section class="controls">
    <fieldset class="team-list">
      <legend>Teams</legend>
      <p class="hint">Sorted by all-time score (highest first)</p>
{team_controls}
    </fieldset>
    <fieldset>
      <legend>Annotations</legend>
      <label><input type="checkbox" id="rank-toggle" checked />Show finishing rank</label>
      <label><input type="checkbox" id="pb-toggle" {pb_attributes} />Show points behind first</label>
    </fieldset>
    <fieldset>
      <legend>View mode</legend>
      <label><input type="checkbox" id="season-toggle" {season_attributes} />Season view (aggregate by year)</label>
    </fieldset>
  </section>
  <section>{figure_html}</section>
  <script id="chart-config" type="application/json">{config_json}</script>
  <script>
    document.addEventListener("DOMContentLoaded", () => {{
      const graph = document.getElementById("team-trends");
      const config = JSON.parse(document.getElementById("chart-config").textContent);
      const dataset = config.dataset;
      const hasPb = Boolean(config.hasPb);
      const seasonAvailable = Boolean(config.seasonAvailable);
      const teamBoxes = Array.from(document.querySelectorAll(".team-toggle"));
      const colorInputs = Array.from(document.querySelectorAll(".team-color"));
      const rankToggle = document.getElementById("rank-toggle");
      const pbToggle = document.getElementById("pb-toggle");
      const seasonToggle = document.getElementById("season-toggle");
      const traceIndex = {{
        competition: {{ lines: {{}}, rank: {{}}, pb: {{}} }},
        season: {{ lines: {{}}, rank: {{}} }},
      }};

      if (pbToggle && !hasPb) {{
        pbToggle.disabled = true;
      }}
      if (seasonToggle && !seasonAvailable) {{
        seasonToggle.disabled = true;
      }}

      function getTeamData(team) {{
        return dataset.teams[team] || null;
      }}

      function getColor(team) {{
        const data = getTeamData(team);
        return data && data.color ? data.color : "#63b3ed";
      }}

      function setLineVisibility(index, visible) {{
        if (index === undefined) {{
          return;
        }}
        Plotly.restyle(
          graph,
          {{ "visible": visible ? true : false, "showlegend": visible ? true : false }},
          index,
        );
      }}

      function setTextVisibility(index, visible) {{
        if (index === undefined) {{
          return;
        }}
        Plotly.restyle(graph, {{ "visible": visible ? true : false }}, index);
      }}

      async function ensureCompetitionTraces(team, checked, isSeason) {{
        if (traceIndex.competition.lines[team] !== undefined) {{
          return;
        }}
        const data = getTeamData(team);
        if (!data || !data.competition || !data.competition.x.length) {{
          traceIndex.competition.lines[team] = undefined;
          traceIndex.competition.rank[team] = undefined;
          traceIndex.competition.pb[team] = undefined;
          return;
        }}
        const color = getColor(team);
        const startIndex = graph.data.length;
        const baseVisible = checked && !isSeason;
        const traces = [
          {{
            x: data.competition.x,
            y: data.competition.y,
            mode: "lines+markers",
            name: team,
            legendgroup: team,
            showlegend: baseVisible,
            visible: baseVisible,
            line: {{ "width": 2, "color": color }},
            marker: {{ "size": 9, "color": color }},
            customdata: data.competition.custom,
            hovertemplate:
              "<b>%{{fullData.name}}</b><br>" +
              "Competition: %{{x}}<br>" +
              "Year: %{{customdata[0]}}<br>" +
              "Score: %{{y:.2f}}<br>" +
              "Rank: %{{customdata[1]}}<br>" +
              "Behind first: %{{customdata[2]:.2f}}<extra></extra>",
          }},
          {{
            x: data.competition.x,
            y: data.competition.y,
            mode: "text",
            text: data.competition.rank,
            textposition: "top center",
            textfont: {{ "size": 12, "color": color }},
            hoverinfo: "skip",
            showlegend: false,
            visible: baseVisible && rankToggle && rankToggle.checked,
          }},
        ];

        let pbIndex;
        if (hasPb && data.competition.pbText && data.competition.pbText.length && pbToggle) {{
          const pbVisible =
            checked &&
            !isSeason &&
            !pbToggle.disabled &&
            pbToggle.checked;
          traces.push({{
            x: data.competition.x,
            y: data.competition.y,
            mode: "text",
            text: data.competition.pbText,
            textposition: "top left",
            textfont: {{ "size": 11, "color": color }},
            hoverinfo: "skip",
            showlegend: false,
            visible: pbVisible,
          }});
          pbIndex = startIndex + 2;
        }} else {{
          pbIndex = undefined;
        }}

        await Plotly.addTraces(graph, traces);
        traceIndex.competition.lines[team] = startIndex;
        traceIndex.competition.rank[team] = startIndex + 1;
        traceIndex.competition.pb[team] = pbIndex;
      }}

      async function ensureSeasonTraces(team, checked, isSeason) {{
        if (!seasonAvailable) {{
          return;
        }}
        if (traceIndex.season.lines[team] !== undefined) {{
          return;
        }}
        const data = getTeamData(team);
        if (!data || !data.season || !data.season.x.length) {{
          traceIndex.season.lines[team] = undefined;
          traceIndex.season.rank[team] = undefined;
          return;
        }}
        const color = getColor(team);
        const startIndex = graph.data.length;
        const baseVisible = checked && isSeason;
        const traces = [
          {{
            x: data.season.x,
            y: data.season.y,
            mode: "lines+markers",
            name: team,
            legendgroup: team,
            showlegend: baseVisible,
            visible: baseVisible,
            line: {{ "width": 2, "dash": "dot", "color": color }},
            marker: {{ "size": 9, "color": color }},
            customdata: data.season.custom,
            hovertemplate:
              "<b>%{{fullData.name}}</b><br>" +
              "Season: %{{customdata[0]}}<br>" +
              "Total score: %{{y:.2f}}<br>" +
              "Season rank: %{{customdata[1]}}<extra>Season view</extra>",
          }},
          {{
            x: data.season.x,
            y: data.season.y,
            mode: "text",
            text: data.season.rank,
            textposition: "top center",
            textfont: {{ "size": 12, "color": color }},
            hoverinfo: "skip",
            showlegend: false,
            visible: baseVisible && rankToggle && rankToggle.checked,
          }},
        ];

        await Plotly.addTraces(graph, traces);
        traceIndex.season.lines[team] = startIndex;
        traceIndex.season.rank[team] = startIndex + 1;
      }}

      function applyColor(team, color) {{
        const data = getTeamData(team);
        if (!data) {{
          return;
        }}
        data.color = color;
        const lineUpdate = {{ "line.color": color, "marker.color": color }};
        const textUpdate = {{ "textfont.color": color }};

        const compLine = traceIndex.competition.lines[team];
        if (compLine !== undefined) {{
          Plotly.restyle(graph, lineUpdate, compLine);
        }}
        const compRank = traceIndex.competition.rank[team];
        if (compRank !== undefined) {{
          Plotly.restyle(graph, textUpdate, compRank);
        }}
        const compPb = traceIndex.competition.pb[team];
        if (compPb !== undefined) {{
          Plotly.restyle(graph, textUpdate, compPb);
        }}
        const seasonLine = traceIndex.season.lines[team];
        if (seasonLine !== undefined) {{
          Plotly.restyle(graph, lineUpdate, seasonLine);
        }}
        const seasonRank = traceIndex.season.rank[team];
        if (seasonRank !== undefined) {{
          Plotly.restyle(graph, textUpdate, seasonRank);
        }}
      }}

      async function updateVisibility() {{
        const isSeason = Boolean(seasonToggle && seasonToggle.checked && seasonAvailable);
        const ensurePromises = [];
        teamBoxes.forEach((box) => {{
          if (!box.checked) {{
            return;
          }}
          const team = box.dataset.team;
          ensurePromises.push(ensureCompetitionTraces(team, true, isSeason));
          ensurePromises.push(ensureSeasonTraces(team, true, isSeason));
        }});
        await Promise.all(ensurePromises);

        const layoutUpdate = isSeason
          ? {{
              "xaxis.title.text": "Season (Year)",
              "xaxis.categoryarray": dataset.seasonOrder,
              "xaxis.categoryorder": "array",
              "xaxis.tickangle": -20,
            }}
          : {{
              "xaxis.title.text": "Competition",
              "xaxis.categoryarray": dataset.competitionOrder,
              "xaxis.categoryorder": "array",
              "xaxis.tickangle": -20,
            }};
        Plotly.relayout(graph, layoutUpdate);

        const pbActive = Boolean(
          pbToggle &&
          !pbToggle.disabled &&
          pbToggle.checked &&
          !isSeason &&
          hasPb,
        );

        teamBoxes.forEach((box) => {{
          const team = box.dataset.team;
          const checked = box.checked;
          setLineVisibility(traceIndex.competition.lines[team], checked && !isSeason);
          setTextVisibility(
            traceIndex.competition.rank[team],
            checked && !isSeason && rankToggle && rankToggle.checked,
          );
          setTextVisibility(traceIndex.competition.pb[team], checked && pbActive);
          setLineVisibility(traceIndex.season.lines[team], checked && isSeason);
          setTextVisibility(
            traceIndex.season.rank[team],
            checked && isSeason && rankToggle && rankToggle.checked,
          );
        }});

        if (pbToggle) {{
          if (isSeason || !hasPb) {{
            if (pbToggle.checked) {{
              pbToggle.checked = false;
            }}
            pbToggle.disabled = true;
          }} else {{
            pbToggle.disabled = false;
          }}
        }}
      }}

      teamBoxes.forEach((box) => {{
        box.addEventListener("change", () => updateVisibility().catch(console.error));
      }});
      colorInputs.forEach((input) => {{
        input.addEventListener("input", (event) => {{
          const team = event.currentTarget.dataset.team;
          const color = event.currentTarget.value;
          applyColor(team, color);
        }});
      }});
      if (rankToggle) {{
        rankToggle.addEventListener("change", () => updateVisibility().catch(console.error));
      }}
      if (pbToggle) {{
        pbToggle.addEventListener("change", () => updateVisibility().catch(console.error));
      }}
      if (seasonToggle) {{
        seasonToggle.addEventListener("change", () => updateVisibility().catch(console.error));
      }}

      updateVisibility().catch(console.error);
    }});
  </script>
</body>
</html>
"""


def handler_factory(page_html: str):
    class PlotHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self.send_response(200)
                encoded = page_html.encode("utf-8")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
            else:
                self.send_error(404, "Not Found")

        def log_message(self, format, *args):  # pragma: no cover
            return

    return PlotHandler


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Serve a Plotly view of specific Baja SAE teams on localhost."
    )
    parser.add_argument(
        "workbook",
        type=Path,
        help="Path to Baja_Results_All_Time.xlsx",
    )
    parser.add_argument(
        "--teams",
        nargs="+",
        default=DEFAULT_TEAMS,
        help="Canonical team names to display (default: ETS, Michigan, Cornell, CWRU).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the dashboard to an HTML file instead of starting the web server.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8050, help="Port to listen on (default: 8050).")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    workbook_path = args.workbook.expanduser().resolve()
    if not workbook_path.exists():
        raise SystemExit(f"Workbook not found: {workbook_path}")

    results = load_results(workbook_path)
    missing = sorted(set(args.teams) - set(results["Canonical_Team"].unique()))
    if missing:
        raise SystemExit(
            f"The following teams were not found in the workbook: {', '.join(missing)}"
        )

    figure, controls = build_filtered_trends(results, args.teams)

    if args.output:
        output_path = args.output.expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        page_html = create_page_html(figure, controls)
        output_path.write_text(page_html, encoding="utf-8")
        print(f"Wrote dashboard to {output_path}")
        return

    page_html = create_page_html(figure, controls)

    handler = handler_factory(page_html)
    server_address = (args.host, args.port)
    with ThreadingHTTPServer(server_address, handler) as httpd:
        url = f"http://{args.host}:{args.port}/"
        print(f"Serving Baja SAE team performance on {url} (Ctrl+C to stop).")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping server.")


if __name__ == "__main__":
    main()
