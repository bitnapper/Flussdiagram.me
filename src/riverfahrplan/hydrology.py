from .graph import main_component,choose_mouth,main_path,distances_from_mouth
from .model import RiverBranch,RiverEvent,RiverModel
EVENT_TAGS={("waterway","weir"):"Wehr",("waterway","dam"):"Staudamm",("waterway","waterfall"):"Wasserfall",("waterway","rapids"):"Stromschnellen",("waterway","lock_gate"):"Schleusentor",("waterway","sluice_gate"):"Schütz",("waterway","floodgate"):"Fluttor",("waterway","fish_pass"):"Fischpass",("barrier","weir"):"Wehr",("barrier","dam"):"Staudamm",("natural","spring"):"Quelle"}
def classify_branch(node_ids,main_nodes):
 hits=list(dict.fromkeys(n for n in node_ids if n in main_nodes))
 if not hits:return None
 if len(hits)>=2:return "side_stream",hits[0]
 j=hits[0]; idx=node_ids.index(j)
 if idx==len(node_ids)-1:return "tributary",j
 if idx==0:return "distributary",j
 return ("distributary" if len(node_ids)-idx-1>=idx else "tributary"),j
def tagged_event(tags):
 name=tags.get("name")
 for (k,v),label in EVENT_TAGS.items():
  if tags.get(k)==v:return label,f"{label}: {name}" if name else label
 if "ford" in tags:return "ford",f"Furt: {name}" if name else "Furt"
 if name:return "named_point",name
 return None
def build_river_model(dataset,result,wikidata_id):
 main=main_component(result); mouth=choose_mouth(main,result.directed_votes); path=main_path(main,mouth); distances=distances_from_mouth(result.graph,mouth); main_nodes=set(path); name=wikidata_id
 for r in dataset.relations.values():
  if r.tags.get("wikidata")==wikidata_id: name=r.tags.get("name",name); break
 if name==wikidata_id:
  for wid in result.main_way_ids:
   w=dataset.ways.get(wid)
   if w and w.tags.get("name"): name=w.tags["name"]; break
 events={}
 def add(node,kind,label):
  if node not in distances:return
  km=distances[node]/1000
  if node in events:
   if label not in events[node].label: events[node].label+=" · "+label
  else: events[node]=RiverEvent(node,km,kind,label)
 add(path[0],"mouth","Mündung"); add(path[-1],"source","Quelle / oberes Ende")
 for n in path:
  ev=tagged_event(dataset.nodes[n].tags)
  if ev:add(n,*ev)
  if result.graph.degree(n)>2:add(n,"junction","Verzweigung")
 branches=[]
 for w in dataset.ways.values():
  if w.osm_id in result.main_way_ids or "waterway" not in w.tags:continue
  c=classify_branch(w.node_ids,main_nodes)
  if not c:continue
  kind,j=c
  if j not in distances:continue
  label=w.tags.get("name") or w.tags.get("ref") or w.tags.get("waterway") or f"OSM-Way {w.osm_id}"; branches.append(RiverBranch(w.osm_id,kind,label,j,distances[j]/1000)); add(j,kind,{"tributary":"Zufluss","distributary":"Abfluss","side_stream":"Seitenarm"}[kind]+": "+label)
 return RiverModel(wikidata_id,name,path[0],path[-1],distances[path[-1]]/1000,path,sorted(events.values(),key=lambda e:e.km),sorted(branches,key=lambda b:b.junction_km),{"main_way_count":len(result.main_way_ids),"node_count":result.graph.number_of_nodes(),"edge_count":result.graph.number_of_edges()})
