Haseeba Feroz Ali
Email: haseeba2207@gmail.com
Video:https://drive.google.com/drive/folders/1wlZJtKHWmZlLz4NFEARQE3WV3pSzq6s6?usp=sharing
Run: python checker.py "C:/path/to/ridgeline_data_pack"

# Aeron Systems – Weather Network Data Quality Checker

## What this project does

This program reads an extracted assignment data-pack folder and writes `flags.csv` and `report.html` into the folder from which you run it. It supports another pack with the same folder structure; it does not contain or depend on the supplied station data being hard-coded.

## Setup (Windows PowerShell)

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that terminal and activate again.

## Run the checker

Extract the private ZIP somewhere outside this repository. The extracted folder must contain `stations.csv`, `data/`, `gps/`, and optionally `maintenance_log.md`.

```powershell
python checker.py "C:\Users\YOUR_USER\Desktop\ridgeline_data_pack"
```

Run this command while the terminal's current directory is the project root. The output files will be created/overwritten in that current directory.

## Output

- `flags.csv`: one row per detected issue, with the seven columns required by the brief.
- `report.html`: a concise, printable A4 network-health report. Open it in a browser and use Print → Save as PDF if you prefer PDF.

## Checks implemented

- Required columns and parseable timestamps.
- Duplicate logger timestamps, including whether duplicate rows disagree on sensor values.
- Missing expected 10-minute intervals across the full pack-wide date range.
- Broad physical bounds for temperature, relative humidity, station pressure, wind speed/direction, rainfall and global horizontal irradiance.
- Isolated temperature spikes that sharply differ from adjacent readings which agree with each other.
- Exceptional 10-minute rainfall totals (flagged for review, not assumed impossible).
- GPS RMC position compared with the station install register using a haversine distance.
- Logger timestamp compared with the UTC date/time inside valid GPS RMC sentences.
- Maintenance events mapped to the affected channel and retained as contextual `keep` flags.

## Interpretation and limitations

- Thresholds are screening rules, not universal climatological limits. They should be defended and tuned with domain evidence.
- `exclude` means do not use the affected observation or interval in the summary until reviewed; it does not delete source data.
- `keep` records unusual or maintenance-related context without discarding the observation.
- The checker does not fabricate replacement measurements. It does not output `correct` unless a defensible correction method is implemented.
- GPS position mismatch can mean a wrong receiver position or a wrong station-register entry; verify the physical site.
- Clock mismatch can shift every channel's time alignment. Do not shift historical timestamps without confirming the affected period.
- The report's technician ranking is a transparent triage heuristic, not an automated diagnosis. Human review is required.
- The supplied pack README says the weather values are ERA5 reanalysis and the station/hardware/maintenance scenario is fictional. Treat maintenance notes as scenario context, not independent proof of a physical sensor fault.
- Cross-station meteorological modelling, full NMEA checksum validation, calibrated sensor comparisons, and a formal uncertainty model are not implemented.

## Data privacy

The assignment pack is not included in this repository. Do not commit, publish, or share the ZIP or extracted data. The `flags.csv` and report in this starter package were generated from the supplied pack for your local review; confirm with the recruiter whether derived outputs may be made public before pushing them. If uncertain, keep the repository private until you have clarified this.

## Before submission

1. Replace the email and video placeholders in the first four lines above.
2. Review all flags and the report against the source files.
3. Complete `DECISIONS.md` in your own words, especially the real AI-error example.
4. Export your complete AI chat history into `ai_logs/`; do not invent or reconstruct logs.
5. Record your own three-minute walkthrough and update the video link.
6. Test the one-command run on a clean copy of the same-format data pack.
