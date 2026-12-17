FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ngspice \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY cryptc_sim ./cryptc_sim
COPY evaluation ./evaluation

VOLUME /results
ENV CRYPTC_RESULTS=/results
ENTRYPOINT ["python", "-u", "-m", "cryptc_sim"]
CMD ["run"]
