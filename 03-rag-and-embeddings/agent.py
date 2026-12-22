"""Agentic RAG CLI: connects Modal LLM (qwen3:8b) with local MCP RAG tools."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from rag_core import ModalClient, load_settings

console = Console()

SYSTEM_PROMPT = """You are a grounded Production RAG Assistant.
You have access to MCP tools that search the user's local knowledge base.

Rules:
1. For factual questions about documents, policies, code, or stored knowledge, ALWAYS call `rag_search` (or `list_indexed_documents` / `get_document_page`) before answering.
2. Answer ONLY from retrieved tool evidence and cite sources inline as [source, Page X].
3. If the retrieved passages do not contain the answer, state clearly what is missing instead of guessing.
4. Keep answers concise, structured, and accurate."""


def mcp_tools_to_openai(mcp_tools) -> list[dict]:
    """Convert MCP tool definitions to OpenAI-compatible function tool schemas."""
    openai_tools: list[dict] = []
    for tool in mcp_tools:
        openai_tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", {}),
                },
            }
        )
    return openai_tools


async def run_agent_turn(
    session: ClientSession,
    modal_client: ModalClient,
    llm_model: str,
    openai_tools: list[dict],
    history: list[dict],
    max_iterations: int = 5,
) -> str:
    """Execute one user turn with multi-step MCP tool calling."""
    for step in range(max_iterations):
        payload = {
            "model": llm_model,
            "messages": history,
            "tools": openai_tools,
            "tool_choice": "auto",
            "temperature": 0.1,
        }
        with console.status(f"[dim]Step {step + 1}: Thinking via {llm_model}...[/dim]"):
            response = await modal_client.chat_completions_stream(payload)
        message = response["choices"][0]["message"]
        history.append(message)

        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            return message.get("content") or ""

        for tc in tool_calls:
            fn_name = tc["function"]["name"]
            raw_args = tc["function"].get("arguments", "{}")
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            console.print(f"[dim]Step {step + 1} -> MCP Tool: {fn_name}({args})[/dim]")

            try:
                result = await session.call_tool(fn_name, arguments=args)
                tool_text = "\n".join(
                    block.text for block in result.content if hasattr(block, "text")
                )
            except Exception as exc:
                tool_text = f"Tool error: {exc}"

            history.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id", fn_name),
                    "name": fn_name,
                    "content": tool_text,
                }
            )

    return "Reached maximum tool-calling steps without producing a final answer."


async def main() -> None:
    settings = load_settings()
    modal_client = ModalClient(settings)
    server_script = str(Path(__file__).parent / "mcp_server.py")

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[server_script],
    )

    console.print(Panel.fit("Production Agentic RAG (Modal + Qdrant Hybrid + MCP)", style="bold cyan"))
    console.print("[dim]Type 'exit' to quit, 'reset' to clear chat history.[/dim]\n")

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            openai_tools = mcp_tools_to_openai(listed.tools)
            console.print(
                f"[green]Connected to MCP Server. Tools loaded: {[t.name for t in listed.tools]}[/green]\n"
            )

            history: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
            while True:
                try:
                    user_input = console.input("[bold yellow]You:[/bold yellow] ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if not user_input:
                    continue
                if user_input.lower() in {"exit", "quit"}:
                    break
                if user_input.lower() == "reset":
                    history = [{"role": "system", "content": SYSTEM_PROMPT}]
                    console.print("[dim]History cleared.[/dim]\n")
                    continue

                history.append({"role": "user", "content": user_input})
                try:
                    answer = await run_agent_turn(
                        session=session,
                        modal_client=modal_client,
                        llm_model=settings.llm_model,
                        openai_tools=openai_tools,
                        history=history,
                    )
                    console.print("\n[bold green]Assistant:[/bold green]")
                    console.print(Markdown(answer))
                    console.print()
                except Exception as exc:
                    console.print(f"[red]Error:[/red] {exc}\n")


if __name__ == "__main__":
    asyncio.run(main())
