# NYC Travel-Time Mode Ranker: app

A Streamlit app that ranks Citi Bike, Yellow taxi and Uber/Lyft by typical trip time between two NYC taxi zones, for weekday trips from 4 to 7 PM.

Pick a start and an end zone from the dropdowns, or click two zones on the map. The first click sets the start and the second sets the end. The app shows the fastest mode, a usual range (10th to 90th percentile) for each mode, a route map, and a "Will I make it on time?" slider.

The "Fastest from here" tab colors every taxi zone on a city map by the mode that is fastest from your start, counts how many zones each mode wins, and plots typical trip time against distance for every destination and mode.

## Run it

```
pip install streamlit pandas pydeck altair
streamlit run app.py
```

The app opens at http://localhost:8501. The map needs an internet connection.

## Files

| File | What it is |
|---|---|
| `app.py` | The app |
| `baseline_zone.csv` | Median and p10/p90 trip time for each mode and zone pair |
| `baseline_borough.csv` | The same for each borough pair (fallback) |
| `zone_lookup.csv` | Zone names and boroughs |
| `zones.geojson` | Taxi zone shapes for the map (built by `make_zone_geo.py`) |
| `background.jpg` | Page background |
| `.streamlit/config.toml` | Dark theme |

## How the predictions work

- The numbers come from the historical-median baseline: train months Jan, Apr and Jul 2025, test month Oct 2025.
- If a mode has no trips for an exact zone pair, the app estimates from the other car mode, then from distance, then from the borough pair. These cards are marked as estimates.
- If a mode never serves a zone (for example Citi Bike at JFK), it shows "no data" instead of a made-up time.
- `predict()` in `app.py` is where a trained model plugs in.

## Team 404
CS 483 Big Data Mining, UIC.
