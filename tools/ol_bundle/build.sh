#!/bin/bash
# Builds vendor/openlayers/ from the exact pins in package-lock.json. Needs node and npm.
# Reproducible: running it twice gives the same olmap.mjs (its SHA-256 is printed and saved).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/../../vendor/openlayers"
cd "$HERE"
if [ -f package-lock.json ]; then npm ci --ignore-scripts --no-audit --no-fund --silent
else npm install --ignore-scripts --no-audit --no-fund --silent; fi
rm -rf "$OUT" && mkdir -p "$OUT/LICENSES"
node --input-type=module -e "
import {build} from 'esbuild';
import {writeFileSync} from 'node:fs';
const result = await build({entryPoints: ['entry.js'], bundle: true, format: 'esm', minify: true,
  target: 'es2020', legalComments: 'none', metafile: true, outfile: '$OUT/olmap.mjs', logLevel: 'warning'});
const packages = new Set(Object.keys(result.metafile.inputs)
  .map((p) => p.match(/node_modules\/((?:@[^/]+\/)?[^/]+)\//)?.[1]).filter(Boolean));
writeFileSync('packages.txt', [...packages].sort().join('\n') + '\n');
"
while read -r pkg; do
  lic="$(ls node_modules/"$pkg"/LICEN[CS]E* node_modules/"$pkg"/license* 2>/dev/null | head -1 || true)"
  dest="$OUT/LICENSES/${pkg//\//__}.txt"
  if [ -n "$lic" ]; then cp "$lic" "$dest"
  else
    # Some packages ship no license file; record the license their package.json declares.
    spdx="$(node -p "require('./node_modules/$pkg/package.json').license || ''")"
    [ -n "$spdx" ] || { echo "No license for $pkg"; exit 1; }
    repo="$(node -p "const r=require('./node_modules/$pkg/package.json').repository; (r && (r.url || r)) || ''")"
    printf '%s is licensed %s (package.json "license"); the package ships no license file.\nSource: %s\n' "$pkg" "$spdx" "$repo" > "$dest"
  fi
done < packages.txt
cp node_modules/ol/ol.css "$OUT/ol.css"
sha="$(shasum -a 256 "$OUT/olmap.mjs" | cut -d' ' -f1)"
gz="$(gzip -9 -c "$OUT/olmap.mjs" | wc -c | tr -d ' ')"
{
  echo "# OpenLayers bundle"
  echo
  echo "Built by \`tools/ol_bundle/build.sh\` from the pins in \`tools/ol_bundle/package-lock.json\`:"
  echo "ol 10.11.0, ol-mapbox-style 13.11.0, ol-pmtiles 2.0.2, pmtiles 4.5.0 (esbuild 0.28.2)."
  echo
  echo "- \`olmap.mjs\` SHA-256: \`$sha\`, $gz bytes gzipped"
  echo "- Packages bundled (licenses in \`LICENSES/\`): $(paste -sd, packages.txt | sed 's/,/, /g')"
} > "$OUT/README.md"
rm packages.txt
echo "olmap.mjs sha256 $sha, gzipped $gz bytes"
