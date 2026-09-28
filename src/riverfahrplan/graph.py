from dataclasses import dataclass
import networkx as nx
from pyproj import Geod
from .structure_relations import is_waterway_relation
from .river_identity import matching_relation, OSM_WAY_ID, way_only_components
GEOD=Geod(ellps="WGS84")
FLOWING_WATERWAYS=frozenset({"river","stream","canal","drain","ditch","tidal_channel","fairway","fish_pass","wadi","flowline"})
MAIN_CONNECTOR_WATERWAYS=frozenset({"pressurised"})
def is_flowing_waterway(tags,is_main=False):
 return tags.get("waterway") in FLOWING_WATERWAYS or (is_main and tags.get("waterway") in MAIN_CONNECTOR_WATERWAYS)
@dataclass
class GraphResult: graph:nx.Graph; directed_votes:nx.DiGraph; main_way_ids:set[int]; main_edge_keys:set[tuple[int,int]]
def edge_key(a,b): return (a,b) if a<b else (b,a)
def determine_main_way_ids(dataset,wikidata_id):
 if OSM_WAY_ID.fullmatch(wikidata_id):
  return way_only_components(dataset,FLOWING_WATERWAYS|MAIN_CONNECTOR_WATERWAYS).get(wikidata_id,set())
 direct_ids={w.osm_id for w in dataset.ways.values() if w.tags.get("wikidata")==wikidata_id}
 included_relation_ids=set(); excluded_relation_ids=set()
 for rel in dataset.relations.values():
  if not matching_relation(rel,wikidata_id) or not is_waterway_relation(rel): continue
  for m in rel.members:
   if m.get("type")!="way": continue
   way_id=int(m["ref"]); role=m.get("role","") or ""
   if role in {"side_stream","anabranch","tributary"}: excluded_relation_ids.add(way_id)
   else: included_relation_ids.add(way_id)
 # An explicit non-main relation role overrides wikidata=* on the Way itself.
 # If inconsistent relation memberships contain both roles, an explicit main
 # membership wins so that valid main-stream geometry is not discarded.
 return (direct_ids-excluded_relation_ids)|included_relation_ids
def build_graph(dataset,wikidata_id):
 main_ids=determine_main_way_ids(dataset,wikidata_id); g=nx.Graph(); d=nx.DiGraph(); main_edges=set()
 for w in dataset.ways.values():
  is_main=w.osm_id in main_ids
  if not is_flowing_waterway(w.tags,is_main=is_main): continue
  for a_id,b_id in zip(w.node_ids,w.node_ids[1:]):
   a,b=dataset.nodes.get(a_id),dataset.nodes.get(b_id)
   if not a or not b or a_id==b_id: continue
   _,_,length=GEOD.inv(a.lon,a.lat,b.lon,b.lat); length=abs(float(length))
   if g.has_edge(a_id,b_id): g[a_id][b_id]["way_ids"].add(w.osm_id); g[a_id][b_id]["is_main"]|=is_main; g[a_id][b_id]["length_m"]=min(g[a_id][b_id]["length_m"],length)
   else: g.add_edge(a_id,b_id,length_m=length,way_ids={w.osm_id},is_main=is_main)
   if d.has_edge(a_id,b_id): d[a_id][b_id]["votes"]+=1
   else: d.add_edge(a_id,b_id,votes=1)
   if is_main: main_edges.add(edge_key(a_id,b_id))
 return GraphResult(g,d,main_ids,main_edges)
def main_component(result):
 g=nx.Graph()
 for a,b in result.main_edge_keys:
  if result.graph.has_edge(a,b): g.add_edge(a,b,**result.graph[a][b])
 if not g.number_of_edges(): raise ValueError("No main-river edges were found")
 comp=max(nx.connected_components(g),key=lambda c:g.subgraph(c).size(weight="length_m")); return g.subgraph(comp).copy()
def choose_mouth(main,directed):
 candidates=[n for n,degree in main.degree if degree==1] or list(main.nodes)
 def score(n):
  incoming=sum(directed[p][n].get("votes",1) for p in directed.predecessors(n) if main.has_edge(p,n)); outgoing=sum(directed[n][s].get("votes",1) for s in directed.successors(n) if main.has_edge(n,s)); return incoming-outgoing,incoming,-outgoing
 return max(candidates,key=score)
def main_path(main,mouth):
 lengths=nx.single_source_dijkstra_path_length(main,mouth,weight="length_m"); source=max(lengths,key=lengths.get); return nx.shortest_path(main,mouth,source,weight="length_m")
def distances_from_mouth(graph,mouth): return nx.single_source_dijkstra_path_length(graph,mouth,weight="length_m")
