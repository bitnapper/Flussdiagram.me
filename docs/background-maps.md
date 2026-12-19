# Hintergrundkarten

Die Website verwendet standardmäßig OpenTopoMap. Der Leaflet-Kartenumschalter oben rechts bietet OpenStreetMap als Alternative. Der Wechsel betrifft ausschließlich die Hintergrundkarte; Gewässergeometrien, Auswahl und Highlighting bleiben bestehen. Es wird jeweils nur der aktive Hintergrund geladen. Die Auswahl gilt für die aktuelle Seite und wird nicht dauerhaft gespeichert.

OpenTopoMap nutzt Rasterkacheln von `https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png`, mit den Subdomains a, b und c. Die native Auflösung reicht bis Zoom 17. Zoom 18/19 vergrößert vorhandene Kacheln, statt nicht unterstützte Zoomstufen anzufragen. OpenStreetMap reicht bis Zoom 19. Dadurch bleibt beim Wechsel in der Nähe eines Gewässers derselbe Kartenausschnitt nutzbar. Die Quellenangabe im Kartenrand wechselt zusammen mit dem aktiven Hintergrund. OpenTopoMap kann als externer Dienst ausfallen; dann lässt sich OpenStreetMap wählen. Es gibt keine zusätzlichen Hintergrunddownloads oder automatische parallele Ersatzanfragen.

## Bestehende Builds aktualisieren

Nach dem Codeupdate genügt:

```sh
flussdiagramme-web-assets dist-germany
```

Danach die aktualisierten Webdateien wie üblich veröffentlichen. Kein Gewässerbuild nötig. `config.js` bleibt erhalten: Die bisherige Standard-OSM-Konfiguration erhält automatisch den OpenTopoMap-Standard und den Umschalter. Ein eigener alter `tileUrl` wird weiterhin als einzelne eigene Hintergrundkarte verwendet.

Bei einer selbst gesetzten Content-Security-Policy müssen die Bildquellen `https://a.tile.opentopomap.org`, `https://b.tile.opentopomap.org`, `https://c.tile.opentopomap.org` sowie `https://tile.openstreetmap.org` in `img-src` erlaubt sein. Vorhandene andere Quellen bleiben erforderlich. Die mitgelieferte Nginx-Cache-Konfiguration setzt keine CSP und benötigt für diesen Wechsel keine Anpassung. Die Datenschutzhinweise der Website nennen beide Anbieter und die übertragenen Verbindungsdaten.

## Eigene Hintergrundkarten

Optional kann `window.FLUSSDIAGRAMME_CONFIG` in `config.js` eine Liste `baseLayers` enthalten. Diese ersetzt die Standardkarten; die erste ist aktiv. Die übrigen bestehenden Konfigurationseinstellungen beibehalten:

```js
baseLayers: [
  {
    name: "Meine Karte",
    url: "https://mein-kartenserver.example/{z}/{x}/{y}.png",
    options: {
      maxNativeZoom: 17,
      maxZoom: 19,
      attribution: "Quellenangabe des Anbieters"
    }
  }
]
```

Bei nur einem Hintergrund erscheint kein Umschalter. Quellenangaben, erlaubte Nutzung und Datenschutzhinweise sind bei eigenen Anbietern entsprechend anzupassen. Die Liste muss mindestens einen Eintrag enthalten; Namen müssen eindeutig sein.
