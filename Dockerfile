FROM rocker/r-ver:4.6.2

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    build-essential \
    libsqlite3-dev \
    && rm -rf /var/lib/apt/lists/*

RUN Rscript -e "install.packages(c('DBI', 'RSQLite', 'dplyr', 'lubridate', 'rsample'), repos='https://cloud.r-project.org')"

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN uv python install 3.11
RUN uv venv --python 3.11 /opt/venv

ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1
ENV TZ=America/New_York

COPY requirements.txt .

RUN uv pip install --only-binary=:all: -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "backend.server:app", "--host", "0.0.0.0", "--port", "8000"]