# Juke 在线试听服务（CPU / RAG 版）
# 构建：docker build -f webdemo/Dockerfile -t juke-demo .
# 运行：docker run -p 5500:5500 -v /opt/soundfonts:/app/soundfonts juke-demo
FROM python:3.10-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    FLUIDSYNTH_EXE=/usr/bin/fluidsynth \
    JAZZAMB_SOUNDFONT=/app/soundfonts/GeneralUser-GS.sf2 \
    JAZZAMB_DEMO_DIR=/tmp/juke-demo \
    FFMPEG_EXE=/usr/bin/ffmpeg

RUN apt-get update && apt-get install -y --no-install-recommends \
        fluidsynth ffmpeg libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY webdemo/requirements.txt /app/webdemo/requirements.txt
RUN pip install --no-cache-dir -r /app/webdemo/requirements.txt

COPY jazzamb /app/jazzamb
COPY webdemo /app/webdemo

# SoundFont 体积 30MB，不打进镜像：运行时挂载到 /app/soundfonts
VOLUME ["/app/soundfonts"]

EXPOSE 5500

# 必须 -w 1：单次生成吃满 CPU，多 worker 只会互相拖慢
CMD ["gunicorn", "-w", "1", "--threads", "4", "--timeout", "180", \
     "-b", "0.0.0.0:5500", "webdemo.server:app"]
