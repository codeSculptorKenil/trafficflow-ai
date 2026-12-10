# TrafficFlow AI model evaluation

The selected model estimates the vehicle count for a supplied hour and weather scenario at the westbound I-94 ATR 301 sensor. It starts with the historical median for the hour and weekday across three neighboring calendar months. Huber-loss gradient-boosted trees estimate a correction using calendar and weather features. The seasonal profile uses only records in the fitting period. For six major holidays the profile uses Sunday as the reference day, and the trees can adjust that estimate. The evaluation uses observed weather from the same hour as each recorded traffic count. An operational forecast would need weather information available at prediction time.

## Review of the five inputs

| File | Finding |
| --- | --- |
| INFT41000_Project_Proposal_Defence_Instructions.pdf | The professor's handout describes a 5–7 minute proposal defence focused on the idea, the five-week roadmap and feasibility. Slides and a written report are optional for the defence. |
| project proposal-2.pdf | The team's submitted plan defines a single-road, weather-conditioned demonstration. The accuracy target is a reduction of at least 15% in MAE relative to the average for the same hour and weekday. The plan also calls for a protected API, a dashboard, historical replay and measurable operational performance. |
| EDA_Metro_Traffic.ipynb | The EDA identified repeat weather observations, impossible readings, a roughly 307-day outage, and strong hourly, weekly and holiday patterns. Its interpolated hourly series was useful for exploration. Training uses observed hours and leaves gaps empty. |
| TrafficFlow_AI_Model.ipynb | The core notebook trains an hour-by-weekday baseline, linear regression, random forest and gradient boosting. It reaches in-memory sanity checks, but those checks leave isolated reload and held-out accuracy unverified. |
| TrafficFlow_AI_Model_Extended.ipynb | The extended notebook adds export, API schema and packaging. The served model is explicitly a placeholder baseline, and the evaluation section contains unfinished cells. Both notebooks use the same model configurations. |

## Data and split

The local original CSV contains 48,204 rows with 7,629 repeat timestamps, including 17 exact duplicates. The loader uses the first weather record for each hour and checks for conflicting target values. No target conflicts were present in this dataset. It drops 11 hours with out-of-range weather values and propagates the holiday flag over the corresponding local calendar day. The raw series is missing 11,976 hourly timestamps. Training avoids gap-filling, lag features and whole-series interpolation.

Selection used 29,634 hours before July 2017 for fitting and 8,726 hours from July 2017 through June 2018 for validation. Each candidate used the same cleaned data. The comparison row for the original gradient boosting configuration reconstructs the notebook settings and feature set using this pipeline's cleaning and rounding. It should be read as a controlled reimplementation.

| Model | Validation MAE |
| --- | ---: |
| Hour-by-weekday average | 289.0 |
| Linear regression | 616.2 |
| Random forest | 345.4 |
| Rebuilt notebook gradient boosting | 249.7 |
| Gradient boosting with added calendar features | 231.0 |
| Previous release, gradient boosting with calendar features and Huber loss | 221.3 |
| Seasonal median plus shallow boosted correction | 217.9 |
| Seasonal median plus depth-five boosted correction | **215.9** |

After selection, the champion and notebook comparator were refit on all 38,360 pre-July-2018 hours. The model family and settings were frozen before evaluating the two later windows.

## Held-out results

MAE and RMSE are in vehicles per hour. The notebook and champion columns show MAE / RMSE.

| Period | Hours | Hour-by-weekday | Rebuilt notebook GB | Champion | Champion MAE gain vs baseline |
| --- | ---: | ---: | ---: | ---: | ---: |
| Test, July 1 to August 14, 2018 | 1,077 | 215.1 / 437.9 | 177.2 / 261.2 | **131.4 / 196.3** | **38.9%** |
| Replay, August 15 to September 30, 2018 | 1,127 | 226.8 / 374.5 | 187.0 / 267.7 | **169.6 / 248.1** | **25.2%** |

## Comparison with the prior release

| Evaluation period | Hours | Prior MAE | New MAE | Prior RMSE | New RMSE | Prior R² | New R² |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Earlier rolling check, July 2016–June 2017 | 8,677 | 288.79 | 280.25 | 464.73 | 447.19 | 0.9419 | 0.9462 |
| Selection window, July 2017–June 2018 | 8,726 | 221.35 | 215.89 | 381.97 | 373.51 | 0.9632 | 0.9648 |
| Test | 1,077 | 139.88 | 131.36 | 209.85 | 196.29 | 0.9875 | 0.9891 |
| Replay | 1,127 | 178.13 | 169.57 | 270.42 | 248.07 | 0.9810 | 0.9840 |

The earlier check fitted each model on the 20,957 observations before July 2016. On the 2018 test and replay periods, the new release lowered MAE relative to its predecessor by 6.1% and 4.8%. Test rush-hour, overnight and holiday MAE were 188.0, 46.5 and 186.1. Replay MAE for those groups was 228.5, 60.8 and 162.5. The holiday slices have only 24 and 47 observations, respectively.

Both later windows had already been examined during the original release. Candidate selection for this update used earlier data. A paired bootstrap resampling whole days (5,000 draws per window, seed 42) gave approximate 95% intervals of 2.6 to 16.4 vehicles/hour for test MAE reduction and −5.1 to 25.8 for replay. The replay interval spans zero. These historical comparisons leave performance on new traffic and forecast weather unverified.

## Release verification

- The compressed artifact is 99,319 bytes. Its inference code uses the Python standard library.
- All 2,204 test and replay predictions from the portable artifact matched scikit-learn after integer rounding.
- Six service tests passed. All 1,127 labelled replay scenarios passed through the FastAPI application in-process with the expected prediction and version.
- The fixed example in `sample.json` gives 6,131 vehicles/hour with model version `seasonal_residual_fine-96c8640a02be`. A running API loads the new release after restart.
- The previous release's 3.3 ms loopback p95 is a historical measurement. New-release network and cloud latency have yet to be measured.

Dataset credit: John Hogue, Metro Interstate Traffic Volume, UCI Machine Learning Repository, [dataset DOI and license](https://doi.org/10.24432/c5x60b).
