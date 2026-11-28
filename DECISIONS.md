# DECISIONS

This draft is grounded in the supplied pack and the generated flags. Read the original CSV/NMEA rows yourself and edit the wording so you can explain every decision in an interview. The AI-error section must use a real quote from your own chat export; do not invent one.

## 1. The visit

I recommend visiting **S06 – South Hills Fire Station** first. The highest-impact issue is the logger clock: valid GPS RMC timestamps indicate a median logger-minus-GPS offset of **−6 hours** from **24 March 2025 11:00 to 11 April 2025 17:00**. This affects the time alignment of every weather channel, not just one sensor. The same station also has **36 extra duplicate rows across 36 timestamp groups** on 24 March, with conflicting sensor values, and **36 expected intervals missing** at the end of the period.

In the one-hour visit, I would first compare the logger clock with a trusted UTC clock and the GPS receiver, then inspect the logger's time-zone/RTC settings and battery backup. I would preserve a copy of the raw logger file and configuration before changing anything. Next I would confirm whether the 24 March duplicate burst coincides with the battery replacement/reboot noted in the maintenance log, and verify that new records resume at the expected 10-minute cadence. I would not bulk-shift historical timestamps until the exact offset and start/end of the affected period were confirmed.

The second-priority station is **S05 – Eastside Rec Centre**. Its GPS position is a median **20.5 km** from the install-register coordinates, and it has **451 humidity readings outside 0–100%**. S06 takes priority because a six-hour clock error corrupts temporal alignment across all channels and is accompanied by a duplicate burst around a documented reboot. S05 remains a serious follow-up because both its spatial attribution and humidity channel need review.

## 2. My least certain call

The least certain call is the S04 rainfall flag for **2 April 2025, 16:10–16:30 UTC**, classified `exclude` because three 10-minute intervals exceed **8 mm**. Evidence supporting review is the unusually large interval totals and the maintenance note that the rain-gauge funnel contained leaves and part of a bird nest and was cleaned around 10:00. Evidence against automatic exclusion is that a short, intense rainfall event is possible, and the note does not establish that the gauge was blocked at 16:10. The single most useful additional evidence would be an independent nearby calibrated rain-gauge record for that time window (or equivalent radar precipitation evidence) to distinguish real rainfall from a delayed gauge release.

## 3. Where the AI was wrong

**Complete this section yourself using an actual ChatGPT/Gemini/Copilot conversation from this assignment.** Paste one short incorrect suggestion verbatim, explain the test or source-file evidence that disproved it, and state what you changed. The assignment explicitly asks for a real example, so a fabricated quote would be misleading. Export the full conversation into `ai_logs/`.

## 4. Next year: 500 stations

I would add schema/version validation, station-specific expected cadence, automated GPS/clock drift monitoring, duplicate and missing-interval detection, severity levels, deduplication of repeated alerts, a review queue, and an auditable history of every human decision. I would drop low-value one-off spike alerts unless they have supporting evidence, because genuine weather can be extreme. I would refuse to automate permanent exclusion or correction of unusual climate events, site relocation decisions, and sensor recalibration without human approval and traceable evidence.

## 5. By hand: solar noon at S04 on 20 March 2025

The S04 longitude in `stations.csv` is **105.146° W**, or **−105.146°**. Approximate equation of time on 20 March is **−8.2 minutes**. Using longitude positive east:

Apparent solar time = UTC + (4 × longitude) + equation of time.

At solar noon, apparent solar time is 12:00, so:

UTC = 12:00 − (4 × −105.146 min) − (−8.2 min)

UTC = 12:00 + 420.6 min + 8.2 min ≈ **19:09 UTC**.

This is a reasonableness check for the timing of S04's daily sunlight peak (`ghi_wm2`). Clouds, terrain and the sensor's surroundings can flatten or shift the observed peak, so solar noon is not proof that a particular irradiance value is correct.
