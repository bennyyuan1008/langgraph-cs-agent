"""
Gradio 聊天前端 — 连接 FastAPI 后端
"""
import httpx
import gradio as gr

API_URL = "http://localhost:8001/api/chat"
client = httpx.AsyncClient(timeout=60)


async def chat(message: str, history: list) -> str:
    """发送消息到后端并返回回复"""
    try:
        resp = await client.post(
            API_URL,
            json={"message": message, "user_id": "web"},
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("response", "抱歉，没有获取到回复")
    except Exception as e:
        return f"请求失败: {e}"


demo = gr.ChatInterface(
    chat,
    title="🤖 智能客服系统",
    description="基于 LangGraph 的多 Agent 智能客服",
    examples=[
        "商品规格怎么设置？",
        "我要退款",
        "怎么开户？",
        "门店异常处理按钮灰色",
    ],
)

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=False,
    )
