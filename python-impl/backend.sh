#/bin/bash
. /mnt/workspace/venv/bin/activate
cd /mnt/workspace/project/smart-cs-multi-agent-main/python-impl
uvicorn api.main:app --reload --port 8001
