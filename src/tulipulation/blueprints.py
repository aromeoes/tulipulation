"""Blueprints DimOS discovers (entry points `dimos.blueprints`)."""

from tulipulation import host
from tulipulation.generator import build
from tulipulation.project import load_active

host.report_only()

#: The open project's blueprint: `dimos run tulipulation.project`.
project = build(load_active())
