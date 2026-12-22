#!/bin/bash
set -e

echo "=== Syntax check ==="
python3 -c "
import re, subprocess, sys
content = open('templates/index.html').read()
script = re.search(r'<script>(.*?)</script>', content, re.DOTALL).group(1)
r = subprocess.run(['node', '--check', '/dev/stdin'], input=script.encode(), capture_output=True)
if r.returncode != 0:
    print('FAIL:', r.stderr.decode())
    sys.exit(1)
print('PASS  templates/index.html JS is valid')
"

echo ""
echo "=== Placeholder logic ==="
node tests/test_placeholder.js

echo ""
echo "=== Show-empty-days logic ==="
node tests/test_show_empty.js

echo ""
echo "=== Drawer navigation ID scoping ==="
node tests/test_drawer_nav.js

echo ""
echo "=== Map arc + chronology helpers ==="
node tests/test_map_arc.js

echo ""
echo "=== API tests ==="
pytest tests/test_api.py -v --tb=short
