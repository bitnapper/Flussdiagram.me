"""Named-source grouping, Unicode, source origins and complete-model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import random
import subprocess
import sys

import pytest

from riverfahrplan import sources, source_classification
from riverfahrplan.model import MouthReceiver, RiverBranch, SourceBranch
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures, module

worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference
hydrology = module("source_model_fixtures", "test_graph_hydrology.py")


FORMATION_CASES = ["base", "empty", "one", "unnamed", "empty_name", "wrong_junction", "rejoining", "outflow",
                   "destination_transfer", "origin_transfer", "same_name", "folded_name", "target_name", "target_wikidata",
                   "relation", "missing_relation", "same_relation", "fragmented", "first_metadata", "way_wikidata_order",
                   "relation_wikidata", "empty_relation_wikidata", "empty_way_ids", "duplicate_way_ids", "no_metadata",
                   "null_target", "whitespace", "unicode_expansion", "greek_sigma", "combining", "side_order",
                   "name_order", "representative_order", "large_ids", "empty_metadata", "nul_label"]


def formation_case(case):
    d = OsmDataset()
    d.nodes[1] = OsmNode(1, 10., 51.)
    branches = [RiverBranch(100,"tributary","Kleine Oker",1,0.,side="left",waterway_type="stream"),
                RiverBranch(200,"tributary","Große Oker",1,0.,side="right",waterway_type="river")]
    for b in branches: d.ways[b.way_id] = OsmWay(b.way_id, [], {"wikidata":"Q"+str(b.way_id)})
    river, target = "Oker", "QOKER"
    if case == "empty": branches = []
    if case == "one": branches.pop()
    if case == "unnamed": branches[0].label = None
    if case == "empty_name": branches[0].label = ""
    if case == "wrong_junction": branches[0].junction_node_id = 2
    if case == "rejoining": branches[0].rejoin_node_id = 3
    if case == "outflow": branches[0].kind = "outflow"
    if case in {"destination_transfer", "origin_transfer"}:
        branches[0].kind = "transfer"; branches[0].transfer_role = "destination" if case == "destination_transfer" else "origin"
    if case == "same_name": branches[1].label = branches[0].label
    if case == "folded_name": branches[0].label = "Straße"; branches[1].label = "STRASSE"
    if case == "target_name": branches[0].label = "OKER"
    if case == "target_wikidata": d.ways[100].tags["wikidata"] = target
    if case in {"relation", "missing_relation", "same_relation", "fragmented", "first_metadata", "relation_wikidata", "empty_relation_wikidata", "empty_metadata"}:
        branches[0].relation_id = 900
        d.relations[900] = OsmRelation(900, {"wikidata":"QREL", "waterway":"canal", "destination":"Oker"}, [])
    if case == "missing_relation": del d.relations[900]
    if case == "same_relation": branches[1].relation_id = 900
    if case in {"fragmented", "first_metadata"}:
        extra = deepcopy(branches[0]); extra.way_id = 101; extra.way_ids = [101,102]
        branches.append(extra)
        d.ways[101] = OsmWay(101, [], {"wikidata":"QLATER"})
        if case == "first_metadata": extra.label = "Anderer Name"; extra.side = "right"; extra.waterway_type = "ditch"
    if case == "way_wikidata_order":
        branches[0].way_ids = [100,99,100,98]
        d.ways[99] = OsmWay(99, [], {"wikidata":"QFIRST"}); d.ways[98] = OsmWay(98, [], {"wikidata":""})
    if case == "relation_wikidata": d.relations[900].tags["wikidata"] = target
    if case == "empty_relation_wikidata": d.relations[900].tags["wikidata"] = ""
    if case == "empty_way_ids": branches[0].way_ids = []
    if case == "duplicate_way_ids": branches[0].way_ids = [100,100,99]
    if case == "no_metadata": d.ways.clear()
    if case == "null_target": d.ways.clear(); target = None
    if case == "whitespace": branches[0].label = "Oker "; branches[1].label = " Oker"
    if case == "unicode_expansion": branches[0].label = "İß"; branches[1].label = "i\u0307ss"
    if case == "greek_sigma": branches[0].label = "ΟΣ"; branches[1].label = "ος"
    if case == "combining": branches[0].label = "Ä"; branches[1].label = "A\u0308"
    if case == "side_order": branches[0].side = "right"; branches[1].side = None
    if case == "name_order": branches[0].side = branches[1].side = "unknown"
    if case == "representative_order":
        branches[0].relation_id = 900; branches[1].relation_id = 901
        extra = deepcopy(branches[0]); extra.relation_id = 902; extra.way_id = 50; branches.append(extra)
        branches[0].side = branches[1].side = extra.side = None
    if case == "large_ids":
        d.ways.clear()
        for i,b in enumerate(branches): b.way_id = 2**60+i; d.ways[b.way_id] = OsmWay(b.way_id,[],{})
    if case == "empty_metadata":
        d.relations[900].tags = {"waterway":"", "destination":"", "wikidata":""}
        branches[0].waterway_type = ""
    if case == "nul_label": branches[0].label = "Quelle\0🐈"
    return d, branches, river, target


def formation(d, branches, river="Oker", target="QOKER", backend="python", command=None):
    return sources.find_source_formation(d,[1],river,target,branches,backend=backend,rust_command=command)


@pytest.mark.parametrize("case", FORMATION_CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_formation_exact(case, backend, worker):
    d,b,name,target = formation_case(case)
    before = deepcopy([d.to_overpass_json(), [asdict(x) for x in b]])
    assert formation(d,b,name,target,backend,worker) == formation(d,b,name,target)
    assert [d.to_overpass_json(), [asdict(x) for x in b]] == before


DESCRIPTION_CASES = ["point", "named", "empty_name", "spring", "hot_spring", "spring_type", "empty_spring_type",
                     "named_spring", "other_natural", "wikidata", "empty_wikidata", "way_area", "relation_area",
                     "wetland_area", "empty_area_metadata", "confluence", "confluence_over_area", "area_over_spring"]


def description_case(case):
    d = OsmDataset(); d.nodes[1] = OsmNode(1,10.,51.)
    tags = d.nodes[1].tags; area = None; branches = []
    if case in {"named", "named_spring"}: tags["name"] = "Katzenquelle"
    if case == "empty_name": tags["name"] = ""
    if case in {"spring", "spring_type", "empty_spring_type", "named_spring", "area_over_spring"}: tags["natural"] = "spring"
    if case == "hot_spring": tags["natural"] = "hot_spring"
    if case == "spring_type": tags["spring:type"] = "artesian"
    if case == "empty_spring_type": tags["spring:type"] = ""
    if case == "other_natural": tags["natural"] = "wetland"
    if case in {"wikidata", "empty_wikidata"}: tags["wikidata"] = "QSPRING" if case == "wikidata" else ""
    if case in {"way_area", "relation_area", "wetland_area", "empty_area_metadata", "confluence_over_area", "area_over_spring"}:
        area = MouthReceiver("relation" if case == "relation_area" else "way",200,"Quellsee","lake",wikidata_id="QAREA")
        if case == "wetland_area": area.kind = "bog"
        if case == "empty_area_metadata": area.name = ""; area.kind = None; area.wikidata_id = ""
    if case in {"confluence", "confluence_over_area"}: branches = [SourceBranch("Quellbach",100)]
    return d, area, branches


def description(d,area,branches,backend="python",command=None):
    return sources.describe_source(d,[1],area,branches,backend=backend,rust_command=command)


@pytest.mark.parametrize("case", DESCRIPTION_CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_description_exact(case,backend,worker):
    d,a,b = description_case(case)
    before = deepcopy([d.to_overpass_json(), asdict(a) if a else None, [asdict(x) for x in b]])
    assert description(d,a,b,backend,worker) == description(d,a,b)
    assert [d.to_overpass_json(), asdict(a) if a else None, [asdict(x) for x in b]] == before


def test_all_interpreter_casefold_entries(worker):
    folds,_ = source_classification.unicode_name_contract()
    d = OsmDataset(); branches = []
    for char,folded in folds.items():
        for name in ["Gewässer "+char,"gewässer "+folded]:
            branches.append(RiverBranch(len(branches)+1,"tributary",name,1,0.))
    formation(d,branches,"Hauptfluss","QMAIN","compare",worker)


def test_100_shuffled_groupings(worker):
    rng = random.Random(202020)
    for _ in range(100):
        d,b,n,q = formation_case("fragmented")
        rng.shuffle(b)
        for branch in b: branch.side = rng.choice([None,"left","right","other"])
        formation(d,b,n,q,"compare",worker)


@pytest.mark.parametrize("helper,case", [("formation","fragmented"),("formation","target_name"),
                                         ("description","named_spring"),("description","confluence_over_area")])
def test_native_without_python_classifier(helper,case,worker,monkeypatch):
    if helper == "formation":
        d,b,n,q = formation_case(case); expected = formation(d,b,n,q)
    else: d,a,b = description_case(case); expected = description(d,a,b)
    def forbidden(*args,**kwargs): raise AssertionError("Python source classifier executed")
    monkeypatch.setattr(sources,"find_source_formation_python",forbidden)
    monkeypatch.setattr(sources,"describe_source_python",forbidden)
    actual = formation(d,b,n,q,"rust",worker) if helper == "formation" else description(d,a,b,"rust",worker)
    assert actual == expected


def request_for(helper,monkeypatch):
    captured=[]
    def capture(command,mode,request,timeout,**kwargs): captured.append(deepcopy(request));return None
    monkeypatch.setattr(source_classification,"_run",capture)
    if helper == "formation":
        d,b,n,q = formation_case("relation"); formation(d,b,n,q,"rust","mock")
    else: d,a,b = description_case("way_area"); description(d,a,b,"rust","mock")
    return captured[0]


@pytest.mark.parametrize("helper,change", [("formation","schema"),("formation","extra"),("formation","duplicate_way"),
 ("formation","duplicate_relation"),("formation","boolean_id"),("formation","fold_key"),("formation","branch_extra"),
 ("description","schema"),("description","extra"),("description","boolean_id"),("description","branch_flag"),
 ("description","area_extra"),("description","tag_type")])
def test_request_rejection(helper,change,worker,monkeypatch):
    r=request_for(helper,monkeypatch)
    if change == "schema": r["schema_version"]=0
    if change == "extra": r["extra"]=None
    if change == "duplicate_way": r["ways"].append(r["ways"][0])
    if change == "duplicate_relation": r["relations"].append(r["relations"][0])
    if change == "boolean_id": r["source_node_id"]=True
    if change == "fold_key": r["casefold"]["xx"]="x"
    if change == "branch_extra": r["branches"][0]["extra"]=1
    if change == "branch_flag": r["has_source_branches"]=1
    if change == "area_extra": r["source_waterbody"]["extra"]=1
    if change == "tag_type": r["node_tags"]["name"]=False
    result=subprocess.run([worker,"--source-"+helper],input=json.dumps(r),text=True,capture_output=True)
    assert result.returncode != 0 and not result.stdout


@pytest.mark.parametrize("change", ["schema","bool_schema","extra","candidate_id","candidate_name","candidate_metadata",
 "duplicate_group","way_order","branch_id","bool_branch_id","branch_metadata","bool_relation_id","consumed","branch_order","reason"])
def test_formation_response_rejection(change,monkeypatch):
    d,b,n,q=formation_case("relation"); selected,consumed,rows,reason=formation(d,b,n,q)
    response={"schema_version":1,"source_branches":[asdict(x) for x in selected],"consumed_way_ids":sorted(consumed),
              "candidates":deepcopy(rows),"rejected_reason":reason}
    if change == "schema": response["schema_version"]=2
    if change == "bool_schema": response["schema_version"]=True
    if change == "extra": response["extra"]=1
    if change == "candidate_id": response["candidates"][0]["way_ids"]=[999]
    if change == "candidate_name": response["candidates"][0]["name"]="wrong"
    if change == "candidate_metadata": response["candidates"][0]["wikidata_id"]="wrong"
    if change == "duplicate_group": response["candidates"]*=2
    if change == "way_order": response["candidates"][0]["way_ids"]=[200,100]
    if change == "branch_id": response["source_branches"][0]["way_id"]=999
    if change == "bool_branch_id": response["source_branches"][0]["way_id"]=True
    if change == "branch_metadata": response["source_branches"][0]["waterway_type"]="wrong"
    if change == "bool_relation_id": response["source_branches"][0]["relation_id"]=True
    if change == "consumed": response["consumed_way_ids"]=[999]
    if change == "branch_order": response["source_branches"].reverse()
    if change == "reason": response["rejected_reason"]="target_continuation"
    def corrupt(command,mode,req,timeout,*,decoder):return decoder(response)
    monkeypatch.setattr(source_classification,"_run",corrupt)
    with pytest.raises(ValueError): formation(d,b,n,q,"rust","mock")


@pytest.mark.parametrize("change", ["schema","bool_schema","extra","kind","object_type","identity","bool_id","name","subtype","wikidata"])
def test_description_response_rejection(change,monkeypatch):
    d,a,b=description_case("spring_type"); response={"schema_version":1,"source":asdict(description(d,a,b))}
    if change == "schema":response["schema_version"]=2
    elif change == "bool_schema":response["schema_version"]=True
    elif change == "extra":response["extra"]=0
    else: response["source"][{"identity":"osm_id","bool_id":"osm_id","wikidata":"wikidata_id"}.get(change,change)]=True if change == "bool_id" else "wrong"
    def corrupt(command,mode,req,timeout,*,decoder):return decoder(response)
    monkeypatch.setattr(source_classification,"_run",corrupt)
    with pytest.raises(ValueError):description(d,a,b,"rust","mock")


def test_compare_detects_valid_but_missing_formation(monkeypatch):
    d,b,n,q=formation_case("base")
    def corrupt(command,mode,req,timeout,*,decoder):return decoder({"schema_version":1,"source_branches":[],"consumed_way_ids":[],"candidates":[],"rejected_reason":None})
    monkeypatch.setattr(source_classification,"_run",corrupt)
    with pytest.raises(ValueError,match="mismatch"):formation(d,b,n,q,"compare","mock")


@pytest.mark.parametrize("helper", ["formation","description"])
def test_python_default_and_native_failures(helper,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError("native worker requested")
    monkeypatch.setattr(source_classification,"_run",forbidden)
    if helper == "formation":d,b,n,q=formation_case("base"); formation(d,b,n,q)
    else:d,a,b=description_case("spring");description(d,a,b)
    monkeypatch.undo()
    for backend,command in [("unknown",None),("rust","/nonexistent/worker")]:
        with pytest.raises(ValueError):
            if helper == "formation":formation(d,b,n,q,backend,command)
            else:description(d,a,b,backend,command)


@pytest.mark.parametrize("case", ["no_command","record"])
def test_reference_cli_guard(case,tmp_path):
    path=tmp_path/"reference.json"
    args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--sources-backend","rust"]
    if case == "record":args=["--record",str(path),"--sources-backend","compare","--rust-command","unused"]
    result=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],text=True,capture_output=True)
    assert result.returncode == 2 and not path.exists()


@pytest.mark.parametrize("name,filename,river_id,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust","compare"])
def test_frozen_models(name,filename,river_id,old,backend,worker):
    d=reference.load_case(filename,old)
    if name == "equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,river_id,sources_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("case", ["confluence","continuation","spring","area","unicode"])
def test_real_pbf_full_models(case,worker,osmium,tmp_path):
    data=hydrology._source_formation_data("Oker" if case == "continuation" else "Kleine Oker")
    if case in {"spring","area"}:data["elements"]=[e for e in data["elements"] if not(e["type"]=="way" and e["id"] in {200,300})]
    if case == "spring":next(e for e in data["elements"] if e["type"]=="node" and e["id"]==2)["tags"]={"natural":"hot_spring","name":"Quelle"}
    if case == "area":data["elements"].append({"type":"way","id":500,"nodes":[2,3,4,2],"tags":{"natural":"water","name":"Quellsee"}})
    if case == "unicode":
        next(e for e in data["elements"] if e["type"]=="way" and e["id"]==200)["tags"]["name"]="Straße"
        next(e for e in data["elements"] if e["type"]=="relation" and e["id"]==901)["tags"]["name"]="Straße"
    pbf=fixtures.pbf_fixtures.make_pbf(data,tmp_path/"source.pbf",osmium)
    loaded=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS)
    graph=fixtures.build_graph(loaded,"QOKER");expected=fixtures.build_river_model(loaded,graph,"QOKER")
    for backend in ["rust","compare"]:
        actual=fixtures.build_river_model(loaded,graph,"QOKER",sources_backend=backend,waterbodies_backend=backend,rust_command=worker)
        assert actual.as_dict()==expected.as_dict()


def test_full_model_without_python_source_classifiers(worker,monkeypatch):
    d=OsmDataset();d.merge_json(hydrology._source_formation_data())
    graph=fixtures.build_graph(d,"QOKER");expected=fixtures.build_river_model(d,graph,"QOKER")
    assert expected.source_branches
    def forbidden(*args,**kwargs):raise AssertionError("Python source classifier executed")
    monkeypatch.setattr(sources,"find_source_formation_python",forbidden)
    monkeypatch.setattr(sources,"describe_source_python",forbidden)
    actual=fixtures.build_river_model(d,graph,"QOKER",sources_backend="rust",rust_command=worker)
    assert actual.as_dict()==expected.as_dict()
