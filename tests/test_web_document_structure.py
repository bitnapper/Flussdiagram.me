"""Accessibility outline and HTML-only markup of the initial public document."""
from html.parser import HTMLParser
from pathlib import Path
import re


class Document(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.headings, self.elements, self.current = [], [], None
        self.feed(content)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.elements.append((tag,attrs,self.get_starttag_text()))
        if re.fullmatch(r'h[1-6]',tag):
            self.current = [int(tag[1]),'']
            self.headings.append(self.current)

    def handle_endtag(self, tag):
        if re.fullmatch(r'h[1-6]',tag): self.current = None

    def handle_data(self, text):
        if self.current is not None: self.current[1] += text


def test_initial_document_has_one_nonempty_top_heading_and_named_diagram_region():
    source=Path(__file__).parents[1]/'src/riverfahrplan/resources/web/index.html'
    document=Document(source.read_text())
    assert sum(level==1 for level,_ in document.headings)==1
    assert all(label.strip() for _,label in document.headings)
    levels=[level for level,_ in document.headings]
    assert all(right<=left+1 for left,right in zip(levels,levels[1:]))
    diagram=next(attrs for _,attrs,_ in document.elements if attrs.get('id')=='diagram')
    assert diagram['role']=='region' and diagram['aria-label']=='Flussdiagramm'
    voids={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
    assert all(not text.rstrip().endswith('/>') for tag,_,text in document.elements if tag in voids)
