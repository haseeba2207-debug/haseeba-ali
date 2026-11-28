"""Aeron Systems weather-network data quality checker.

Run:
    python checker.py PATH_TO_EXTRACTED_DATA_PACK

The program writes flags.csv and report.html into the current working directory.
It deliberately uses conservative rules: unusual values are flagged with evidence,
not silently repaired. It supports the folder format described in the pack README.
"""
from __future__ import annotations

import argparse
from datetime import timedelta
import html
import math
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd

FLAG_COLUMNS = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]
REQUIRED_DATA_COLUMNS = [
    "timestamp_utc", "temp_c", "rh_pct", "pressure_hpa",
    "wind_kmh", "wind_dir_deg", "rain_mm", "ghi_wm2",
]
# Broad physical/engineering bounds, not climate-normality limits.
HARD_BOUNDS = {
    "temp_c": (-50.0, 60.0),
    "rh_pct": (0.0, 100.0),
    "pressure_hpa": (500.0, 1100.0),
    "wind_kmh": (0.0, 200.0),
    "wind_dir_deg": (0.0, 360.0),
    "rain_mm": (0.0, 100.0),
    "ghi_wm2": (0.0, 1400.0),
}


def stamp(value: Any) -> str:
    if pd.isna(value):
        return ""
    return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nmea_coord(raw: str, hemisphere: str) -> float | None:
    if not raw:
        return None
    try:
        value = float(raw)
        degrees = int(value // 100)
        minutes = value - degrees * 100
        result = degrees + minutes / 60.0
        if hemisphere in ("S", "W"):
            result = -result
        return result
    except (ValueError, TypeError):
        return None


def parse_gps(path: Path) -> tuple[list[dict[str, Any]], list[float]]:
    """Parse valid RMC sentences. Return points and logger-minus-GPS time offsets."""
    points: list[dict[str, Any]] = []
    offsets: list[float] = []
    if not path.exists():
        return points, offsets
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = raw_line.split(",")
        # File format: logger timestamp,$GPRMC,time,status,lat,N/S,lon,E/W,...,date,...
        if len(parts) < 11 or parts[1] != "$GPRMC":
            continue
        logger_time = pd.to_datetime(parts[0], errors="coerce")
        if parts[3] != "A":
            continue
        lat = nmea_coord(parts[4], parts[5])
        lon = nmea_coord(parts[6], parts[7])
        if lat is not None and lon is not None:
            points.append({"logger_time": logger_time, "lat": lat, "lon": lon})
        try:
            gps_dt = pd.to_datetime(
                pd.to_datetime(parts[10] + parts[2][:6], format="%d%m%y%H%M%S")
            )
            if pd.notna(logger_time):
                offsets.append((logger_time - gps_dt).total_seconds())
        except (ValueError, TypeError):
            pass
    return points, offsets


def add_flag(flags: list[dict[str, str]], station: str, channel: str,
             start: Any, end: Any, issue: str, action: str, note: str) -> None:
    flags.append({
        "station_id": station,
        "channel": channel,
        "start_utc": stamp(start),
        "end_utc": stamp(end),
        "issue": issue,
        "action": action,
        "note": note,
    })


def add_runs(flags: list[dict[str, str]], station: str, channel: str,
             times: pd.Series, mask: pd.Series, issue: str, action: str,
             note_builder, max_gap_minutes: int = 10) -> None:
    """Create one flag per contiguous run of bad timestamps (10-minute cadence)."""
    bad = pd.DataFrame({"time": times[mask].dropna().sort_values().drop_duplicates()})
    if bad.empty:
        return
    # Build contiguous groups with Python datetime comparisons rather than
    # cumulative sums on NumPy timedelta/boolean arrays. This avoids the
    # NumPy generic-timedelta deprecation warning on some Windows installs.
    gap_limit = pd.Timedelta(minutes=int(max_gap_minutes))
    groups: list[list[pd.Timestamp]] = []
    current_group: list[pd.Timestamp] = []

    for value in bad["time"].tolist():
        current_time = pd.Timestamp(value)
        if current_group and (current_time - current_group[-1]) > gap_limit:
            groups.append(current_group)
            current_group = []
        current_group.append(current_time)

    if current_group:
        groups.append(current_group)

    for group in groups:
        start, end = group[0], group[-1]
        add_flag(flags, station, channel, start, end, issue, action,
                 note_builder(start, end, len(group)))


def read_maintenance(path: Path) -> list[tuple[str, pd.Timestamp, str]]:
    """Read dated station notes; preserve original wording as supporting context."""
    entries = []
    if not path.exists():
        return entries
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\s*(20\d\d-\d\d-\d\d)\s+(S\d{2})\s+(.*)", line)
        if m:
            entries.append((m.group(2), pd.Timestamp(m.group(1)), m.group(3).strip()))
    return entries


def analyze_pack(pack: Path) -> tuple[pd.DataFrame, list[dict[str, Any]], dict[str, Any]]:
    data_dir, gps_dir = pack / "data", pack / "gps"
    station_file = pack / "stations.csv"
    if not data_dir.is_dir() or not station_file.exists():
        raise FileNotFoundError(
            "Expected an extracted pack folder containing stations.csv, data/ and gps/."
        )
    stations = pd.read_csv(station_file)
    maintenance = read_maintenance(pack / "maintenance_log.md")
    # Establish the pack-wide observation window so a station that stops early
    # is not mistakenly treated as complete merely because its own file ends.
    pack_times = []
    for candidate in sorted(data_dir.glob("S*.csv")):
        try:
            candidate_ts = pd.to_datetime(pd.read_csv(candidate, usecols=["timestamp_utc"])["timestamp_utc"], errors="coerce").dropna()
            if not candidate_ts.empty:
                pack_times.extend([candidate_ts.min(), candidate_ts.max()])
        except Exception:
            continue
    pack_start = min(pack_times) if pack_times else None
    pack_end = max(pack_times) if pack_times else None
    flags: list[dict[str, str]] = []
    summaries: list[dict[str, Any]] = []
    expected_interval = 10

    for meta in stations.to_dict("records"):
        sid = str(meta["station_id"])
        file = data_dir / f"{sid}.csv"
        if not file.exists():
            add_flag(flags, sid, "all", "", "", "Station data file missing", "exclude",
                     f"No {file.name} file was found in the supplied data/ folder.")
            summaries.append({"station_id": sid, "name": meta.get("name", sid),
                              "rows": 0, "missing_intervals": None, "duplicate_rows": 0,
                              "range_errors": 0, "gps_distance_km": None,
                              "clock_offset_seconds": None, "status": "Investigate"})
            continue

        df = pd.read_csv(file)
        absent = [c for c in REQUIRED_DATA_COLUMNS if c not in df.columns]
        if absent:
            add_flag(flags, sid, "all", "", "", "Required columns missing", "exclude",
                     "Missing columns: " + ", ".join(absent))
            continue
        df["timestamp_utc"] = pd.to_datetime(df["timestamp_utc"], errors="coerce")
        bad_ts = df["timestamp_utc"].isna()
        if bad_ts.any():
            add_flag(flags, sid, "timestamp_utc", "", "", "Unparseable timestamps", "exclude",
                     f"{int(bad_ts.sum())} rows have timestamps that cannot be parsed as UTC.")
        df = df.dropna(subset=["timestamp_utc"]).copy()
        for c in REQUIRED_DATA_COLUMNS[1:]:
            df[c] = pd.to_numeric(df[c], errors="coerce")

        # Duplicate timestamps: keep neither silently; report the exact duplicate span.
        duplicate_mask = df["timestamp_utc"].duplicated(keep=False)
        duplicate_times = df.loc[duplicate_mask, "timestamp_utc"].drop_duplicates().sort_values()
        duplicate_extra = int(df["timestamp_utc"].duplicated(keep="first").sum())
        if not duplicate_times.empty:
            duplicate_groups = df.loc[duplicate_mask].groupby("timestamp_utc")
            conflicting_groups = 0
            for _, group in duplicate_groups:
                if any(group[c].nunique(dropna=False) > 1 for c in REQUIRED_DATA_COLUMNS[1:]):
                    conflicting_groups += 1
            detail = (f"{conflicting_groups} duplicate timestamp group(s) contain different sensor values. "
                      if conflicting_groups else "Duplicate rows repeat the same sensor values. ")
            add_flag(flags, sid, "metadata", duplicate_times.iloc[0], duplicate_times.iloc[-1],
                     "Duplicate logger timestamps", "exclude",
                     f"{duplicate_extra} extra row(s) share timestamps with another row. {detail} Do not count repeated records twice; where values conflict, resolve the time alignment before choosing a record.")

        # Missing intervals are calculated from unique timestamps and the expected cadence.
        unique_times = pd.DatetimeIndex(df["timestamp_utc"].drop_duplicates().sort_values())
        missing_times: list[pd.Timestamp] = []
        interval = int(meta.get("logger_interval_min", expected_interval) or expected_interval)
        if len(unique_times) and pack_start is not None and pack_end is not None:
            expected = pd.date_range(pack_start, pack_end, freq=f"{interval}min")
            missing_times = list(expected.difference(unique_times))
            if missing_times:
                mt = pd.Series(missing_times)
                add_runs(flags, sid, "metadata", mt, pd.Series([True] * len(mt)),
                         "Missing logger intervals", "exclude",
                         lambda a, b, n: f"{n} expected 10-minute timestamp(s) are absent between available records. These intervals have no observed value and must not be imputed without an explicit method.")

        # Hard physical bounds, grouped into contiguous runs.
        range_error_count = 0
        for channel, (low, high) in HARD_BOUNDS.items():
            values = df[channel]
            mask = values.notna() & ((values < low) | (values > high))
            range_error_count += int(mask.sum())
            if mask.any():
                add_runs(flags, sid, channel, df["timestamp_utc"], mask,
                         f"Physically out-of-range {channel}", "exclude",
                         lambda a, b, n, ch=channel, lo=low, hi=high:
                         f"{n} reading(s) fall outside the broad physical bounds [{lo:g}, {hi:g}]. These values cannot be treated as valid measurements without independent evidence.",
                         max_gap_minutes=90 if channel == "rh_pct" else 10)

        # A one-sample temperature jump that immediately returns is stronger evidence
        # of a bad sample than an isolated cold/hot value alone.
        ordered = (df.sort_values("timestamp_utc")
                     .drop_duplicates(subset=["timestamp_utc"], keep="first")
                     .reset_index(drop=True))
        prev_temp = ordered["temp_c"].shift(1)
        next_temp = ordered["temp_c"].shift(-1)
        isolated_temp_spike = (
            ordered["temp_c"].notna() & prev_temp.notna() & next_temp.notna()
            & ((ordered["temp_c"] - (prev_temp + next_temp) / 2).abs() > 15)
            & ((prev_temp - next_temp).abs() <= 5)
        )
        if isolated_temp_spike.any():
            add_runs(flags, sid, "temp_c", ordered["timestamp_utc"], isolated_temp_spike,
                     "Isolated temperature spike with immediate return", "exclude",
                     lambda a, b, n: f"{n} isolated sample(s) differ by more than 15°C from the average of the adjacent readings, while the readings before and after agree within 5°C. This pattern is more consistent with a transient sensor/data error than a sustained weather change.")

        # Very large 10-minute rainfall totals are suspicious, but not automatically impossible.
        rain_mask = df["rain_mm"].notna() & (df["rain_mm"] > 8.0)
        if rain_mask.any():
            add_runs(flags, sid, "rain_mm", df["timestamp_utc"], rain_mask,
                     "Exceptional 10-minute rainfall accumulation", "exclude",
                     lambda a, b, n: f"{n} interval(s) exceed 8 mm in 10 minutes. Check the gauge for blockage/release or a genuine extreme event; maintenance notes should be consulted before accepting the total.")

        # GPS position compared with the install-sheet coordinates.
        gps_points, offsets = parse_gps(gps_dir / f"{sid}.nmea")
        gps_distance = None
        if gps_points:
            lat_med = float(pd.Series([p["lat"] for p in gps_points]).median())
            lon_med = float(pd.Series([p["lon"] for p in gps_points]).median())
            gps_distance = haversine_km(float(meta["lat"]), float(meta["lon"]), lat_med, lon_med)
            if gps_distance > 1.0:
                gps_times = [p["logger_time"] for p in gps_points if pd.notna(p["logger_time"])]
                add_flag(flags, sid, "metadata", min(gps_times) if gps_times else df.timestamp_utc.min(),
                         max(gps_times) if gps_times else df.timestamp_utc.max(),
                         "GPS position disagrees with station register", "exclude",
                         f"Median valid GPS position is {gps_distance:.1f} km from stations.csv coordinates. Confirm the physical site and correct either the install record or receiver configuration before using this station in spatial summaries.")

        # Compare logger timestamp with date/time inside valid GPS RMC sentences.
        clock_median = float(pd.Series(offsets).median()) if offsets else None
        if offsets:
            off = pd.Series(offsets)
            large = off.abs() > 300
            if large.any():
                clock_median = float(off[large].median())  # more than five minutes
            if large.any():
                affected = [gps_points[i]["logger_time"] for i in range(min(len(gps_points), len(off))) if i < len(large) and bool(large.iloc[i]) and pd.notna(gps_points[i]["logger_time"])]
                # The point list and offsets can differ only for malformed coordinates; use all point times if needed.
                start = min(affected) if affected else df.timestamp_utc.min()
                end = max(affected) if affected else df.timestamp_utc.max()
                offset_median = float(off[large].median())
                add_flag(flags, sid, "metadata", start, end,
                         "Logger clock disagrees with GPS UTC", "exclude",
                         f"Valid GPS RMC sentences show a median logger-minus-GPS offset of {offset_median/3600:.1f} hours in the affected period. Verify the logger clock/time-zone setting before using timestamps for climate comparisons.")

        # Maintenance entries that directly affect a measured channel are retained as context.
        for msid, day, note in maintenance:
            if msid != sid:
                continue
            low_note = note.lower()
            channel = None
            issue = None
            if "pressure board" in low_note or "pressure sensor" in low_note:
                channel, issue = "pressure_hpa", "Pressure hardware changed; calibration unconfirmed"
            elif "anemometer" in low_note:
                channel, issue = "wind_kmh", "Anemometer replaced; comparability unconfirmed"
            elif "rain gauge" in low_note:
                channel, issue = "rain_mm", "Rain gauge maintenance event"
            elif "humidity" in low_note:
                channel, issue = "rh_pct", "Humidity concern recorded in maintenance log"
            elif "radiation shield" in low_note:
                channel, issue = "temp_c", "Radiation-shield maintenance recorded"
            elif "solar panel" in low_note:
                channel, issue = "ghi_wm2", "Solar-panel maintenance recorded"
            elif "battery" in low_note or "logger rebooted" in low_note:
                channel, issue = "metadata", "Battery replacement/logger reboot recorded"
            if channel:
                # Use a standard-library datetime for the end-of-day offset so
                # NumPy does not need to implicitly convert a generic timedelta.
                maintenance_day = pd.Timestamp(day).to_pydatetime()
                maintenance_end = maintenance_day + timedelta(hours=23, minutes=50)
                add_flag(flags, sid, channel, maintenance_day, maintenance_end, issue, "keep",
                         f"Maintenance note ({day.date()}; exact time not recorded): {note} Preserve the observation, but review the affected channel or logger configuration around this intervention.")

        # Data completeness and status metrics.
        expected_count = 0
        if len(unique_times) and pack_start is not None and pack_end is not None:
            expected_count = len(pd.date_range(pack_start, pack_end, freq=f"{interval}min"))
        missing_count = len(missing_times)
        severe = (gps_distance is not None and gps_distance > 1.0) or any(abs(x) > 300 for x in offsets)
        if severe or range_error_count > 0 or duplicate_extra > 0 or missing_count > 0:
            status = "Investigate" if severe or range_error_count > 20 or duplicate_extra > 50 else "Use with caution"
        else:
            status = "Suitable on automated checks"
        summaries.append({
            "station_id": sid, "name": str(meta.get("name", sid)), "rows": len(df),
            "missing_intervals": missing_count, "duplicate_rows": duplicate_extra,
            "range_errors": range_error_count, "gps_distance_km": gps_distance,
            "clock_offset_seconds": clock_median, "status": status,
        })

    flags_df = pd.DataFrame(flags, columns=FLAG_COLUMNS)
    if not flags_df.empty:
        flags_df = flags_df.sort_values(["station_id", "start_utc", "channel"], na_position="last")
    return flags_df, summaries, {"maintenance_count": len(maintenance), "station_count": len(stations)}


def make_report(summaries: list[dict[str, Any]], flags: pd.DataFrame, output: Path) -> None:
    # Transparent prioritisation: clock integrity and site-location mismatch affect many downstream uses.
    scores = {}
    for s in summaries:
        score = 0
        # A large clock error affects the time alignment of every channel; site
        # mismatch affects spatial attribution. Both outrank individual bad samples.
        if s["clock_offset_seconds"] is not None and abs(s["clock_offset_seconds"]) > 300:
            score += 20
        if s["gps_distance_km"] is not None and s["gps_distance_km"] > 1:
            score += 12
        score += min(int(s["range_errors"] or 0), 100) / 25
        score += min(int(s["duplicate_rows"] or 0), 200) / 100
        score += min(int(s["missing_intervals"] or 0), 200) / 100
        scores[s["station_id"]] = score
    ranked = sorted(summaries, key=lambda x: scores.get(x["station_id"], 0), reverse=True)
    recommended = ranked[0] if ranked else None
    second = ranked[1] if len(ranked) > 1 else None

    rows = []
    for s in summaries:
        gps = "—" if s["gps_distance_km"] is None else f"{s['gps_distance_km']:.1f} km"
        rows.append(
            "<tr>" +
            f"<td><b>{html.escape(s['station_id'])}</b><br><small>{html.escape(s['name'])}</small></td>" +
            f"<td>{html.escape(str(s['status']))}</td>" +
            f"<td>{s['rows']:,}</td><td>{s['missing_intervals']}</td>" +
            f"<td>{s['duplicate_rows']}</td><td>{s['range_errors']}</td><td>{gps}</td>" +
            f"<td>{'—' if s['clock_offset_seconds'] is None else f"{s['clock_offset_seconds']/3600:.1f} h"}</td></tr>"
        )
    # Keep the coordinator report within two A4 pages. Full detail remains in flags.csv.
    flag_rows = []
    if not flags.empty:
        priority_flags = flags[flags["action"].isin(["exclude", "correct"])].head(8)
        if priority_flags.empty:
            priority_flags = flags.head(8)
        for _, f in priority_flags.iterrows():
            cells = [f["station_id"], f["channel"], f["start_utc"], f["issue"], f["action"]]
            flag_rows.append("<tr>" + "".join(
                f"<td>{html.escape(str(value))}</td>" for value in cells
            ) + "</tr>")
    flag_table = "".join(flag_rows) if flag_rows else '<tr><td colspan="5">No flags generated.</td></tr>'
    rec_text = "No station recommendation could be calculated."
    if recommended:
        rec_text = (f"<b>{html.escape(recommended['station_id'])} – {html.escape(recommended['name'])}</b> "
                    f"is the first station to inspect under the transparent scoring rule (score {scores[recommended['station_id']]:.1f}).")
        if second:
            rec_text += (f" The second-priority station is <b>{html.escape(second['station_id'])}</b> "
                         f"(score {scores[second['station_id']]:.1f}).")
    total_flags = len(flags)
    body = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ridgeline Network Health Report</title>
<style>
@page{{size:A4;margin:14mm}}*{{box-sizing:border-box}}body{{font-family:Arial,Helvetica,sans-serif;color:#17212b;margin:0;background:#fff;line-height:1.4}}
main{{max-width:1000px;margin:0 auto;padding:24px}}.eyebrow{{letter-spacing:2px;color:#536477;font-size:11px;font-weight:bold}}h1{{font-size:28px;margin:6px 0}}h2{{font-size:16px;margin:20px 0 8px;border-bottom:1px solid #d7dee5;padding-bottom:6px}}
.sub{{color:#536477;font-size:12px}}.metrics{{display:flex;gap:10px;margin:16px 0}}.metric{{flex:1;border:1px solid #d7dee5;padding:12px;border-radius:8px}}.metric strong{{display:block;font-size:24px}}.metric span{{font-size:11px;color:#536477}}
.callout{{border-left:4px solid #176b87;background:#f1f7f9;padding:12px 14px;margin:12px 0}}table{{width:100%;border-collapse:collapse;font-size:10px}}th,td{{border-bottom:1px solid #e1e6eb;text-align:left;padding:7px 6px;vertical-align:top}}th{{background:#f3f6f8;font-size:9px;text-transform:uppercase;letter-spacing:.5px}}small{{color:#607080}}.note{{font-size:10px;color:#536477}}.flags td{{max-width:210px;overflow-wrap:anywhere}}.pill{{font-weight:bold}}footer{{margin-top:18px;padding-top:8px;border-top:1px solid #d7dee5;color:#657483;font-size:9px}}
@media print{{main{{padding:0}}h2{{break-after:avoid}}tr{{break-inside:avoid}}}}
</style></head><body><main>
<div class="eyebrow">AERON SYSTEMS · RIDGELINE SCHOOLS WEATHER NETWORK</div>
<h1>Network health report</h1><div class="sub">Assessment period: supplied six-week data pack · 10-minute logger interval · timestamps treated as UTC</div>
<div class="metrics"><div class="metric"><strong>{len(summaries)}</strong><span>stations assessed</span></div><div class="metric"><strong>{total_flags}</strong><span>review flags generated</span></div><div class="metric"><strong>{sum(int(s['missing_intervals'] or 0) for s in summaries):,}</strong><span>missing time intervals</span></div></div>
<h2>1. Which data should enter the spring summary?</h2>
<p>Do not treat the whole network as uniformly reliable. The table below separates automated integrity checks from a final scientific approval. Stations marked <b>Investigate</b> should not be used without resolving the listed issue. “Suitable on automated checks” is not a guarantee that every observation is correct.</p>
<table><thead><tr><th>Station</th><th>Assessment</th><th>Rows</th><th>Missing intervals</th><th>Duplicate rows</th><th>Out-of-range readings</th><th>GPS vs register</th><th>Logger/GPS offset</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<h2>2. Where should the technician go?</h2>
<div class="callout">{rec_text}<br><span class="note">Priority score weights clock disagreement (20), GPS/site mismatch (12), physical-range errors, duplicate rows and missing intervals. It is a triage aid, not a scientific truth score.</span></div>
<p><b>First checks during the visit:</b> verify the logger clock against an independent UTC reference and the GPS receiver; inspect the logger time-zone/RTC and battery backup; preserve the raw logger file; then confirm a fresh record is written at the expected 10-minute interval. Do not silently shift historical timestamps until the offset and affected period are confirmed.</p>
<p><b>Second priority:</b> {html.escape(second['station_id'] + ' – ' + second['name']) if second else 'Not available'}. Recheck the strongest remaining site/sensor issue after the first visit.</p>
<h2>3. Priority flags to review</h2>
<p class="note">Selected high-priority items are shown below. The companion flags.csv contains every flag, exact end times and the full evidence note. “Exclude” means withhold the affected observation/interval pending review; “keep” preserves an unusual observation with context. No values are silently corrected.</p>
<table class="flags"><thead><tr><th>Station</th><th>Channel</th><th>Start UTC</th><th>Issue</th><th>Action</th></tr></thead><tbody>{flag_table}</tbody></table>
<footer>Prepared from the supplied data pack. Automated checks use broad physical bounds and metadata comparisons. Weather extremes may be genuine; confirm with independent observations before final exclusion. Original source data must remain private.</footer>
</main></body></html>"""
    output.write_text(body, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check weather station data quality.")
    parser.add_argument("data_pack", help="Path to extracted pack folder (contains data/, gps/, stations.csv)")
    args = parser.parse_args()
    pack = Path(args.data_pack).expanduser().resolve()
    try:
        flags, summaries, _ = analyze_pack(pack)
        flags.to_csv(Path.cwd() / "flags.csv", index=False)
        make_report(summaries, flags, Path.cwd() / "report.html")
        print(f"Checked {len(summaries)} station(s) in: {pack}")
        print(f"Wrote {len(flags)} flag(s) to: {Path.cwd() / 'flags.csv'}")
        print(f"Wrote network report to: {Path.cwd() / 'report.html'}")
        print("Review the flags and report before submission; automated findings require human judgement.")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
