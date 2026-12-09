# styles

`global.css` is the main stylesheet. `main.tsx` imports it once, and it imports `rich.css`, which styles maths, tables and figures. There is no CSS framework.

It sets the colours (pure black, with white as the second colour), the Inter type, the centred nav, the page width, form fields, buttons, the book list, and the admin stats. The search home is a centered column with a wide rounded field. The Tutor's tabs share a two-column grid. The Graph page fills the window under the nav, with the search, hint, zoom buttons and concept panel floating over the canvas. The answer or the cards sit on the left. The PDF pane stays tall on a desktop width so the cited page remains visible. Narrow widths stack the columns.

Citation chips, source rows, quiz choice buttons, flipped flashcards, the Tutor tabs, and graph nodes and edges are styled here too. Pages add the right class names and do not ship their own stylesheets.

Changing spacing or type for one screen usually means editing this file, then checking the other screens that reuse the same classes, especially the nav and the study grid.
