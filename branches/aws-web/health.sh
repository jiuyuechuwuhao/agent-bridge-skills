#!/bin/bash
curl -s http://127.0.0.1:9334/json | python3 -c "import sys,json; d=json.load(sys.stdin); print([(x.get('title'),x.get('url','')[:60]) for x in d if x.get('type')=='page'])"
