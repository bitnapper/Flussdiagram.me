from dataclasses import asdict, dataclass, field


@dataclass
class RiverEvent:
    node_id: int
    km: float
    kind: str
    label: str


@dataclass
class RiverBranch:
    way_id: int
    kind: str
    label: str | None
    junction_node_id: int
    junction_km: float
    side: str | None = None
    rejoin_node_id: int | None = None
    rejoin_km: float | None = None
    waterway_type: str | None = None
    ref: str | None = None
    way_ids: list[int] = field(default_factory=list)
    relation_id: int | None = None
    path_node_ids: list[int] = field(default_factory=list)
    path_length_km: float | None = None
    connections: list[dict] = field(default_factory=list)
    name_source: str | None = None
    qa_flags: list[str] = field(default_factory=list)


@dataclass
class MouthReceiver:
    object_type: str
    osm_id: int
    name: str | None
    kind: str | None
    bank: str | None = None


@dataclass
class RiverModel:
    wikidata_id: str
    name: str
    mouth_node_id: int
    source_node_id: int
    main_length_km: float
    main_path: list[int]
    events: list[RiverEvent] = field(default_factory=list)
    branches: list[RiverBranch] = field(default_factory=list)
    mouth_receiver: MouthReceiver | None = None
    source_waterbody: MouthReceiver | None = None
    metadata: dict = field(default_factory=dict)

    def as_dict(self):
        return asdict(self)
