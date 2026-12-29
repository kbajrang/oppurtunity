#!/bin/sh
set -eu

document_path="${WEBMAP_DOCUMENT_STORAGE:-/data/document_storage}"
mkdir -p "$document_path"

if [ "$(id -u)" -eq 0 ]; then
  chown webmap:webmap /data "$document_path"
  exec gosu webmap "$@"
fi

exec "$@"
