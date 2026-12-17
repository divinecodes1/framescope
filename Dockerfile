FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[postgres]"
ENV FRAMESCOPE_DB=postgresql+psycopg://framescope:framescope@db:5432/framescope
EXPOSE 8000
CMD ["uvicorn", "framescope.api:app", "--host", "0.0.0.0", "--port", "8000"]
