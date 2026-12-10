# TrafficFlow AI

A reproducible scikit-learn pipeline, a versioned inference artifact, a FastAPI backend, and a Streamlit dashboard for weather-conditioned hourly traffic estimates on I-94 westbound. See [evaluation](EVALUATION.md) for the review of all five project files, comparison with the team's model and interpretation of results.

## Run the complete service

Python 3.13, from this project directory:

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-api.txt -r requirements-dashboard.txt
python -m uvicorn api:app --host 127.0.0.1 --port 8000
```

In a second terminal in the same directory:

```sh
source .venv/bin/activate
python -m streamlit run dashboard.py --server.address 127.0.0.1
```

Open [the dashboard](http://127.0.0.1:8501) or [the API documentation](http://127.0.0.1:8000/docs). The dashboard calls the prediction endpoint server-side. Try the sample directly:

```sh
curl -sS http://127.0.0.1:8000/healthz
curl -sS http://127.0.0.1:8000/predict \
  -H 'Content-Type: application/json' --data-binary @sample.json
```

The date and hour use the dataset's local time basis. The API accepts Celsius, rain and snow in millimeters per hour, cloud cover as a percentage, a supported weather category and a holiday name. The minimum request includes date, hour and temperature. Optional values default to no precipitation, 50% cloud cover, Clear and the string `None`. Supply the desired target hour directly, including when estimating next-hour traffic. The dashboard opens at the current hour in Minneapolis. For a recorded timestamp it uses the corresponding weather. Otherwise it suggests a representative observation for the month and hour. You can edit conditions or opt into an hourly forecast for today and the next six local dates. Forecasts use a nearby grid point, with snowfall depth converted from cm to mm. The class demo uses Open-Meteo’s non-commercial endpoint. [Weather documentation](https://open-meteo.com/en/docs) · [Provider terms](https://open-meteo.com/en/terms)

The context cards summarize the cleaned station counts from 2012–2018 by calendar month, weekday and hour. “Explore” compares other hours within two hours on the same day. To regenerate the bundled history after a dataset update, run `python build_context.py "/path/to/Metro_Interstate_Traffic_Volume.csv"` with the training environment. Restart the dashboard to refresh its data cache. Dataset credit: John Hogue, Metro Interstate Traffic Volume, UCI, CC BY 4.0. [Dataset and license](https://doi.org/10.24432/c5x60b)

Docker users can alternatively run `docker compose up --build`. The dashboard is bound to loopback, and the API is reachable only through the Compose network. The FastAPI service assumes a trusted caller. For a shared service, expose the IAM-protected AWS route or place the containers behind authenticated ingress.

## Train and verify

The repository includes the trained release. Use the team's original UCI-format CSV to reproduce it:

```sh
python -m pip install -r requirements-train.txt
python train.py "/path/to/Metro_Interstate_Traffic_Volume.csv"
python -m unittest discover -s tests -v
python check_endpoint.py --local --rate 5 --seconds 5 --replay
```

Training writes `metrics.json`, `historical_replay.csv` and `service/model.json.gz`. Rebuild or restart the running API after retraining so its cached model matches the new release. Compare the dataset SHA-256 and model version when reproducing results. Review the test and replay metrics before promoting a new release. The release ID includes a hash of the exported model. The model file and metrics should be kept together. For rollback, restore a previous known-good pair, restart or redeploy, then verify the health response and one sample prediction.

## Files

| File | Purpose |
| --- | --- |
| `train.py` | Data audit, model selection, chronological evaluation and model export |
| `service/model.py` | Shared features, input validation and portable inference |
| `api.py` and `service/handler.py` | FastAPI entry point and AWS Lambda adapter |
| `dashboard.py` and `client.py` | Streamlit app and HTTP client with optional AWS signing |
| `metrics.json` and `historical_replay.csv` | Evaluation metrics and later labels with predictions |
| `Dockerfile` and `compose.yaml` | Local service containers |
| [AWS runbook](AWS.md) | Step-by-step AWS deployment for both the model API and the hosted dashboard |
