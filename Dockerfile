FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
ENV SOL_BUILD=/solbuild

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash ca-certificates curl cpio console-setup dosfstools e2fsprogs \
    fdisk gzip kbd kmod libgomp1 libstdc++6 locales mtools ncurses-base \
    python3 tar util-linux zstd binutils \
    && locale-gen C.UTF-8 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY . /src

# Build either PROFILE=cpu (default) or PROFILE=cuda.
# Usage:
#   docker build -t solos-builder .
#   docker run --rm -e PROFILE=cuda -v "$PWD/out:/src/out" solos-builder
CMD ["bash", "-lc", "bash prepare.sh && bash model.sh qwen2.5-0.5b && bash scripts/release.sh"]
