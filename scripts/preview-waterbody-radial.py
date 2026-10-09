#!/usr/bin/env python3
"""Render the radial prototype from a compact, evidenced connection fixture."""
import argparse
import json
from pathlib import Path

from riverfahrplan.waterbody_radial import render_radial

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--input', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--primary-outflow')
parser.add_argument('--standalone', action='store_true', help='Überschrift nur in der Standalone-Ausgabe anzeigen')
args = parser.parse_args()
data = json.loads(args.input.read_text(encoding='utf-8'))
svg = render_radial(data, args.primary_outflow or data.get('primary_outflow'), embedded=not args.standalone)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(svg, encoding='utf-8')
print(args.output)
