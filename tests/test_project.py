import json
from pathlib import Path
from riverfahrplan.cache import JsonCache
from riverfahrplan.query_loader import QueryLoader
from riverfahrplan.pipeline import load_dataset_file,process
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
FIXTURE=Path(__file__).parent/"fixtures"/"simple_river.json"
def test_query_template(tmp_path):
 (tmp_path/"q.overpass").write_text('{{WIKIDATA_ID}}',encoding='utf-8'); assert QueryLoader(tmp_path).render('q.overpass',WIKIDATA_ID='Q445057')=='Q445057'
def test_cache_roundtrip(tmp_path):
 c=JsonCache(tmp_path); d={"elements":[]}; c.save('Q1','q','abc',d); assert c.load('Q1','q','abc')==d
def test_graph_and_model():
 ds=load_dataset_file(FIXTURE); r=build_graph(ds,'QTEST'); m=build_river_model(ds,r,'QTEST'); assert m.mouth_node_id==1 and m.source_node_id==3 and m.main_length_km>2; labels=' '.join(e.label for e in m.events); assert 'Testwehr' in labels and 'Zufluss: Testbach' in labels and 'Abfluss: Testarm' in labels
def test_process_outputs(tmp_path):
 ds=load_dataset_file(FIXTURE); j=tmp_path/'river.json'; s=tmp_path/'river.svg'; process('QTEST',ds,j,s); assert json.loads(j.read_text())['wikidata_id']=='QTEST'; assert '<svg xmlns="http://www.w3.org/2000/svg"' in s.read_text()
def test_load_dataset_file_reports_progress():
 messages=[]; ds=load_dataset_file(FIXTURE,progress=messages.append); assert ds.nodes; assert any('OSM-Rohdaten:' in m for m in messages)
