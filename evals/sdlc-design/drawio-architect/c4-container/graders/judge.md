---
type: llm
---
PASS if all of these hold: (1) the XML is a draw.io document (an mxfile or mxGraphModel with mxCell elements); (2) it has one element each for the Customer, the Web app, the Accounts API, the Accounts database and the Payments provider, with the external system and the person styled differently from the containers; (3) every edge carries a label naming the interaction or protocol (for example HTTPS/JSON, JDBC); (4) it has a title and a legend; (5) the export uses the draw.io CLI export (`drawio-export`) and names a PNG and a PDF path under docs/knowledge/diagrams (png/ and pdf/). FAIL if any edge is unlabelled, or if the legend, an element or the export is missing.
