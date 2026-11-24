# Temperatur-Gradient in Smarthome-Charts

**Projekt:** OtterPi-SmartHome
**Feature:** Temperaturabhängige Farbverläufe in den Temperatur-Charts
**Status:** Implementiert (v0.2.2)
**Stand:** 2026-11-23

---

## 1. Ziel

Die Temperatur-Charts färben ihre Linien temperaturabhängig ein. Jedes
Liniensegment zwischen zwei Messpunkten bekommt die Farbe, die zur
Temperatur an diesem Punkt passt. Bei stabiler Temperatur: eine Farbe.
Bei Änderung: Farbverlauf entlang der Zeitachse.

**Nicht gewünscht:** Der ganze Graph in einer Farbe basierend auf der
aktuellen Temperatur.

---

## 2. Farb-Skala

Die Skala reicht von -30 °C bis +50 °C. Dazwischen wird linear im
RGB-Raum interpoliert.

| Temperatur | Farbe | Hex | RGB |
|---|---|---|---|
| -30 °C | Dunkelblau | `#1e3a8a` | 30, 58, 138 |
| -20 °C | Blau | `#2563eb` | 37, 99, 235 |
| -10 °C | Mittelblau | `#4285f4` | 66, 132, 244 |
| 0 °C | Hellblau | `#60a5fa` | 96, 165, 250 |
| 5 °C | Sehr hellblau | `#93c5fd` | 147, 197, 253 |
| 10 °C | Hellorange | `#fed7aa` | 254, 215, 170 |
| 20 °C | Orange | `#fb923c` | 251, 146, 60 |
| 30 °C | Dunkelorange | `#ea580c` | 234, 88, 12 |
| 40 °C | Rot | `#dc2626` | 220, 38, 38 |
| 50 °C | Dunkelrot | `#b91c1c` | 185, 28, 28 |

**Clamping:**
- < -30 °C → `#1e3a8a` (Dunkelblau)
- > +50 °C → `#b91c1c` (Dunkelrot)

**Beispiele:**

| Sensor | Temp | Farbe | Hex |
|---|---|---|---|
| Freezer | -20 °C | Blau | `#2563eb` |
| Kühlschrank | 4 °C | Fast Weiß | `#f5fbfe` |
| Raum | 20 °C | Orange | `#fb923c` |
| Außen (Sonne) | 35 °C | Rot-Dunkelrot | `#e84a4a` |

---

## 3. Betroffene Charts

| Chart | Gradient | Datei |
|---|---|---|
| Device-Tiles (Raumseite) | ja | `dashboard_charts.py` |
| Device-Detail | ja | `dashboard_charts.py` |
| Average Temperature (Klima-Detail) | ja | `dashboard.py` |
| Individual Sensors - Temperature | nein | `dashboard.py` |
| Average Humidity | nein | `dashboard.py` |
| Individual Sensors - Humidity | nein | `dashboard.py` |
| ID10-Contact-Chart | nein (Slate) | `dashboard.py` |

---

## 4. Technische Umsetzung

### 4.1 Farb-Stops

`dashboard_charts.py`:

```python
TEMPERATURE_COLOR_STOPS = [(-30, "#1e3a8a"), ...]
```

### 4.2 JS-Funktion

`dashboard_charts.py`:

```python
def _temperature_color_js() -> str: ...
```

Erzeugt `temperatureColor(temp)` und `interpolateHex(c0, c1, ratio)`.

### 4.3 Segment-Farben

Im Temperature-Dataset:

```js
segment: {
    borderColor: (ctx) => temperatureColor(
        (ctx.p0.parsed.y + ctx.p1.parsed.y) / 2
    )
},
pointBackgroundColor: (ctx) => temperatureColor(ctx.parsed.y),
pointBorderColor: (ctx) => temperatureColor(ctx.parsed.y)
```

- **Segment:** Durchschnitt aus Start- und Endpunkt.
- **Punkt:** Tatsächliche Temperatur am Punkt.

### 4.4 Tooltip

```js
labelColor: (context) => {
    const color = context.dataset.yAxisID === 'temperature'
        ? temperatureColor(context.parsed.y)
        : context.dataset.borderColor;
    return { borderColor: color, backgroundColor: color };
}
```

- **Temperature:** `temperatureColor`
- **Humidity:** Standardfarbe

### 4.5 ID10-Contact-Chart

Slate statt Orange:

```js
borderColor: '#64748b',
backgroundColor: 'rgba(100,116,139,0.2)',
```

---

## 5. Tests

- `tests/test_dashboard_charts.py` (neu): 13 Tests
  - `TEMPERATURE_COLOR_STOPS` (5)
  - `_temperature_color_js()` (3)
  - `_render_chart_script` (5)
- `tests/test_dashboard.py` (erweitert): 3 Tests
  - `_render_climate_detail` enthält `temperatureColor`
  - `_render_climate_detail` enthält `pointBorderColor`
  - `_render_contact_chart` verwendet `#64748b`

**Gesamt: 503 Tests, alle grün.**

---

## 6. Offene Punkte

- **0–10 °C:** Der Übergang von sehr hellblau (`#93c5fd`) zu hellorange
  (`#fed7aa`) geht durch ein blasses Grau. Bei 5 °C ist das noch blau,
  aber bei 7–8 °C wird es grau. Falls das stört, könnte man einen
  Zwischenstop bei 7,5 °C einfügen.
- **Individual Sensors - Temperature:** Bewusst nicht eingefärbt, weil
  die Sensoren unterschiedliche Temperaturen haben.
