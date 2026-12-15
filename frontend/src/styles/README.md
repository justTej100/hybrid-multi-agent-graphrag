# styles

`global.css` is the main stylesheet. `main.tsx` imports it once, and it imports `rich.css`, which styles maths, tables and figures. There is no CSS framework.

The site looks like a page of a LaTeX textbook: black ink on white with a dark red accent, and a night version. The colours are at the top, each as `light-dark(light, night)`. After them come the menu on the left, buttons and fields, then one section for each part of the site, and the narrow windows last.

Boxes have a thin line above and below and no fill. Pages add the class names and do not ship their own stylesheets. Several screens share a class, so check the others after changing one.

`fonts` holds Computer Modern (CMU Serif) in regular, italic and bold, cut down to Latin, Greek and punctuation. `OFL.txt` is its licence and has to stay with it.
