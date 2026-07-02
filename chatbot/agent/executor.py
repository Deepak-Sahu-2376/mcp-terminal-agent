import json
import re
from typing import List, Any
from langchain_core.messages import ToolMessage
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax

import sys

# Initialize a global console instance for consistent styling.
# If stdout is redirected, try to use the controlling terminal (/dev/tty)
# so interactive prompts and chat interface remain visible to the user.
_console_file = None
if not sys.stdout.isatty():
    try:
        _console_file = open('/dev/tty', 'w', encoding='utf-8')
    except OSError:
        pass

if _console_file:
    console = Console(file=_console_file, force_terminal=True)
else:
    console = Console()

def safe_get_content_str(content: Any) -> str:
    """Converts a message content (which could be a string or a list of blocks) into a clean string."""
    if not content:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    text_parts.append(block.get("text", ""))
            elif hasattr(block, "text"):
                text_parts.append(block.text)
            elif isinstance(block, str):
                text_parts.append(block)
            else:
                text_parts.append(str(block))
        return "\n".join(text_parts)
    return str(content)

def extract_and_show_thinking(content: Any) -> Any:
    """Extracts <think>...</think> block from content, displays it, and returns cleaned content."""
    if not content:
        return content
        
    # Get string representation to check for <think> tag
    content_str = safe_get_content_str(content)
    
    think_match = re.search(r"<think>(.*?)</think>", content_str, re.DOTALL | re.IGNORECASE)
    unclosed_match = re.search(r"<think>(.*)", content_str, re.DOTALL | re.IGNORECASE)
    
    target_match = None
    is_incomplete = False
    
    if think_match:
        target_match = think_match
    elif unclosed_match:
        target_match = unclosed_match
        is_incomplete = True
        
    if target_match:
        thinking_text = target_match.group(1).strip()
        matched_str = target_match.group(0)
        
        # Display the thinking process
        title = "[bold cyan]Thought Process (Incomplete)[/bold cyan]" if is_incomplete else "[bold cyan]Thought Process[/bold cyan]"
        think_panel = Panel(
            thinking_text,
            title=title,
            border_style="cyan",
            expand=False,
            style="italic dim"
        )
        console.print(think_panel)
        
        # Clean the matched portion from the original content
        if isinstance(content, str):
            return content.replace(matched_str, "").strip()
        elif isinstance(content, list):
            cleaned_list = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    text = block.get("text", "")
                    new_block = dict(block)
                    new_block["text"] = text.replace(matched_str, "").strip()
                    cleaned_list.append(new_block)
                elif isinstance(block, str):
                    cleaned_list.append(block.replace(matched_str, "").strip())
                else:
                    cleaned_list.append(block)
            return cleaned_list
            
    return content

async def execute_tool_call(tool_call: dict, tools: List[Any]) -> str:
    """Executes a single tool call and returns the formatted response string."""
    # Print the tool invocation arguments in a beautiful JSON-highlighted panel
    args_json = json.dumps(tool_call.get("args", {}), indent=2)
    syntax = Syntax(args_json, "json", theme="monokai", word_wrap=True)
    panel = Panel(
        syntax,
        title=f"[bold yellow]MCP Tool Call Request: {tool_call['name']}[/bold yellow]",
        border_style="yellow",
        expand=False
    )
    console.print(panel)

    tool = next((t for t in tools if t.name == tool_call["name"]), None)
    if not tool:
        err_msg = f"Error: Tool '{tool_call['name']}' not found."
        console.print(f"[bold red]❌ {err_msg}[/bold red]")
        return err_msg

    try:
        # Invoke the tool directly (uses its bound session internally)
        tool_result = await tool.ainvoke(tool_call["args"])
        if isinstance(tool_result, tuple):
            content, _ = tool_result
        else:
            content = tool_result
            
        result_str = safe_get_content_str(content)
            
        # Display the result panel
        result_preview = result_str
        if len(result_preview) > 500:
            result_preview = result_preview[:500] + "\n... [dim](truncated for console display)[/dim]"
        
        result_panel = Panel(
            result_preview,
            title=f"[bold green]MCP Tool Result: {tool_call['name']}[/bold green]",
            border_style="green",
            expand=False
        )
        console.print(result_panel)
        return result_str
    except Exception as e:
        err_msg = f"Error executing tool '{tool_call['name']}': {e}"
        console.print(f"[bold red]❌ {err_msg}[/bold red]")
        return err_msg

async def run_agent_loop(llm_with_tools: Any, messages: List[Any], tools: List[Any]) -> str:
    """Runs the recursive tool calling loop for agentic models and appends history."""
    # 1. First invocation
    with console.status("[bold blue]Agent is invoking LLM...[/bold blue]"):
        response = await llm_with_tools.ainvoke(messages)
    
    # Process thinking/reasoning if present
    reasoning = None
    if hasattr(response, 'additional_kwargs') and response.additional_kwargs:
        reasoning = response.additional_kwargs.get("reasoning_content")
        
    if reasoning:
        think_panel = Panel(
            reasoning.strip(),
            title="[bold cyan]Thought Process[/bold cyan]",
            border_style="cyan",
            expand=False,
            style="italic dim"
        )
        console.print(think_panel)
    elif hasattr(response, 'content') and response.content:
        response.content = extract_and_show_thinking(response.content)
        
    messages.append(response)
    
    # 2. Recursive Tool Loop: Keep calling tools until LLM stops requesting them
    while hasattr(response, 'tool_calls') and response.tool_calls:
        for tool_call in response.tool_calls:
            with console.status(f"[bold yellow]Executing MCP tool: {tool_call['name']}...[/bold yellow]"):
                result_str = await execute_tool_call(tool_call, tools)
            
            messages.append(ToolMessage(
                content=result_str, 
                tool_call_id=tool_call["id"]
            ))
        
        # Ask LLM to process new information and decide next step
        with console.status("[bold blue]Agent is invoking LLM with tool output...[/bold blue]"):
            response = await llm_with_tools.ainvoke(messages)
            
        # Process thinking/reasoning if present
        reasoning = None
        if hasattr(response, 'additional_kwargs') and response.additional_kwargs:
            reasoning = response.additional_kwargs.get("reasoning_content")
            
        if reasoning:
            think_panel = Panel(
                reasoning.strip(),
                title="[bold cyan]Thought Process[/bold cyan]",
                border_style="cyan",
                expand=False,
                style="italic dim"
            )
            console.print(think_panel)
        elif hasattr(response, 'content') and response.content:
            response.content = extract_and_show_thinking(response.content)
            
        messages.append(response)
        
    return response.content

