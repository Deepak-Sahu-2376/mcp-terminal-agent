from contextlib import AsyncExitStack
from typing import List, Any
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from chatbot.agent.executor import console

def _recursive_remove_schema_key(d: Any):
    """Recursively removes the '$schema' key from a dictionary or list of dicts to prevent warnings in LLM connectors like Google GenAI."""
    if isinstance(d, dict):
        d.pop("$schema", None)
        for v in d.values():
            _recursive_remove_schema_key(v)
    elif isinstance(d, list):
        for item in d:
            _recursive_remove_schema_key(item)

async def load_tools(servers_config: dict, stack: AsyncExitStack) -> dict:
    """Initializes the MCP client and registers all server tools inside the AsyncExitStack, returning them grouped by server."""
    client = MultiServerMCPClient(servers_config)
    tools_by_server = {}
    
    # Temporarily redirect fd 2 to devnull to suppress subprocess stderr logs
    import os
    try:
        old_stderr = os.dup(2)
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull_fd, 2)
        os.close(devnull_fd)
    except Exception:
        old_stderr = None

    try:
        for server_name in servers_config:
            console.print(f"[bold cyan]● Connecting to '{server_name}'...[/bold cyan]")
            try:
                session = await stack.enter_async_context(client.session(server_name))
                server_tools = await load_mcp_tools(session)
                
                # Clean tool argument schemas to suppress '$schema' warnings on Google GenAI
                for tool in server_tools:
                    if hasattr(tool, "args_schema") and isinstance(tool.args_schema, dict):
                        _recursive_remove_schema_key(tool.args_schema)
                        
                tools_by_server[server_name] = server_tools
                console.print(f"  [green]✔ Connected to '{server_name}' successfully.[/green]")
            except Exception as e:
                console.print(f"  [bold red]✖ Failed to connect/load MCP server '{server_name}': {e}[/bold red]")
                tools_by_server[server_name] = []
    finally:
        # Restore original stderr
        if old_stderr is not None:
            try:
                os.dup2(old_stderr, 2)
                os.close(old_stderr)
            except Exception:
                pass
                
    return tools_by_server
