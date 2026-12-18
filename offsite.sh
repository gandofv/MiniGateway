#!/bin/sh
# Run on the Docker host with an existing, verified SSH destination.
set -eu
umask 077
: "${BACKUP_HOST:?Set BACKUP_HOST to an SSH config alias}"
: "${BACKUP_PATH:?Set BACKUP_PATH to an existing remote directory}"
case "$BACKUP_HOST" in -*|*[!A-Za-z0-9_.-]*) exit 2;; esac
case "$BACKUP_PATH" in /*) ;; *) exit 2;; esac
case "$BACKUP_PATH" in *[!A-Za-z0-9_./-]*) exit 2;; esac
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
file=$(docker compose exec -T snapshots python backup.py)
name=$(basename "$file")
docker compose cp "snapshots:$file" "$work/$name"
scp -o StrictHostKeyChecking=yes -o BatchMode=yes "$work/$name" "$BACKUP_HOST:$BACKUP_PATH/$name"
