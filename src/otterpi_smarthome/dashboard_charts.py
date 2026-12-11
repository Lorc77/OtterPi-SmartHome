"""Chart-/JS-Helfer für das Dashboard."""

import json
from datetime import UTC, datetime

TEMPERATURE_COLOR_STOPS = [
    (-30, "#1e3a8a"),
    (-20, "#2563eb"),
    (-10, "#4285f4"),
    (0, "#60a5fa"),
    (5, "#93c5fd"),
    (10, "#fed7aa"),
    (20, "#fb923c"),
    (30, "#ea580c"),
    (40, "#dc2626"),
    (50, "#b91c1c"),
]


def _temperature_color_js() -> str:
    """Erzeugt die JS-Funktion für die temperaturabhängige Farbe."""
    stops_json = json.dumps(TEMPERATURE_COLOR_STOPS)
    return f"""
function temperatureColor(temp) {{
    const stops = {stops_json};
    if (temp <= stops[0][0]) return stops[0][1];
    if (temp >= stops[stops.length - 1][0]) return stops[stops.length - 1][1];
    for (let i = 0; i < stops.length - 1; i++) {{
        const [t0, c0] = stops[i];
        const [t1, c1] = stops[i + 1];
        if (temp >= t0 && temp <= t1) {{
            const ratio = (temp - t0) / (t1 - t0);
            return interpolateHex(c0, c1, ratio);
        }}
    }}
    return stops[0][1];
}}

function interpolateHex(c0, c1, ratio) {{
    const r0 = parseInt(c0.slice(1, 3), 16);
    const g0 = parseInt(c0.slice(3, 5), 16);
    const b0 = parseInt(c0.slice(5, 7), 16);
    const r1 = parseInt(c1.slice(1, 3), 16);
    const g1 = parseInt(c1.slice(3, 5), 16);
    const b1 = parseInt(c1.slice(5, 7), 16);
    const r = Math.round(r0 + (r1 - r0) * ratio);
    const g = Math.round(g0 + (g1 - g0) * ratio);
    const b = Math.round(b0 + (b1 - b0) * ratio);
    const rHex = r.toString(16).padStart(2, '0');
    const gHex = g.toString(16).padStart(2, '0');
    const bHex = b.toString(16).padStart(2, '0');
    return `#${{rHex}}${{gHex}}${{bHex}}`;
}}
"""


def _tooltip_date_logic(dates_json: str, is_custom: bool = False) -> str:
    """Erzeugt die JS-Tooltip-Logik für Datum/Zeit."""
    if is_custom:
        return f"""
                    title: (items) => {{
                        if (items.length > 0) {{
                            const idx = items[0].dataIndex;
                            const dateStr = {dates_json}[idx] || '';
                            const label = items[0].label;

                            let dateLabel = '';
                            if (dateStr) {{
                                const date = new Date(dateStr + 'T00:00:00');
                                const dd = String(date.getDate()).padStart(2, '0');
                                const mm = String(date.getMonth() + 1).padStart(2, '0');
                                const yyyy = date.getFullYear();
                                dateLabel = `${{dd}}.${{mm}}.${{yyyy}}`;
                            }}

                            return `📅 Date: ${{dateLabel}}\\n⏰ Time: ${{label}}`;
                        }}
                        return '';
                    }},"""
    return f"""
                    title: (items) => {{
                        if (items.length > 0) {{
                            const idx = items[0].dataIndex;
                            const dateStr = {dates_json}[idx] || '';
                            const label = items[0].label;

                            let dateLabel = '';
                            if (dateStr) {{
                                const today = new Date();
                                const date = new Date(dateStr + 'T00:00:00');

                                const todayMidnight = new Date(
                                    today.getFullYear(), today.getMonth(), today.getDate()
                                );
                                const dateMidnight = new Date(
                                    date.getFullYear(), date.getMonth(), date.getDate()
                                );

                                const diffDays = Math.round(
                                    (todayMidnight - dateMidnight) / (1000 * 60 * 60 * 24)
                                );

                                if (diffDays === 0) {{
                                    dateLabel = 'today';
                                }} else if (diffDays === 1) {{
                                    dateLabel = 'yesterday';
                                }} else {{
                                    const dd = String(date.getDate()).padStart(2, '0');
                                    const mm = String(date.getMonth() + 1).padStart(2, '0');
                                    const yyyy = date.getFullYear();
                                    dateLabel = `${{dd}}.${{mm}}.${{yyyy}}`;
                                }}
                            }}

                            return `📅 Date: ${{dateLabel}}\\n⏰ Time: ${{label}}`;
                        }}
                        return '';
                    }},"""


def _tooltip_label_color() -> str:
    """Erzeugt die JS-Tooltip-Farb-Logik."""
    return """
                    labelColor: (context) => ({
                        borderColor: context.dataset.borderColor,
                        backgroundColor: context.dataset.borderColor
                    }),
                    labelPointStyle: () => ({
                        pointStyle: 'circle',
                        rotation: 0
                    }),"""


def _render_chart_script(
    *,
    chart_id: str,
    chart_var: str,
    labels_json: str,
    dates_json: str,
    temp_values_json: str,
    hum_values_json: str,
    limit_datasets: str,
    legend_datasets: str = "",
    legend_onclick: str = "",
    legend_filter: str = "!label.startsWith('Warning') && !label.startsWith('Critical')",
    is_custom: bool = False,
) -> str:
    """Gemeinsame Chart.js-Generierung für Device-Tiles und Device-Detail."""
    prefix = chart_var
    labels_var = f"{prefix}Labels"
    dates_var = f"{prefix}Dates"
    has_hum_var = f"{prefix}HasHumidity"
    datasets_var = f"{prefix}Datasets"
    scales_var = f"{prefix}Scales"

    onclick_block = ""
    if legend_onclick:
        onclick_block = f"""
                onClick: {legend_onclick},"""

    tooltip_title = _tooltip_date_logic(dates_var, is_custom=is_custom)

    return f"""
{_temperature_color_js()}

const {labels_var} = {labels_json};
const {dates_var} = {dates_json};
const {has_hum_var} = {hum_values_json}.length > 0;

const {datasets_var} = [
    {{
        label: 'Temperature',
        data: {temp_values_json},
        borderColor: '#fb923c',
        borderWidth: 1.5,
        pointRadius: 2,
        pointHoverRadius: 4,
        yAxisID: 'temperature',
        tension: 0.3,
        segment: {{
            borderColor: (ctx) => temperatureColor(
                (ctx.p0.parsed.y + ctx.p1.parsed.y) / 2
            )
        }},
        pointBackgroundColor: (ctx) => temperatureColor(ctx.parsed.y),
        pointBorderColor: (ctx) => temperatureColor(ctx.parsed.y)
    }},{limit_datasets}{legend_datasets}
];

const {scales_var} = {{
    x: {{
        ticks: {{
            color: '#9ca3af',
            callback: (value) => {labels_var}[value]
        }}
    }},
    temperature: {{
        type: 'linear',
        position: 'left',
        ticks: {{
            color: '#fb923c',
            callback: (value) => {{
                const rounded = Math.round(value * 10) / 10;
                return rounded + ' °C';
            }}
        }}
    }}
}};

if ({has_hum_var}) {{
    {datasets_var}.push({{
        label: 'Relative Humidity',
        data: {hum_values_json},
        borderColor: '#38bdf8',
        borderWidth: 1.5,
        pointRadius: 2,
        pointHoverRadius: 4,
        yAxisID: 'humidity',
        tension: 0.3
    }});
    {scales_var}.humidity = {{
        type: 'linear',
        position: 'right',
        ticks: {{
            color: '#38bdf8',
            callback: (value) => {{
                const rounded = Math.round(value * 10) / 10;
                return rounded + ' %';
            }}
        }},
        grid: {{ drawOnChartArea: false }}
    }};
}}

new Chart(document.getElementById('{chart_id}'), {{
    type: 'line',
    data: {{
        labels: {labels_var},
        datasets: {datasets_var}
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        interaction: {{ mode: 'index', intersect: false }},
        plugins: {{
            legend: {{
                labels: {{
                    color: '#d1d5db',
                    usePointStyle: true,
                    pointStyle: 'line',
                    filter: (item) => {{
                        const label = item.text || '';
                        return {legend_filter};
                    }},
                }},{onclick_block}
            }},
            tooltip: {{
                usePointStyle: true,
                boxWidth: 6,
                boxHeight: 6,
                filter: (item) => {{
                    const label = item.dataset.label || '';
                    return !label.startsWith('Warning') && !label.startsWith('Critical');
                }},
                callbacks: {{
                    labelColor: (context) => {{
                        const color = context.dataset.yAxisID === 'temperature'
                            ? temperatureColor(context.parsed.y)
                            : context.dataset.borderColor;
                        return {{ borderColor: color, backgroundColor: color }};
                    }},
                    labelPointStyle: () => ({{
                        pointStyle: 'circle',
                        rotation: 0
                    }}),
                    {tooltip_title}
                    label: (context) => {{
                        const value = (Math.round(context.parsed.y * 10) / 10).toFixed(1);
                        if (context.dataset.label === 'Temperature') {{
                            return `Temperature: ${{value}} °C`;
                        }}
                        return `Rel. Humidity: ${{value}} %`;
                    }}
                }}
            }}
        }},
        scales: {scales_var}
    }}
}});
"""


def _render_device_script(device: dict) -> str:
    """Erzeugt das Chart.js-Skript für ein Gerät."""
    if device["type"] == "placeholder":
        return ""
    chart_var = device["chart_id"].replace("-", "_")
    limit_datasets = ""
    for label, value, color, axis in device.get("limit_lines", []):
        limit_datasets += f"""
            {{
                label: '{label}',
                data: {chart_var}Labels.map(() => {value}),
                borderColor: '{color}',
                borderDash: [2, 2],
                pointRadius: 0,
                borderWidth: 0.8,
                yAxisID: '{axis}',
            }},"""
    return _render_chart_script(
        chart_id=device["chart_id"],
        chart_var=chart_var,
        labels_json=device["labels_json"],
        dates_json=device["dates_json"],
        temp_values_json=device["temp_values_json"],
        hum_values_json=device["hum_values_json"],
        limit_datasets=limit_datasets,
    )


def _render_contact_chart(timeline: list[dict], chart_id: str) -> tuple[str, str]:
    """Rendert einen Step-Chart für ID10-Kontakte.

    Die X-Achse ist zeitproportional: Die Breite einer Stufe entspricht der
    tatsächlichen Dauer. Liefert (html, script).
    """
    points = [
        {
            "x": int(datetime.fromisoformat(point["time"]).timestamp() * 1000),
            "y": 1 if point["open"] else 0,
        }
        for point in timeline
    ]
    # Offener Kontakt am Ende: bis "jetzt" verlängern
    if timeline and timeline[-1]["open"]:
        points.append({"x": int(datetime.now(UTC).timestamp() * 1000), "y": 1})

    html = f'<div class="chart-container"><canvas id="{chart_id}"></canvas></div>'
    script = f"""
const id10Points = {json.dumps(points)};

new Chart(document.getElementById('{chart_id}'), {{
    type: 'line',
    data: {{
        datasets: [{{
            label: 'Contact',
            data: id10Points,
            borderColor: '#64748b',
            backgroundColor: 'rgba(100,116,139,0.2)',
            stepped: true,
            fill: true,
            pointRadius: 0,
        }}]
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        interaction: {{ mode: 'index', intersect: false }},
        plugins: {{
            legend: {{ display: false }},
            tooltip: {{
                usePointStyle: true,
                boxWidth: 6,
                boxHeight: 6,
                callbacks: {{
                    labelColor: (context) => ({{
                        borderColor: context.dataset.borderColor,
                        backgroundColor: context.dataset.borderColor
                    }}),
                    labelPointStyle: () => ({{
                        pointStyle: 'circle',
                        rotation: 0
                    }}),
                    title: (items) => {{
                        if (items.length === 0) return '';
                        const date = new Date(items[0].parsed.x);
                        const today = new Date();
                        const todayMidnight = new Date(
                            today.getFullYear(), today.getMonth(), today.getDate()
                        );
                        const dateMidnight = new Date(
                            date.getFullYear(), date.getMonth(), date.getDate()
                        );
                        const diffDays = Math.round(
                            (todayMidnight - dateMidnight) / (1000 * 60 * 60 * 24)
                        );
                        let dateLabel;
                        if (diffDays === 0) {{
                            dateLabel = 'today';
                        }} else if (diffDays === 1) {{
                            dateLabel = 'yesterday';
                        }} else {{
                            const dd = String(date.getDate()).padStart(2, '0');
                            const mm = String(date.getMonth() + 1).padStart(2, '0');
                            const yyyy = date.getFullYear();
                            dateLabel = `${{dd}}.${{mm}}.${{yyyy}}`;
                        }}
                        const hh = String(date.getHours()).padStart(2, '0');
                        const min = String(date.getMinutes()).padStart(2, '0');
                        return `📅 Date: ${{dateLabel}}\\n⏰ Time: ${{hh}}:${{min}}`;
                    }},
                    label: (ctx) => ctx.parsed.y === 1 ? 'Open' : 'Closed'
                }}
            }}
        }},
        scales: {{
            x: {{
                type: 'linear',
                ticks: {{
                    color: '#9ca3af',
                    maxTicksLimit: 8,
                    callback: (value) => {{
                        const d = new Date(value);
                        const dd = String(d.getDate()).padStart(2, '0');
                        const mm = String(d.getMonth() + 1).padStart(2, '0');
                        const hh = String(d.getHours()).padStart(2, '0');
                        const min = String(d.getMinutes()).padStart(2, '0');
                        return `${{dd}}.${{mm}}. ${{hh}}:${{min}}`;
                    }}
                }}
            }},
            y: {{
                min: 0,
                max: 1,
                ticks: {{
                    stepSize: 1,
                    color: '#64748b',
                    callback: (v) => v === 1 ? 'Open' : 'Closed'
                }}
            }}
        }}
    }}
}});
"""
    return html, script


def _render_contact_bar_chart(openings: list[dict], chart_id: str) -> tuple[str, str]:
    """Rendert einen Balken-Chart: Öffnungen pro Tag.

    Liefert (html, script).
    """
    labels = [datetime.strptime(point["day"], "%Y-%m-%d").strftime("%d.%m.") for point in openings]
    dates = [datetime.strptime(point["day"], "%Y-%m-%d").strftime("%d.%m.%Y") for point in openings]
    values = [point["openings"] for point in openings]

    html = f'<div class="chart-container"><canvas id="{chart_id}"></canvas></div>'
    script = f"""
const id10BarLabels = {json.dumps(labels)};
const id10BarDates = {json.dumps(dates)};
const id10BarValues = {json.dumps(values)};

new Chart(document.getElementById('{chart_id}'), {{
    type: 'bar',
    data: {{
        labels: id10BarLabels,
        datasets: [{{
            label: 'Openings',
            data: id10BarValues,
            backgroundColor: 'rgba(100,116,139,0.6)',
            borderColor: '#64748b',
            borderWidth: 1,
        }}]
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        interaction: {{ mode: 'index', intersect: false }},
        plugins: {{
            legend: {{ display: false }},
            tooltip: {{
                usePointStyle: true,
                boxWidth: 6,
                boxHeight: 6,
                callbacks: {{
                    labelColor: (context) => ({{
                        borderColor: context.dataset.borderColor,
                        backgroundColor: context.dataset.borderColor
                    }}),
                    labelPointStyle: () => ({{
                        pointStyle: 'circle',
                        rotation: 0
                    }}),
                    title: (items) => {{
                        if (items.length === 0) return '';
                        return `📅 Date: ${{id10BarDates[items[0].dataIndex]}}`;
                    }},
                    label: (ctx) => `Openings: ${{ctx.parsed.y}}`
                }}
            }}
        }},
        scales: {{
            x: {{ ticks: {{ color: '#9ca3af', maxTicksLimit: 12 }} }},
            y: {{
                beginAtZero: true,
                ticks: {{
                    stepSize: 1,
                    color: '#64748b',
                    callback: (v) => Number.isInteger(v) ? v : ''
                }}
            }}
        }}
    }}
}});
"""
    return html, script
