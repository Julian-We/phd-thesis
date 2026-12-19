# Laurus: Lora with true small caps, for LaTeX

Laurus is Lora Regular with 307 added small-capital glyphs (Latin incl.
accented letters, Cyrillic). They are drawn to lowercase stem weight rather
than just shrunk, like Computer Modern's small caps. `ß` becomes SS in small
caps, as in LaTeX. Small-cap kerning is included.

The name is changed because Lora's license (SIL OFL 1.1) reserves the name
"Lora" for unmodified versions.

## Install
Copy the whole folder next to your .tex file, or install it into your local
texmf tree:

    Laurus-Regular.ttf        -> TEXMFHOME/fonts/truetype/laurus/
    *.tfm                     -> TEXMFHOME/fonts/tfm/laurus/
    *.vf                      -> TEXMFHOME/fonts/vf/laurus/
    *.enc                     -> TEXMFHOME/fonts/enc/laurus/
    laurus.map                -> TEXMFHOME/fonts/map/laurus/
    laurus.sty, T1laurus.fd   -> TEXMFHOME/tex/latex/laurus/

(Find TEXMFHOME with `kpsewhich -var-value TEXMFHOME`.)

## Use (pdfLaTeX, XeLaTeX, LuaLaTeX)

    \usepackage{laurus}
    ... \textsc{Small Caps} ... {\scshape small caps} ... \textcsc{NASA}

`\textcsc` also turns capitals into small caps (for acronyms).

With XeLaTeX/LuaLaTeX you can also use the font directly:

    \setmainfont{Laurus-Regular.ttf}   % \textsc works via the smcp feature

## Notes
- Only the Regular weight exists; bold/italic fall back to regular (or are
  faked by fontspec). To add them, run make_smallcaps.py on Lora's other
  weights.
- make_smallcaps.py regenerates the font:
  `python3 make_smallcaps.py Lora-Regular.ttf Laurus-Regular.ttf Laurus`
