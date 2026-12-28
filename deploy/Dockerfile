FROM mirror.gcr.io/library/python:3.12-slim AS base
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tzdata && rm -rf /var/lib/apt/lists/* && useradd -u 1000 -m ticket
WORKDIR /srv/ticket
COPY deploy/requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Seoul TICKET_FFMPEG=/usr/bin/ffmpeg TICKET_PUBLIC=1 TICKET_DATA=/data TICKET_THREADS=4
ENTRYPOINT ["python"]

# 무거운 서버: 영상 분석, 사람 오리기, 가사 듣기
FROM base AS heavy
COPY deploy/requirements-heavy.txt deploy/models.py /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements-heavy.txt && python /tmp/models.py models
COPY . .
RUN python -m compileall -q app
USER ticket

# 가벼운 서버: 화면, 티켓, 공연 추천
FROM base AS light
COPY . .
RUN python -m compileall -q app
USER ticket
CMD ["-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--forwarded-allow-ips", "*", "--log-level", "warning"]
