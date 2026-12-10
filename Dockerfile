FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --create-home --uid 10001 app
COPY service/ service/

FROM base AS api
COPY requirements-api.txt api.py ./
RUN pip install --no-cache-dir -r requirements-api.txt
USER app
EXPOSE 8000
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS dashboard
COPY requirements-dashboard.txt dashboard.py dashboard.css scenario_context.py station_history.csv.gz client.py ./
COPY .streamlit/ .streamlit/
RUN pip install --no-cache-dir -r requirements-dashboard.txt
USER app
EXPOSE 8501
CMD ["streamlit", "run", "dashboard.py", "--server.address", "0.0.0.0", "--server.headless", "true", "--browser.gatherUsageStats", "false"]
