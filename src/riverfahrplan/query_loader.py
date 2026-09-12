class QueryLoader:
    def __init__(self, query_dir): self.query_dir=query_dir
    def render(self,name:str,**values:str)->str:
        text=(self.query_dir/name).read_text(encoding="utf-8")
        for key,value in values.items(): text=text.replace("{{"+key+"}}",value)
        if "{{" in text and "}}" in text: raise ValueError(f"Unresolved query placeholder in {name}")
        return text
