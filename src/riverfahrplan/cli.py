import argparse
from pathlib import Path
from .pipeline import load_dataset_file,load_osm_data,process,write_dataset_file
DEFAULT_WIKIDATA_ID="Q445057"
def project_root(): return Path(__file__).resolve().parents[2]
def make_parser():
 p=argparse.ArgumentParser(description="OSM-Flusssystem als eigenständigen SVG-Fahrplan erzeugen"); p.add_argument("wikidata_id",nargs="?",default=DEFAULT_WIKIDATA_ID); p.add_argument("--queries",type=Path,default=project_root()/"queries"); p.add_argument("--cache-dir",type=Path,default=project_root()/"cache"); p.add_argument("--no-cache",action="store_true"); p.add_argument("--refresh-cache",action="store_true"); p.add_argument("--input-json",type=Path); p.add_argument("--save-osm-json",type=Path); p.add_argument("--json-output",type=Path,default=Path("river.json")); p.add_argument("--svg-output",type=Path,default=Path("river.svg")); p.add_argument("--quiet",action="store_true",help="Statusmeldungen unterdrücken"); p.add_argument("--debug",action="store_true",help="OSM-Node-/Way-IDs im SVG anzeigen"); return p
def main():
 args=make_parser().parse_args()
 def progress(message):
  if not args.quiet: print(message,flush=True)
 try:
  progress(f"Fluss: {args.wikidata_id}"); dataset=load_dataset_file(args.input_json,progress=progress) if args.input_json else load_osm_data(args.wikidata_id,args.queries,args.cache_dir,not args.no_cache,args.refresh_cache,progress=progress)
  if args.save_osm_json: write_dataset_file(dataset,args.save_osm_json,progress=progress)
  model=process(args.wikidata_id,dataset,args.json_output,args.svg_output,progress=progress,debug=args.debug); print(f"Fertig: {model.name} ({model.wikidata_id}), {model.main_length_km:.1f} km Hauptlauf\nRiver-JSON: {args.json_output.resolve()}\nSVG: {args.svg_output.resolve()}",flush=True); return 0
 except KeyboardInterrupt: print("\nAbgebrochen.",flush=True); return 130
 except Exception as exc: print(f"Fehler: {exc}",flush=True); return 1
if __name__=="__main__": raise SystemExit(main())
