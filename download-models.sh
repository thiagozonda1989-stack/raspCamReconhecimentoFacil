#!/usr/bin/env bash
set -euo pipefail
target=${1:-models}
script_dir=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$target"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
root=https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models
for entry in face_detection_yunet/face_detection_yunet_2023mar.onnx face_recognition_sface/face_recognition_sface_2021dec.onnx; do
  name=${entry##*/}
  curl --fail --location --retry 2 --silent --show-error "$root/$entry" -o "$tmp/$name"
done
(cd "$tmp" && sha256sum -c "$script_dir/models.sha256")
install -m 0644 "$tmp/"*.onnx "$target/"
