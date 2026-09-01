from dataclasses import dataclass,field,asdict
@dataclass
class RiverEvent: node_id:int; km:float; kind:str; label:str
@dataclass
class RiverBranch: way_id:int; kind:str; label:str; junction_node_id:int; junction_km:float
@dataclass
class RiverModel:
    wikidata_id:str; name:str; mouth_node_id:int; source_node_id:int; main_length_km:float; main_path:list[int]
    events:list[RiverEvent]=field(default_factory=list); branches:list[RiverBranch]=field(default_factory=list); metadata:dict=field(default_factory=dict)
    def as_dict(self): return asdict(self)
