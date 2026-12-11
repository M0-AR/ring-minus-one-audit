FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        bash \
        build-essential \
        busybox-static \
        ca-certificates \
        cpio \
        curl \
        gcc \
        git \
        make \
        nasm \
        qemu-system-x86 \
        xz-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /audit
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    PIP_DEFAULT_TIMEOUT=300 PIP_RETRIES=20 pip install -r requirements.txt

COPY . .
ENTRYPOINT ["python", "-m"]
