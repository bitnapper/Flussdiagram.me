"""Accessibility outline and HTML-only markup of the initial public document."""
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess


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
    source=Path(__file__).parents[1]/'src/flussdiagramme/resources/web/index.html'
    document=Document(source.read_text())
    assert sum(level==1 for level,_ in document.headings)==1
    assert all(label.strip() for _,label in document.headings)
    levels=[level for level,_ in document.headings]
    assert all(right<=left+1 for left,right in zip(levels,levels[1:]))
    diagram=next(attrs for _,attrs,_ in document.elements if attrs.get('id')=='diagram')
    assert diagram['role']=='region' and diagram['aria-label']=='Flussdiagramm'
    voids={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
    assert all(not text.rstrip().endswith('/>') for tag,_,text in document.elements if tag in voids)


def test_river_jumps_use_existing_targets_and_scroll_only_the_active_container():
    web = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web'
    document = Document((web / 'index.html').read_text())
    assert [a['data-jump'] for tag, a, _ in document.elements if tag == 'button' and 'data-jump' in a] == [
        'source', 'mouth', 'catchment', 'data',
    ]
    subprocess.run(['node', '-e', r'''
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const app = fs.readFileSync(process.argv[1], "utf8");
const from = app.indexOf("  function diagramJumpTargets(");
const to = app.indexOf("  async function selectRiver(", from);
assert(from >= 0 && to > from);
function button(jump) {
  return {
    dataset: { jump },
    current: null,
    setAttribute(name, value) { assert.equal(name, "aria-current"); this.current = value; },
    removeAttribute(name) { assert.equal(name, "aria-current"); this.current = null; },
    closest(selector) { assert.equal(selector, "button[data-jump]"); return this; }
  };
}
const source = button("source"), mouth = button("mouth"), data = button("data");
const catchment = button("catchment");
const buttons = [source, mouth, catchment, data];
const calls = [];
const rect = top => ({ getBoundingClientRect: () => ({ top }) });
const dataSection = { open: false };
const catchmentSection = { ...rect(4500), open: false, closest: () => catchmentSection };
const panel = { ...rect(72), clientTop: 1, scrollBy: options => calls.push(["panel", options.top]) };
const header = { offsetHeight: 128, closest: selector => selector === ".side-panel" ? panel : null };
const nav = {
  hidden: true,
  querySelectorAll: () => buttons,
  querySelector: () => buttons.find(button => button.current),
  closest: selector => selector === ".river-header" ? header : null
};
const nodes = new Map([
  ["#event-layer .event-source", rect(555)],
  ["#event-layer .event-mouth", rect(4450)]
]);
let overflowY = "auto";
const state = { selectedRiver: {} };
const elements = {
  diagram: { querySelector: selector => nodes.get(selector) ?? null },
  riverJumps: nav, catchmentSection, riverDataHeading: { ...rect(4600), closest: () => dataSection }, legendButton: { hidden: true }
};
const ctx = {
  elements, state,
  window: { scrollBy: options => calls.push(["page", options.top]) },
  getComputedStyle: () => ({ overflowY }),
};
vm.createContext(ctx);
vm.runInContext(app.slice(from, to), ctx);
const click = target => ctx.jumpWithinRiver({ target });
click(source);
assert.deepEqual(calls, []);
ctx.showRiverJumps(state.selectedRiver);
assert.equal(nav.hidden, false);
assert(catchment.hidden && !source.hidden && !mouth.hidden && !data.hidden);
click(catchment);
assert.deepEqual(calls, []);
state.catchmentView = {};
ctx.showRiverJumps(state.selectedRiver);
assert(buttons.every(button => !button.hidden));
click(catchment);
assert(catchmentSection.open);
assert.deepEqual(calls.pop(), ["panel", 4287]);
assert.equal(catchment.current, "location");
click(source);
assert.deepEqual(calls.pop(), ["panel", 342]);
assert.equal(source.current, "location");

overflowY = "visible";
click(mouth);
assert.deepEqual(calls.pop(), ["page", 4310]);
assert.equal(source.current, null);
assert.equal(mouth.current, "location");

nodes.clear();
nodes.set(".source-waterbody, .source-donor, #source-waterbody-shape", rect(580));
ctx.showRiverJumps(state.selectedRiver);
assert(!source.hidden && mouth.hidden && !data.hidden);
assert(buttons.every(button => button.current === null));
click(source);
assert.deepEqual(calls.pop(), ["page", 440]);

state.catchmentView = null;
state.selectedRiver = { entity_kind: "waterbody" };
ctx.showRiverJumps(state.selectedRiver);
assert(source.hidden && mouth.hidden && catchment.hidden && !data.hidden);
click(source);
assert.deepEqual(calls, []);
click(data);
assert(dataSection.open);
assert.deepEqual(calls.pop(), ["page", 4460]);
''', str(web / 'app.js')], check=True)


def test_river_legend_uses_only_symbols_present_in_the_loaded_diagram():
    web = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web'
    document = Document((web / 'index.html').read_text())
    button = next(attrs for _, attrs, _ in document.elements if attrs.get('id') == 'legend-button')
    assert button['aria-controls'] == 'river-legend' and button['aria-expanded'] == 'false'
    subprocess.run(['node', '-e', r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('  function setRiverLegendOpen(');
const end = source.indexOf('  function diagramJumpTargets(', start);
function node(name) {
  return {name, children: [], attrs: {},
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren() { this.children.length = 0; },
    get childElementCount() { return this.children.length; },
    setAttribute(key, value) { this.attrs[key] = value; }
  };
}
const legend = node('legend'), toggle = node('button');
const local = '#rfp-symbol-0123456789abcdef';
function glyph(label, href, inlineTitle = true, excluded = false) {
  const title = {localName: 'title', textContent: label};
  return {
    classList: ['event-symbol', 'event-weir'], closest: () => excluded,
    previousElementSibling: inlineTitle ? null : title,
    querySelector: selector => selector.endsWith('title') ? (inlineTitle ? title : null)
      : {getAttribute: () => href}
  };
}
const svg = {
  querySelector: selector => selector.startsWith('#main-stem-layer') || selector === 'defs > symbol' + local,
  querySelectorAll: () => [
    glyph('Wehr', local), glyph('Wehr', local), glyph('Quelle', local, false),
    glyph('Extern', 'https://example.com/icon.svg#weir'),
    glyph('Totholz', '#rfp-symbol-ffffffffffffffff'),
    glyph('Debug', local, true, true)
  ]
};
const ctx = {elements: {riverLegend: legend, legendButton: toggle},
  document: {createElement: node, createElementNS: (_, name) => node(name)}};
vm.createContext(ctx);
vm.runInContext(source.slice(start, end), ctx);
ctx.renderRiverLegend(svg);
const groups = () => legend.children.map(g => [g.children[0].textContent,
  g.children[1].children.map(li => li.children[1].textContent)]);
assert.deepEqual(groups(), [['Linien', ['Hauptlauf · Fließrichtung']], ['Symbole', ['Quelle', 'Wehr']]]);
const ref = legend.children[1].children[1].children[0].children[0].children[0].children[0];
assert.equal(ref.attrs.href, local);
assert.equal(toggle.hidden, false);
assert.equal(legend.hidden, true);
ctx.setRiverLegendOpen(true);
assert.equal(legend.hidden, false);
assert.equal(toggle.attrs['aria-expanded'], 'true');
ctx.renderRiverLegend(null);
assert.deepEqual(groups(), []);
assert.equal(toggle.hidden, true);
assert.equal(toggle.attrs['aria-expanded'], 'false');
''', str(web / 'app.js')], check=True)
