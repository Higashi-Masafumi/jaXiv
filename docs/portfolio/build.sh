#!/bin/sh
# Rebuild the diagrams, convert jaxiv-q6.md to HTML with pandoc, and print it to jaxiv-q6.pdf (A4).
set -eu
cd "$(dirname "$0")"
DRAWIO=/Applications/draw.io.app/Contents/MacOS/draw.io
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

for n in architecture ai-flow; do
	"$DRAWIO" -x -f svg -b 8 -o "diagrams/$n.svg" "diagrams/$n.drawio"
done
pandoc jaxiv-q6.md -s --css style.css --metadata pagetitle=jaXiv -o jaxiv-q6.html
profile=$(mktemp -d)
trap 'rm -rf "$profile"' EXIT
"$CHROME" --headless=new --user-data-dir="$profile" --disable-gpu --no-pdf-header-footer --virtual-time-budget=5000 \
	--print-to-pdf=jaxiv-q6.pdf "file://$PWD/jaxiv-q6.html"
