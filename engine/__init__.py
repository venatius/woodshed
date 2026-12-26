"""Woodshed: turns a recording into a guitar part you can practise."""
import sys

# Local only: keep OpenVINO's usage reporting from loading. It falls back to its own do-nothing version.
sys.modules.setdefault("openvino_telemetry", None)
