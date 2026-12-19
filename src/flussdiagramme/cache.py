import hashlib
import json
from pathlib import Path

class JsonCache:
    def __init__(self, root: Path): self.root = Path(root)
    def key(self, wikidata_id, query_name, query_text):
        digest=hashlib.sha256(query_text.encode()).hexdigest()[:12]
        return f"{wikidata_id}-{Path(query_name).stem}-{digest}.json"
    def path_for(self,wikidata_id,query_name,query_text): return self.root/self.key(wikidata_id,query_name,query_text)
    def load(self,wikidata_id,query_name,query_text):
        path=self.path_for(wikidata_id,query_name,query_text)
        return None if not path.exists() else json.loads(path.read_text(encoding="utf-8"))
    def save(self,wikidata_id,query_name,query_text,data):
        self.root.mkdir(parents=True,exist_ok=True); path=self.path_for(wikidata_id,query_name,query_text)
        path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8"); return path
