#/bin/bash

# ── Jaeger 链路追踪 ──
if ! pgrep -f "jaeger-2.19.0/jaeger" > /dev/null; then
    echo "[Jaeger] 启动中..."
    nohup /mnt/workspace/jaeger-2.19.0/jaeger --config=file:/mnt/workspace/jaeger-2.19.0/jaeger-config.yaml \
        > /mnt/workspace/jaeger-2.19.0/jaeger.log 2>&1 &
    sleep 2
    echo "[Jaeger] 已启动 (UI: http://localhost:16686)"
else
    echo "[Jaeger] 已在运行"
fi

# ── 后端 ──
. /mnt/workspace/venv/bin/activate
cd /mnt/workspace/project/smart-cs-multi-agent-main/python-impl
echo "[Backend] 启动中 (http://localhost:8001)"
uvicorn api.main:app --reload --port 8001
