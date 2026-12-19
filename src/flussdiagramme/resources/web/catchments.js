(function (root) {
  'use strict';
  const palette = Array.from({length:6}, (_, i) => `var(--catchment-${i+1})`);
  const overviewStyle = {weight: 2, opacity: 0.9, fillOpacity: 0.34};
  const selectedStyle = {weight: 3, opacity: 1, fillOpacity: 0.58};
  const backgroundStyle = {weight: 1, opacity: 0.55, fillOpacity: 0.16};
  const NS = 'http://www.w3.org/2000/svg';
  function normalise(data) {
    if (data?.schema_version !== 1 || data.type !== 'FeatureCollection' || !data.features?.length ||
        !['complete', 'partial'].includes(data.coverage) || !data.source?.name || !data.source?.license) {
      throw new Error('Unbekannte Einzugsgebietsdaten');
    }
    const seen = new Set();
    const parts = data.features.map((feature, i) => {
      const p = feature.properties;
      const polygons = feature.geometry?.type === 'Polygon' ? [feature.geometry.coordinates] : feature.geometry?.coordinates;
      if (!Array.isArray(polygons) || !polygons.length || !polygons.every(polygon =>
        Array.isArray(polygon) && polygon.length && polygon.every(ring =>
          Array.isArray(ring) && ring.length >= 4 && ring.every(point =>
            Array.isArray(point) && point.length === 2 && point.every(Number.isFinite) &&
            Math.abs(point[0]) <= 180 && Math.abs(point[1]) <= 90) &&
          ring[0][0] === ring[ring.length-1][0] && ring[0][1] === ring[ring.length-1][1]))) {
        throw new Error('Ungültige Einzugsgebietsgeometrie');
      }
      if (!p || typeof p.part_id !== 'string' || seen.has(p.part_id) ||
          !Number.isFinite(p.area_km2) || p.area_km2 <= 0 ||
          !['Polygon', 'MultiPolygon'].includes(feature.geometry?.type)) {
        throw new Error('Ungültiges Teileinzugsgebiet');
      }
      seen.add(p.part_id);
      return {feature, ...p, color: p.role === 'other' ? 'var(--muted)' : palette[i % palette.length]};
    });
    const total = parts.reduce((sum, p) => sum + p.area_km2, 0);
    if (!Number.isFinite(total) || total <= 0) throw new Error('Ungültige Einzugsgebietsfläche');
    return {parts, total, coverage: data.coverage, source: data.source};
  }
  const keys = part => [
    ...(part.osm_way_ids || []).map(id => `way/${id}`),
    ...(part.osm_relation_ids || []).map(id => `relation/${id}`)
  ];
  function create({container, map, L, data, onSelect, onHover}) {
    const model = normalise(data);
    container.replaceChildren();
    const format = value => value.toLocaleString('de-DE', {maximumFractionDigits: 1});
    const make = (tag, text, cls) => {
      const el = document.createElement(tag);
      if (text !== undefined) el.textContent = text;
      if (cls) el.className = cls;
      return el;
    };
    const grid = make('div', undefined, 'catchment-grid');
    const ring = document.createElementNS(NS, 'svg');
    ring.setAttribute('viewBox', '0 0 220 220');
    ring.setAttribute('role', 'img');
    ring.setAttribute('aria-label', `Anteile der vorliegenden Einzugsgebietsfläche: ${format(model.total)} Quadratkilometer`);
    grid.append(ring);
    const list = make('div', undefined, 'catchment-parts');
    grid.append(list);
    const detail = make('p', '', 'catchment-detail');
    detail.setAttribute('aria-live', 'polite');
    detail.hidden = true;
    const coverage = make('p', data.coverage_note || (model.coverage === 'complete'
      ? 'Die Teilgebiete decken die importierte Gesamtgebietsgrenze ab.'
      : 'Unvollständige Gebietsabdeckung. Prozentwerte beziehen sich nur auf die vorliegende Fläche.'), 'metadata-note');
    const source = make('p', undefined, 'metadata-note catchment-source');
    function link(label, url) {
      try {
        const target = new URL(url);
        if (!['https:', 'http:'].includes(target.protocol)) return make('span', label);
        const a = make('a', label); a.href = target.href; a.target = '_blank'; a.rel = 'noreferrer'; return a;
      } catch (_) { return make('span', label); }
    }
    const provider = link(model.source.name, model.source.url);
    if (model.source.name.startsWith('NLWKN / ')) {
      const abbreviation = make('abbr', 'NLWKN');
      abbreviation.setAttribute('title', 'Niedersächsischer Landesbetrieb für Wasserwirtschaft, Küsten- und Naturschutz');
      provider.replaceChildren(abbreviation, model.source.name.slice('NLWKN'.length));
    }
    const licenseName = model.source.license_url === 'https://www.govdata.de/dl-de/by-2-0'
      ? 'dl-de/by-2-0' : model.source.license;
    source.append(provider, ' · ', link(licenseName, model.source.license_url));
    if (model.source.changes) source.append(` · ${model.source.changes}`);
    if (model.source.retrieved) source.append(` · Abruf ${model.source.retrieved}`);
    const fit = make('button', undefined, 'catchment-part');
    fit.type = 'button';
    fit.setAttribute('aria-pressed', 'true');
    const totalSwatch = make('span', undefined, 'catchment-swatch');
    totalSwatch.setAttribute('aria-hidden', 'true');
    fit.append(totalSwatch, make('span', 'Gesamtes Einzugsgebiet auf der Karte'),
      make('span', `${format(model.total)} km²`, 'catchment-value'));
    container.append(grid, detail, coverage, source);
    if (data.removed_overlap_km2 > 0) {
      container.append(make('p', `Kleine Grenzüberlappungen bereinigt: ${data.removed_overlap_km2.toLocaleString('de-DE', {maximumFractionDigits:6})} km².`, 'metadata-note'));
    }
    let active = null, hovered = null, focused = null, diagramPart = null;
    const preview = () => hovered?.part || focused;
    const layers = new Map(), buttons = new Map(), sectors = new Map();
    const svgNode = (tag, attrs, text) => {
      const node = document.createElementNS(NS, tag);
      Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
      if (text !== undefined) node.textContent = text;
      ring.append(node); return node;
    };
    let offset = 0;
    const radius = 76, circumference = 2 * Math.PI * radius;
    for (const part of model.parts) {
      const fraction = part.area_km2 / model.total;
      const sector = svgNode('circle', {cx:110, cy:110, r:radius, fill:'none', stroke:part.color,
        'stroke-width':28, 'stroke-dasharray':`${fraction*circumference} ${circumference}`,
        'stroke-dashoffset':-offset*circumference, transform:'rotate(-90 110 110)'});
      const title = document.createElementNS(NS, 'title');
      title.textContent = `${part.name}: ${format(part.area_km2)} km² (${format(fraction*100)} %)`;
      sector.append(title); sectors.set(part.part_id, sector); offset += fraction;
      const button = make('button', undefined, 'catchment-part'); button.type = 'button';
      button.setAttribute('aria-pressed', 'false');
      const swatch = make('span', undefined, 'catchment-swatch'); swatch.style.backgroundColor = part.color; swatch.setAttribute('aria-hidden', 'true');
      button.append(swatch, make('span', part.name || part.part_id), make('span', `${format(part.area_km2)} km² · ${format(fraction*100)} %`, 'catchment-value'));
      function bindHover(target, listen, enter, leave) {
        listen(enter, () => { hovered = {target, part}; paintPreview(); });
        listen(leave, () => {
          if (hovered?.target !== target) return;
          hovered = null;
          paintPreview();
        });
      }
      bindHover(button, button.addEventListener.bind(button), 'pointerenter', 'pointerleave');
      bindHover(sector, sector.addEventListener.bind(sector), 'pointerenter', 'pointerleave');
      button.addEventListener('focus', () => { focused = part; paintPreview(); });
      button.addEventListener('blur', () => { focused = null; paintPreview(); });
      button.addEventListener('click', () => select(part));
      buttons.set(part.part_id, button); list.append(button);
      const layer = L.geoJSON(part.feature, {
        className: 'catchment-map-part',
        style: {...overviewStyle, color: part.color, fillColor: part.color}
      }).addTo(map);
      layer.bringToBack();
      layer.bindTooltip(make('span', `${part.name || part.part_id} · ${format(part.area_km2)} km²`));
      bindHover(layer, layer.on.bind(layer), 'mouseover', 'mouseout');
      layer.on('click', () => select(part)); layers.set(part.part_id, layer);
    }
    list.append(fit);
    svgNode('text', {x:110,y:108,'text-anchor':'middle',class:'catchment-total'}, format(model.total));
    svgNode('text', {x:110,y:132,'text-anchor':'middle',class:'catchment-unit'}, 'km² vorliegend');
    function paint(selected) {
      fit.setAttribute('aria-pressed', String(!selected));
      detail.hidden = !selected;
      detail.textContent = selected ? `${selected.name || selected.part_id} · ${format(selected.area_km2)} km² · ${format(selected.area_km2/model.total*100)} % der vorliegenden Fläche` : '';
      const highlighted = preview() || selected;
      for (const part of model.parts) {
        const chosen = selected?.part_id === part.part_id;
        buttons.get(part.part_id).setAttribute('aria-pressed', String(chosen));
        const emphasized = highlighted?.part_id === part.part_id;
        sectors.get(part.part_id).setAttribute('opacity', highlighted && !emphasized ? '0.3' : '1');
        layers.get(part.part_id).setStyle(emphasized ? selectedStyle : highlighted ? backgroundStyle : overviewStyle);
      }
    }
    function paintPreview() {
      const part = preview();
      paint(diagramPart || active);
      onHover?.(part ? (part.role === 'other' ? ['main_stem'] : keys(part)) : null);
    }
    function select(part) {
      active = part; paint(part);
      fitTo(layers.get(part.part_id).getBounds());
      onSelect?.(keys(part));
    }
    function fitTo(bounds) {
      if (bounds.isValid()) map.fitBounds(bounds, {padding: [24, 24]});
    }
    fit.addEventListener('click', () => {
      active = null;
      paint(null);
      onSelect?.([]);
      fitTo(L.geoJSON(data).getBounds());
    });
    return {
      highlightFor(identities) {
        const match = model.parts.find(part => keys(part).some(key => identities.includes(key)));
        diagramPart = match || null;
        paint(diagramPart || active);
      },
      destroy() { layers.forEach(layer => layer.remove()); container.replaceChildren(); }
    };
  }
  const api = {normalise, keys, create};
  root.FLUSSDIAGRAMME_CATCHMENTS = api;
  if (typeof module !== 'undefined') module.exports = api;
}(typeof window === 'undefined' ? globalThis : window));
