# Vendored front-end libraries

Kept in the repository rather than loaded from a CDN, so the app works offline
and a fresh clone draws its graphs with nothing else to fetch.

| File | Library | Version | License |
|---|---|---|---|
| `cytoscape.min.js` | [Cytoscape.js](https://github.com/cytoscape/cytoscape.js) | 3.30.2 | MIT, © The Cytoscape Consortium |
| `dagre.min.js` | [dagre](https://github.com/dagrejs/dagre) | bundled build | MIT, © Chris Pettitt |
| `cytoscape-dagre.js` | [cytoscape-dagre](https://github.com/cytoscape/cytoscape.js-dagre) | bundled build | MIT, © The Cytoscape Consortium |
| `world-110m.json` | [Natural Earth](https://www.naturalearthdata.com/) 1:110m land and borders, via [world-atlas](https://github.com/topojson/world-atlas) 2.0.2 | converted by `scripts/build_world_outline.py` | Natural Earth: public domain. world-atlas: ISC, © 2013-2019 Michael Bostock |

Each minified file keeps its own license header where the upstream build
includes one. The MIT license permits redistribution with that notice.
