from html import escape
from pathlib import Path
def render_svg(model,output):
 output=Path(output); width=1400; top=110; bottom=90; x=700; plot=max(900,300+len(model.events)*34); height=top+plot+bottom; max_km=max(model.main_length_km,.001); y=lambda km:top+plot*(1-km/max_km)
 out=['<?xml version="1.0" encoding="UTF-8"?>',f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">','<rect width="100%" height="100%" fill="white"/>','<style>text{font-family:sans-serif;fill:#111}.river{stroke:#1769aa;stroke-width:10}.event-dot{fill:white;stroke:#111;stroke-width:2}</style>',f'<text x="60" y="48" font-size="28" font-weight="bold">{escape(model.name)}</text>',f'<line class="river" x1="{x}" y1="{y(0):.2f}" x2="{x}" y2="{y(model.main_length_km):.2f}"/>']
 for e in model.events:
  yy=y(e.km); out += [f'<circle class="event-dot" cx="{x}" cy="{yy:.2f}" r="5"/>',f'<text x="{x+20}" y="{yy+5:.2f}" font-size="13">{e.km:.1f} km — {escape(e.label)}</text>']
 out.append('</svg>'); output.parent.mkdir(parents=True,exist_ok=True); output.write_text('\n'.join(out),encoding='utf-8'); return output
