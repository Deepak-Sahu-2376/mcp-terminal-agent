import sys
import os
import argparse
import asyncio
from contextlib import AsyncExitStack
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

# prompt_toolkit imports
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion, WordCompleter
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.output import create_output
from prompt_toolkit.key_binding import KeyBindings

# Check if stdout is redirected and create a TTY output for prompt_toolkit if possible
_pt_output = None
_tty_file = None
if not sys.stdout.isatty():
    try:
        _tty_file = open('/dev/tty', 'w', encoding='utf-8')
        _pt_output = create_output(stdout=_tty_file)
    except OSError:
        pass

def write_raw_ansi(seq: str):
    if _tty_file:
        _tty_file.write(seq)
        _tty_file.flush()
    else:
        sys.stdout.write(seq)
        sys.stdout.flush()

# Define key bindings and helper functions for alternate screen buffers
alternate_screen_kb = KeyBindings()

@alternate_screen_kb.add('escape')
def _(event):
    event.app.exit(result=None)

class CommandCompleter(Completer):
    def __init__(self, commands):
        self.commands = commands

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        # Only suggest if the input starts with '/' and does not contain spaces
        if not text.startswith('/') or ' ' in text:
            return
        
        for cmd in self.commands:
            if cmd.lower().startswith(text.lower()):
                yield Completion(cmd, start_position=-len(text))

def create_pt_session(key_bindings=None, completer=None):
    session_kwargs = {}
    if key_bindings:
        session_kwargs["key_bindings"] = key_bindings
    if completer:
        session_kwargs["completer"] = completer
        session_kwargs["complete_while_typing"] = True
    if _pt_output:
        session_kwargs["output"] = _pt_output
    return PromptSession(**session_kwargs)

def enter_alternate_screen():
    write_raw_ansi("\x1b[?1049h\x1b[H\x1b[2J")

def exit_alternate_screen():
    write_raw_ansi("\x1b[?1049l")

# Ensure environment and configuration settings are initialized
import chatbot.config
from chatbot.config import PROMPTS_DIR
from chatbot.models.registry import get_model_registry, save_model_registry
from chatbot.models.factory import get_llm
from chatbot.mcp.config import get_mcp_servers_config, load_raw_mcp_config, save_raw_mcp_config
from chatbot.mcp.client import load_tools
from chatbot.agent.executor import run_agent_loop, extract_and_show_thinking, safe_get_content_str, console

from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich.markdown import Markdown
from rich.console import Group

async def select_model_interactive(registry: list) -> dict:
    enter_alternate_screen()
    
    # Render available models in a beautiful table
    table = Table(title="Available LLM Models", show_header=True, header_style="bold magenta")
    table.add_column("No.", style="dim", justify="right", width=4)
    table.add_column("ID", style="bold cyan")
    table.add_column("Model Name", style="green")
    table.add_column("Provider", style="yellow")
    table.add_column("Supports Tools", style="magenta")
    
    for i, m in enumerate(registry):
        supports_tools = "Yes" if m.get("supports_tools", True) else "No"
        table.add_row(str(i+1), m["id"], m["model_name"], m["provider"], supports_tools)
        
    console.print(table)
    
    session = create_pt_session(key_bindings=alternate_screen_kb)
    
    selected_model = None
    while True:
        try:
            choice = await session.prompt_async(ANSI("\n\x1b[1;37mSelect model number (or ESC to cancel): \x1b[0m"))
            if choice is None:
                break
            choice = choice.strip()
            if not choice:
                continue
            choice_idx = int(choice) - 1
            if 0 <= choice_idx < len(registry):
                selected_model = registry[choice_idx]
                break
            console.print(f"[bold red]Please select a number between 1 and {len(registry)}.[/bold red]")
        except ValueError:
            console.print("[bold red]Invalid input. Please enter a number.[/bold red]")
        except (KeyboardInterrupt, EOFError):
            break
            
    exit_alternate_screen()
    return selected_model

async def run_mcp_config_loop() -> bool:
    import shlex
    modified = False
    while True:
        enter_alternate_screen()
        console.print(Panel(
            "[bold cyan]MCP Servers Configuration (CRUD)[/bold cyan]\n\n"
            "Select an action:\n"
            "  [bold green]1[/bold green]. List configured MCP servers\n"
            "  [bold green]2[/bold green]. Add a new MCP server configuration\n"
            "  [bold green]3[/bold green]. Edit an existing MCP server configuration\n"
            "  [bold green]4[/bold green]. Delete an MCP server configuration\n"
            "  [bold green]5[/bold green]. Exit config menu\n\n"
            "Press ESC or choose 5 to exit.",
            title="[bold green]MCP Config Menu[/bold green]",
            border_style="green",
            expand=False
        ))
        
        session = create_pt_session(key_bindings=alternate_screen_kb)
        try:
            choice = await session.prompt_async(ANSI("\n\x1b[1;37mEnter choice (1-5): \x1b[0m"))
            if choice is None:
                break
            choice = choice.strip()
            if choice in ("5", ""):
                break
        except (KeyboardInterrupt, EOFError):
            break
            
        if choice == "1":
            # List
            enter_alternate_screen()
            raw_config = load_raw_mcp_config()
            mcp_servers = raw_config.get("mcpServers", {})
            
            table = Table(title="Configured MCP Servers", show_header=True, header_style="bold magenta")
            table.add_column("Server Name", style="bold cyan")
            table.add_column("Command", style="green")
            table.add_column("Arguments", style="yellow")
            table.add_column("Environment Variables", style="magenta")
            
            for name, cfg in mcp_servers.items():
                args_str = " ".join(cfg.get("args", []))
                env_str = ", ".join(f"{k}={v}" for k, v in cfg.get("env", {}).items())
                table.add_row(name, cfg.get("command", ""), args_str, env_str or "(None)")
                
            console.print(table)
            
            help_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                await help_session.prompt_async(ANSI("\n\x1b[2mPress ESC or Enter to return to menu...\x1b[0m"))
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "2":
            # Add
            enter_alternate_screen()
            console.print(Panel(
                "[bold green]Add New MCP Server[/bold green]\n"
                "Enter details below. Press ESC at any prompt to cancel.",
                border_style="green",
                expand=False
            ))
            
            add_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                # Prompt Server Name
                name = await add_session.prompt_async(ANSI("\x1b[1;36mServer ID/Name:\x1b[0m\n> "))
                if name is None or not name.strip():
                    continue
                name = name.strip()
                
                raw_config = load_raw_mcp_config()
                if "mcpServers" not in raw_config:
                    raw_config["mcpServers"] = {}
                if name in raw_config["mcpServers"]:
                    console.print(f"[bold red]Server '{name}' already exists![/bold red]")
                    await asyncio.sleep(1.5)
                    continue
                
                # Prompt Command
                command = await add_session.prompt_async(ANSI("\x1b[1;36mCommand (e.g. npx, python3, node):\x1b[0m\n> "))
                if command is None or not command.strip():
                    continue
                command = command.strip()
                
                # Prompt Args
                args_input = await add_session.prompt_async(ANSI("\x1b[1;36mArguments (space separated, or leave empty):\x1b[0m\n> "))
                if args_input is None:
                    continue
                args = shlex.split(args_input.strip())
                
                # Prompt Env
                env = {}
                console.print("\n[bold cyan]Environment Variables[/bold cyan]")
                console.print("Enter variables in KEY=VALUE format, one per line. Enter an empty line when done.")
                while True:
                    env_line = await add_session.prompt_async(ANSI("> "))
                    if env_line is None:
                        break
                    env_line = env_line.strip()
                    if not env_line:
                        break
                    if "=" in env_line:
                        ek, ev = env_line.split("=", 1)
                        env[ek.strip()] = ev.strip()
                    else:
                        console.print("[bold yellow]Invalid format. Use KEY=VALUE[/bold yellow]")
                
                raw_config["mcpServers"][name] = {
                    "command": command,
                    "args": args,
                    "env": env
                }
                save_raw_mcp_config(raw_config)
                modified = True
                console.print(f"\n[bold green]Successfully added MCP server '{name}'![/bold green]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "3":
            # Edit
            enter_alternate_screen()
            raw_config = load_raw_mcp_config()
            mcp_servers = raw_config.get("mcpServers", {})
            if not mcp_servers:
                console.print("[bold yellow]No MCP servers configured to edit.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            server_names = list(mcp_servers.keys())
            table = Table(title="Select Server to Edit", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Server Name", style="bold cyan")
            
            for idx, sname in enumerate(server_names):
                table.add_row(str(idx + 1), sname)
            console.print(table)
            
            edit_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                server_choice = await edit_session.prompt_async(ANSI("\n\x1b[1;37mSelect server number to edit (or ESC to cancel): \x1b[0m"))
                if server_choice is None or not server_choice.strip():
                    continue
                s_idx = int(server_choice) - 1
                if not (0 <= s_idx < len(server_names)):
                    console.print("[bold red]Invalid server number.[/bold red]")
                    await asyncio.sleep(1.5)
                    continue
                
                target_name = server_names[s_idx]
                target_cfg = mcp_servers[target_name]
                
                enter_alternate_screen()
                console.print(Panel(
                    f"Editing MCP Server: [bold cyan]{target_name}[/bold cyan]\n"
                    "Press Enter to keep the current value shown in brackets []. Press ESC to cancel.",
                    border_style="green",
                    expand=False
                ))
                
                # Command
                curr_cmd = target_cfg.get("command", "")
                cmd_input = await edit_session.prompt_async(ANSI(f"\x1b[1;36mCommand [{curr_cmd}]:\x1b[0m\n> "))
                if cmd_input is None:
                    continue
                cmd_val = cmd_input.strip() or curr_cmd
                
                # Args
                curr_args_str = " ".join(target_cfg.get("args", []))
                args_input = await edit_session.prompt_async(ANSI(f"\x1b[1;36mArguments [{curr_args_str}]:\x1b[0m\n> "))
                if args_input is None:
                    continue
                args_val = shlex.split(args_input.strip()) if args_input.strip() else target_cfg.get("args", [])
                
                # Env
                curr_env = target_cfg.get("env", {})
                env_val = dict(curr_env)
                
                console.print(f"\nCurrent Environment Variables: {env_val or '(None)'}")
                env_action = await edit_session.prompt_async(ANSI("\x1b[1;36mWould you like to (A)dd, (E)dit, (D)elete, or (K)eep env vars? [K]:\x1b[0m\n> "))
                if env_action is None:
                    continue
                env_action = env_action.strip().upper()
                
                if env_action == "A":
                    console.print("Enter KEY=VALUE pairs, one per line. Enter empty line when done.")
                    while True:
                        env_line = await edit_session.prompt_async(ANSI("> "))
                        if env_line is None:
                            break
                        env_line = env_line.strip()
                        if not env_line:
                            break
                        if "=" in env_line:
                            ek, ev = env_line.split("=", 1)
                            env_val[ek.strip()] = ev.strip()
                        else:
                            console.print("[bold yellow]Invalid format. Use KEY=VALUE[/bold yellow]")
                elif env_action == "E" and env_val:
                    for k, v in list(env_val.items()):
                        new_v = await edit_session.prompt_async(ANSI(f"{k} [{v}]: "))
                        if new_v is None:
                            break
                        if new_v.strip():
                            env_val[k] = new_v.strip()
                elif env_action == "D" and env_val:
                    console.print("Enter keys to delete (space separated):")
                    del_keys_input = await edit_session.prompt_async(ANSI("> "))
                    if del_keys_input:
                        for dk in del_keys_input.strip().split():
                            if dk in env_val:
                                del env_val[dk]
                
                mcp_servers[target_name] = {
                    "command": cmd_val,
                    "args": args_val,
                    "env": env_val
                }
                save_raw_mcp_config(raw_config)
                modified = True
                console.print(f"\n[bold green]Successfully updated MCP server '{target_name}'![/bold green]")
                await asyncio.sleep(1.5)
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "4":
            # Delete
            enter_alternate_screen()
            raw_config = load_raw_mcp_config()
            mcp_servers = raw_config.get("mcpServers", {})
            if not mcp_servers:
                console.print("[bold yellow]No MCP servers configured to delete.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            server_names = list(mcp_servers.keys())
            table = Table(title="Select Server to Delete", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Server Name", style="bold cyan")
            
            for idx, sname in enumerate(server_names):
                table.add_row(str(idx + 1), sname)
            console.print(table)
            
            del_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                server_choice = await del_session.prompt_async(ANSI("\n\x1b[1;37mSelect server number to delete (or ESC to cancel): \x1b[0m"))
                if server_choice is None or not server_choice.strip():
                    continue
                s_idx = int(server_choice) - 1
                if not (0 <= s_idx < len(server_names)):
                    console.print("[bold red]Invalid server number.[/bold red]")
                    await asyncio.sleep(1.5)
                    continue
                
                target_name = server_names[s_idx]
                
                confirm = await del_session.prompt_async(ANSI(f"\x1b[1;31mAre you sure you want to delete '{target_name}'? (y/N): \x1b[0m"))
                if confirm and confirm.strip().lower() == 'y':
                    del mcp_servers[target_name]
                    save_raw_mcp_config(raw_config)
                    modified = True
                    console.print(f"\n[bold green]Successfully deleted MCP server '{target_name}'![/bold green]")
                else:
                    console.print("\n[bold yellow]Deletion cancelled.[/bold yellow]")
                await asyncio.sleep(1.5)
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass

    exit_alternate_screen()
    return modified

async def run_model_config_loop():
    while True:
        enter_alternate_screen()
        console.print(Panel(
            "[bold cyan]LLM Models Configuration (CRUD)[/bold cyan]\n\n"
            "Select an action:\n"
            "  [bold green]1[/bold green]. List configured LLM models\n"
            "  [bold green]2[/bold green]. Add a new LLM model configuration\n"
            "  [bold green]3[/bold green]. Edit an existing LLM model configuration\n"
            "  [bold green]4[/bold green]. Delete an LLM model configuration\n"
            "  [bold green]5[/bold green]. Exit config menu\n\n"
            "Press ESC or choose 5 to exit.",
            title="[bold green]Model Config Menu[/bold green]",
            border_style="green",
            expand=False
        ))
        
        session = create_pt_session(key_bindings=alternate_screen_kb)
        try:
            choice = await session.prompt_async(ANSI("\n\x1b[1;37mEnter choice (1-5): \x1b[0m"))
            if choice is None:
                break
            choice = choice.strip()
            if choice in ("5", ""):
                break
        except (KeyboardInterrupt, EOFError):
            break
            
        if choice == "1":
            # List
            enter_alternate_screen()
            registry = get_model_registry()
            
            table = Table(title="Configured LLM Models", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Model ID", style="bold cyan")
            table.add_column("Model Name", style="green")
            table.add_column("Provider", style="yellow")
            table.add_column("Supports Tools", style="magenta")
            
            for idx, m in enumerate(registry):
                supports_tools = "Yes" if m.get("supports_tools", True) else "No"
                table.add_row(str(idx + 1), m.get("id", ""), m.get("model_name", ""), m.get("provider", ""), supports_tools)
                
            console.print(table)
            
            help_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                await help_session.prompt_async(ANSI("\n\x1b[2mPress ESC or Enter to return to menu...\x1b[0m"))
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "2":
            # Add
            enter_alternate_screen()
            console.print(Panel(
                "[bold green]Add New LLM Model Configuration[/bold green]\n"
                "Enter details below. Press ESC at any prompt to cancel.",
                border_style="green",
                expand=False
            ))
            
            add_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                # Prompt Model ID
                mid = await add_session.prompt_async(ANSI("\x1b[1;36mModel ID (unique identifier, e.g. gemini-custom):\x1b[0m\n> "))
                if mid is None or not mid.strip():
                    continue
                mid = mid.strip()
                
                registry = get_model_registry()
                if any(m["id"] == mid for m in registry):
                    console.print(f"[bold red]Model with ID '{mid}' already exists![/bold red]")
                    await asyncio.sleep(1.5)
                    continue
                
                # Prompt Provider
                provider = await add_session.prompt_async(ANSI("\x1b[1;36mProvider (google, openai, ollama, huggingface):\x1b[0m\n> "))
                if provider is None or not provider.strip():
                    continue
                provider = provider.strip().lower()
                
                # Prompt Model Name
                model_name = await add_session.prompt_async(ANSI("\x1b[1;36mModel Name (actual API/internal name):\x1b[0m\n> "))
                if model_name is None or not model_name.strip():
                    continue
                model_name = model_name.strip()
                
                # Prompt Supports Tools
                tools_input = await add_session.prompt_async(ANSI("\x1b[1;36mSupports Tools? (Y/n):\x1b[0m\n> "))
                if tools_input is None:
                    continue
                supports_tools = False if tools_input.strip().lower() == 'n' else True
                
                new_model = {
                    "id": mid,
                    "provider": provider,
                    "model_name": model_name,
                    "supports_tools": supports_tools
                }
                
                registry.append(new_model)
                save_model_registry(registry)
                console.print(f"\n[bold green]Successfully added LLM model '{mid}'![/bold green]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "3":
            # Edit
            enter_alternate_screen()
            registry = get_model_registry()
            if not registry:
                console.print("[bold yellow]No models configured to edit.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            table = Table(title="Select Model to Edit", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Model ID", style="bold cyan")
            table.add_column("Model Name", style="green")
            
            for idx, m in enumerate(registry):
                table.add_row(str(idx + 1), m["id"], m["model_name"])
            console.print(table)
            
            edit_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                model_choice = await edit_session.prompt_async(ANSI("\n\x1b[1;37mSelect model number to edit (or ESC to cancel): \x1b[0m"))
                if model_choice is None or not model_choice.strip():
                    continue
                m_idx = int(model_choice) - 1
                if not (0 <= m_idx < len(registry)):
                    console.print("[bold red]Invalid model number.[/bold red]")
                    await asyncio.sleep(1.5)
                    continue
                
                target_model = registry[m_idx]
                
                enter_alternate_screen()
                console.print(Panel(
                    f"Editing Model: [bold cyan]{target_model['id']}[/bold cyan]\n"
                    "Press Enter to keep the current value shown in brackets []. Press ESC to cancel.",
                    border_style="green",
                    expand=False
                ))
                
                # Model ID
                curr_id = target_model.get("id", "")
                id_input = await edit_session.prompt_async(ANSI(f"\x1b[1;36mModel ID [{curr_id}]:\x1b[0m\n> "))
                if id_input is None:
                    continue
                id_val = id_input.strip() or curr_id
                
                # Provider
                curr_provider = target_model.get("provider", "")
                provider_input = await edit_session.prompt_async(ANSI(f"\x1b[1;36mProvider [{curr_provider}]:\x1b[0m\n> "))
                if provider_input is None:
                    continue
                provider_val = provider_input.strip().lower() or curr_provider
                
                # Model Name
                curr_name = target_model.get("model_name", "")
                name_input = await edit_session.prompt_async(ANSI(f"\x1b[1;36mModel Name [{curr_name}]:\x1b[0m\n> "))
                if name_input is None:
                    continue
                name_val = name_input.strip() or curr_name
                
                # Supports Tools
                curr_tools = "Y" if target_model.get("supports_tools", True) else "n"
                tools_input = await edit_session.prompt_async(ANSI(f"\x1b[1;36mSupports Tools? [{curr_tools}]:\x1b[0m\n> "))
                if tools_input is None:
                    continue
                tools_val = target_model.get("supports_tools", True)
                if tools_input.strip():
                    tools_val = False if tools_input.strip().lower() == 'n' else True
                
                # Update
                target_model["id"] = id_val
                target_model["provider"] = provider_val
                target_model["model_name"] = name_val
                target_model["supports_tools"] = tools_val
                
                save_model_registry(registry)
                console.print(f"\n[bold green]Successfully updated Model '{id_val}'![/bold green]")
                await asyncio.sleep(1.5)
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "4":
            # Delete
            enter_alternate_screen()
            registry = get_model_registry()
            if not registry:
                console.print("[bold yellow]No models configured to delete.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            table = Table(title="Select Model to Delete", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Model ID", style="bold cyan")
            table.add_column("Model Name", style="green")
            
            for idx, m in enumerate(registry):
                table.add_row(str(idx + 1), m["id"], m["model_name"])
            console.print(table)
            
            del_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                model_choice = await del_session.prompt_async(ANSI("\n\x1b[1;37mSelect model number to delete (or ESC to cancel): \x1b[0m"))
                if model_choice is None or not model_choice.strip():
                    continue
                m_idx = int(model_choice) - 1
                if not (0 <= m_idx < len(registry)):
                    console.print("[bold red]Invalid model number.[/bold red]")
                    await asyncio.sleep(1.5)
                    continue
                
                target_model = registry[m_idx]
                
                confirm = await del_session.prompt_async(ANSI(f"\x1b[1;31mAre you sure you want to delete model '{target_model['id']}'? (y/N): \x1b[0m"))
                if confirm and confirm.strip().lower() == 'y':
                    registry.pop(m_idx)
                    save_model_registry(registry)
                    console.print(f"\n[bold green]Successfully deleted model '{target_model['id']}'![/bold green]")
                else:
                    console.print("\n[bold yellow]Deletion cancelled.[/bold yellow]")
                await asyncio.sleep(1.5)
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass

    exit_alternate_screen()

async def get_initial_model() -> dict:
    registry = get_model_registry()
    
    # 1. Parse command line arguments
    parser = argparse.ArgumentParser(description="Chatbot MCP CLI", add_help=False)
    parser.add_argument("-m", "--model", help="Model ID or index to select")
    args, _ = parser.parse_known_args()
    
    # 2. Check environment variables
    env_model = os.getenv("CHATBOT_MODEL")
    
    model_query = args.model or env_model
    
    if model_query:
        # Match index
        try:
            idx = int(model_query) - 1
            if 0 <= idx < len(registry):
                return registry[idx]
        except ValueError:
            pass
            
        # Match ID or model name
        for m in registry:
            if m["id"] == model_query or m["model_name"] == model_query:
                return m
                
        console.print(f"[bold red]Specified model '{model_query}' not found in registry. Falling back to interactive selection.[/bold red]")
        
    # Check if we are running in a non-interactive environment (redirected stdin)
    # or if stdout is redirected and we cannot access a controlling terminal.
    try:
        has_tty = os.path.exists('/dev/tty')
    except Exception:
        has_tty = False

    if not sys.stdin.isatty() or (not sys.stdout.isatty() and not has_tty):
        if registry:
            default_m = registry[0]
            console.print(f"[bold yellow]Non-interactive environment detected. Defaulting to first model: {default_m['id']}[/bold yellow]")
            return default_m
            
    return await select_model_interactive(registry)

def model_supports_tools(model_config: dict) -> bool:
    provider = model_config.get("provider")
    supports_tools = model_config.get("supports_tools", True)
    return (provider in ["google", "openai", "ollama"]) and supports_tools

def disable_model_tool_support(model_id: str):
    """Updates the model registry to set supports_tools to false for the given model ID."""
    try:
        registry = get_model_registry()
        modified = False
        for m in registry:
            if m.get("id") == model_id:
                if m.get("supports_tools") != False:
                    m["supports_tools"] = False
                    modified = True
                break
        if modified:
            save_model_registry(registry)
            console.print(f"[bold yellow]Automatically updated configuration: Marked model '{model_id}' as not supporting tools.[/bold yellow]")
    except Exception as ex:
        console.print(f"[dim red]Failed to update model config: {ex}[/dim red]")

async def run_system_prompt_loop(messages: list):
    """Interactive loop to select, create, view, edit, and delete system prompts."""
    # Ensure prompts directory exists
    os.makedirs(PROMPTS_DIR, exist_ok=True)
    
    while True:
        enter_alternate_screen()
        files = [f for f in os.listdir(PROMPTS_DIR) if f.endswith(".txt")]
        files.sort()
        
        # Check current active prompt
        current_prompt = None
        if messages and isinstance(messages[0], SystemMessage):
            current_prompt = messages[0].content
            
        console.print(Panel(
            "[bold cyan]System Prompts Manager[/bold cyan]\n\n"
            f"Active Prompt: [green]{current_prompt[:60] + '...' if current_prompt and len(current_prompt) > 60 else current_prompt or '(None)'}[/green]\n\n"
            "Select an action:\n"
            "  [bold green]1[/bold green]. List & Apply a system prompt file\n"
            "  [bold green]2[/bold green]. Create a new custom prompt file\n"
            "  [bold green]3[/bold green]. View a prompt file's content\n"
            "  [bold green]4[/bold green]. Edit a prompt file\n"
            "  [bold green]5[/bold green]. Delete a prompt file\n"
            "  [bold green]6[/bold green]. Clear active prompt for this session\n"
            "  [bold green]7[/bold green]. Exit manager\n\n"
            "Press ESC or choose 7 to exit.",
            title="[bold green]System Prompt Menu[/bold green]",
            border_style="green",
            expand=False
        ))
        
        session = create_pt_session(key_bindings=alternate_screen_kb)
        try:
            choice = await session.prompt_async(ANSI("\n\x1b[1;37mEnter choice (1-7): \x1b[0m"))
            if choice is None:
                break
            choice = choice.strip()
            if choice in ("7", ""):
                break
        except (KeyboardInterrupt, EOFError):
            break
            
        if choice == "1":
            # List & Apply
            enter_alternate_screen()
            if not files:
                console.print("[bold yellow]No prompt files found.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            table = Table(title="Select Prompt File to Apply", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Filename", style="bold cyan")
            
            for idx, f in enumerate(files):
                table.add_row(str(idx + 1), f)
            console.print(table)
            
            sel_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                sel = await sel_session.prompt_async(ANSI("\n\x1b[1;37mSelect number to apply (or ESC to cancel): \x1b[0m"))
                if sel is not None and sel.strip():
                    f_idx = int(sel.strip()) - 1
                    if 0 <= f_idx < len(files):
                        target_file = files[f_idx]
                        path = os.path.join(PROMPTS_DIR, target_file)
                        with open(path, "r", encoding="utf-8") as f_obj:
                            prompt_content = f_obj.read().strip()
                            
                        # Apply to messages
                        if messages and isinstance(messages[0], SystemMessage):
                            messages[0] = SystemMessage(content=prompt_content)
                        else:
                            messages.insert(0, SystemMessage(content=prompt_content))
                        
                        console.print(f"\n[bold green]Successfully applied prompt from '{target_file}'![/bold green]")
                        await asyncio.sleep(1.5)
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "2":
            # Create
            enter_alternate_screen()
            console.print(Panel(
                "[bold green]Create New Custom System Prompt[/bold green]\n"
                "Enter details below. Press ESC to cancel.",
                border_style="green",
                expand=False
            ))
            
            create_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                name = await create_session.prompt_async(ANSI("\x1b[1;36mFilename (e.g. qwen.txt or helper.txt):\x1b[0m\n> "))
                if name is None or not name.strip():
                    continue
                name = name.strip()
                if not name.endswith(".txt"):
                    name += ".txt"
                    
                path = os.path.join(PROMPTS_DIR, name)
                if os.path.exists(path):
                    console.print(f"[bold red]File '{name}' already exists![/bold red]")
                    await asyncio.sleep(1.5)
                    continue
                    
                prompt_text = await create_session.prompt_async(ANSI("\x1b[1;36mEnter system prompt text (multi-line supported):\x1b[0m\n> "))
                if prompt_text is None:
                    continue
                
                with open(path, "w", encoding="utf-8") as f_obj:
                    f_obj.write(prompt_text.strip())
                    
                console.print(f"\n[bold green]Successfully created custom prompt '{name}'![/bold green]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "3":
            # View
            enter_alternate_screen()
            if not files:
                console.print("[bold yellow]No prompt files found to view.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            table = Table(title="Select Prompt File to View", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Filename", style="bold cyan")
            
            for idx, f in enumerate(files):
                table.add_row(str(idx + 1), f)
            console.print(table)
            
            view_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                sel = await view_session.prompt_async(ANSI("\n\x1b[1;37mSelect number to view (or ESC to cancel): \x1b[0m"))
                if sel is not None and sel.strip():
                    f_idx = int(sel.strip()) - 1
                    if 0 <= f_idx < len(files):
                        target_file = files[f_idx]
                        path = os.path.join(PROMPTS_DIR, target_file)
                        with open(path, "r", encoding="utf-8") as f_obj:
                            content = f_obj.read()
                            
                        enter_alternate_screen()
                        console.print(Panel(
                            content,
                            title=f"[bold cyan]Content of '{target_file}'[/bold cyan]",
                            border_style="cyan",
                            expand=False
                        ))
                        
                        help_session = create_pt_session(key_bindings=alternate_screen_kb)
                        await help_session.prompt_async(ANSI("\n\x1b[2mPress ESC or Enter to return to menu...\x1b[0m"))
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "4":
            # Edit
            enter_alternate_screen()
            if not files:
                console.print("[bold yellow]No prompt files found to edit.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            table = Table(title="Select Prompt File to Edit", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Filename", style="bold cyan")
            
            for idx, f in enumerate(files):
                table.add_row(str(idx + 1), f)
            console.print(table)
            
            edit_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                sel = await edit_session.prompt_async(ANSI("\n\x1b[1;37mSelect number to edit (or ESC to cancel): \x1b[0m"))
                if sel is not None and sel.strip():
                    f_idx = int(sel.strip()) - 1
                    if 0 <= f_idx < len(files):
                        target_file = files[f_idx]
                        path = os.path.join(PROMPTS_DIR, target_file)
                        with open(path, "r", encoding="utf-8") as f_obj:
                            current_content = f_obj.read()
                            
                        enter_alternate_screen()
                        console.print(Panel(
                            current_content,
                            title=f"[bold cyan]Current Content of '{target_file}'[/bold cyan]",
                            border_style="cyan",
                            expand=False
                        ))
                        
                        new_content = await edit_session.prompt_async(ANSI("\x1b[1;36mEnter new system prompt (leave empty to cancel):\x1b[0m\n> "))
                        if new_content and new_content.strip():
                            with open(path, "w", encoding="utf-8") as f_obj:
                                f_obj.write(new_content.strip())
                            console.print(f"\n[bold green]Successfully updated '{target_file}'![/bold green]")
                            
                            # If this file is currently active, apply the changes immediately
                            if messages and isinstance(messages[0], SystemMessage):
                                if messages[0].content.strip() == current_content.strip():
                                    messages[0] = SystemMessage(content=new_content.strip())
                                    console.print("[bold yellow]Updated active session prompt with the new changes.[/bold yellow]")
                            
                            await asyncio.sleep(1.5)
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "5":
            # Delete
            enter_alternate_screen()
            if not files:
                console.print("[bold yellow]No prompt files found to delete.[/bold yellow]")
                await asyncio.sleep(1.5)
                continue
                
            table = Table(title="Select Prompt File to Delete", show_header=True, header_style="bold magenta")
            table.add_column("No.", justify="right", width=4)
            table.add_column("Filename", style="bold cyan")
            
            for idx, f in enumerate(files):
                table.add_row(str(idx + 1), f)
            console.print(table)
            
            del_session = create_pt_session(key_bindings=alternate_screen_kb)
            try:
                sel = await del_session.prompt_async(ANSI("\n\x1b[1;37mSelect number to delete (or ESC to cancel): \x1b[0m"))
                if sel is not None and sel.strip():
                    f_idx = int(sel.strip()) - 1
                    if 0 <= f_idx < len(files):
                        target_file = files[f_idx]
                        if target_file == "default.txt":
                            console.print("[bold red]Cannot delete 'default.txt' as it is the system default.[/bold red]")
                            await asyncio.sleep(1.5)
                            continue
                            
                        confirm = await del_session.prompt_async(ANSI(f"\x1b[1;31mAre you sure you want to delete '{target_file}'? (y/N): \x1b[0m"))
                        if confirm and confirm.strip().lower() == "y":
                            path = os.path.join(PROMPTS_DIR, target_file)
                            os.remove(path)
                            console.print(f"\n[bold green]Successfully deleted '{target_file}'.[/bold green]")
                        else:
                            console.print("\n[bold yellow]Deletion cancelled.[/bold yellow]")
                        await asyncio.sleep(1.5)
            except ValueError:
                console.print("[bold red]Please enter a valid number.[/bold red]")
                await asyncio.sleep(1.5)
            except (KeyboardInterrupt, EOFError):
                pass
                
        elif choice == "6":
            # Clear Active Prompt
            if messages and isinstance(messages[0], SystemMessage):
                messages.pop(0)
                console.print("[bold yellow]System prompt cleared for this session.[/bold yellow]")
            else:
                console.print("[bold yellow]No active system prompt to clear.[/bold yellow]")
            await asyncio.sleep(1.5)
            
    exit_alternate_screen()

async def main():
    selected_config = await get_initial_model()
    if not selected_config:
        sys.exit(0)
    
    messages = []
    
    # Load default system prompt at startup if it exists
    default_prompt_path = os.path.join(PROMPTS_DIR, "default.txt")
    if os.path.exists(default_prompt_path):
        try:
            with open(default_prompt_path, "r", encoding="utf-8") as f:
                d_prompt = f.read().strip()
                if d_prompt:
                    messages.append(SystemMessage(content=d_prompt))
        except Exception as e:
            console.print(f"[dim red]Failed to load default system prompt: {e}[/dim red]")
    
    while True:
        servers_config = get_mcp_servers_config()
        
        async with AsyncExitStack() as stack:
            # Connect to MCP servers with a beautiful status spinner
            with console.status("[bold cyan]Connecting to MCP servers and loading tools...[/bold cyan]") as status:
                tools_by_server = await load_tools(servers_config, stack)
                
            # Flatten the tools dictionary for LangChain LLM binding
            tools = []
            for server_tools in tools_by_server.values():
                tools.extend(server_tools)
                
            # Display the loaded tools in a nice Panel grouped by server
            group_elements = []
            for server_name, server_tools in tools_by_server.items():
                if not server_tools:
                    continue
                # Server header with color and tool count
                group_elements.append(f"[bold cyan]● {server_name}[/bold cyan] ({len(server_tools)} tools)")
                tool_names = [f"[green]✔[/green] {t.name}" for t in server_tools]
                group_elements.append(Columns(tool_names, width=30))
                # Spacer line between groups
                group_elements.append("")
                
            if group_elements and group_elements[-1] == "":
                group_elements.pop()
                
            console.print(Panel(
                Group(*group_elements) if group_elements else "No tools loaded.",
                title=f"[bold green]Successfully Loaded {len(tools)} MCP Tools[/bold green]",
                border_style="green",
                expand=False
            ))
            
            llm = get_llm(selected_config)
            
            model_supported = model_supports_tools(selected_config)
            agentic_enabled = model_supported
            llm_with_tools = None
            if agentic_enabled:
                try:
                    llm_with_tools = llm.bind_tools(tools)
                except Exception as e:
                    console.print(f"[bold yellow]⚠ Warning: Model does not support tool binding: {e}. Disabling Agentic Mode.[/bold yellow]")
                    agentic_enabled = False
                    selected_config["supports_tools"] = False
                    disable_model_tool_support(selected_config["id"])
            
            # Initialize PromptSession for the chat loop
            command_completer = CommandCompleter(["/model", "/systemPrompt", "/agentic", "/mcp", "/config_mcp", "/config_model", "/check_models", "/clear", "/exit", "/?"])
            
            session_kwargs = {
                "completer": command_completer,
                "complete_while_typing": True,
            }
            if _pt_output:
                session_kwargs["output"] = _pt_output
                
            session = PromptSession(**session_kwargs)

            console.print(Panel(
                f"Model: [bold cyan]{selected_config['id']}[/bold cyan] ({selected_config['model_name']})\n"
                f"Provider: [bold yellow]{selected_config['provider']}[/bold yellow]\n"
                f"Mode: [bold magenta]{'Agentic (Tool-enabled)' if agentic_enabled else 'Standard Chat'}[/bold magenta]\n\n"
                f"Type [bold red]'/model'[/bold red] to switch models mid-chat.\n"
                f"Type [bold red]'/systemPrompt'[/bold red] to configure/change the system prompt.\n"
                f"Type [bold red]'/agentic'[/bold red] to toggle agentic tool-calling on/off.\n"
                f"Type [bold red]'/mcp'[/bold red] to enable/disable MCP servers for this chat.\n"
                f"Type [bold red]'/config_mcp'[/bold red] to manage MCP server configurations.\n"
                f"Type [bold red]'/config_model'[/bold red] to manage LLM model configurations.\n"
                f"Type [bold red]'/clear'[/bold red] to clear the chat conversation history.\n"
                f"Type [bold red]'/check_models'[/bold red] to check tool-calling support on all models.\n"
                f"Type [bold red]'/exit'[/bold red] to end the session.\n"
                f"Type [bold red]'/?'[/bold red] to view all available commands.",
                title="[bold green]Chat Session Ready[/bold green]",
                border_style="green",
                expand=False
            ))
            
            reload_mcp = False
            exit_chat = False
            
            while True:
                try:
                    user_input = await session.prompt_async(ANSI("\n\x1b[1;32mYou:\x1b[0m "))
                except (KeyboardInterrupt, EOFError):
                    console.print()
                    exit_chat = True
                    break
                    
                if user_input.strip().lower() == "/exit":
                    exit_chat = True
                    break
                
                if not user_input.strip():
                    continue
                    
                if user_input.strip().lower() == "/?":
                    enter_alternate_screen()
                    table = Table(show_header=True, header_style="bold magenta")
                    table.add_column("Command", style="bold cyan")
                    table.add_column("Description", style="white")
                    table.add_row("/model", "Switch LLM models mid-conversation while preserving context.")
                    table.add_row("/systemPrompt", "Configure, change, or clear the system prompt for the chat session.")
                    table.add_row("/agentic", "Toggle Agentic (Tool-calling) mode on/off (if supported).")
                    table.add_row("/mcp", "Enable or disable specific MCP servers dynamically for this chat.")
                    table.add_row("/config_mcp", "Perform CRUD on MCP server configurations (Restart/Reload required).")
                    table.add_row("/config_model", "Perform CRUD on LLM model configurations.")
                    table.add_row("/check_models", "Verify and check tool-calling (Agentic) support for all registered models.")
                    table.add_row("/clear", "Clear chat conversation history while preserving system prompt.")
                    table.add_row("/exit", "End the current chat session and close the chatbot.")
                    table.add_row("/?", "Show this help menu detailing all available slash commands.")
                    console.print(Panel(
                        table,
                        title="[bold green]Chatbot MCP Slash Commands[/bold green]",
                        border_style="green",
                        expand=False
                    ))
                    
                    help_session = create_pt_session(key_bindings=alternate_screen_kb)
                    try:
                        await help_session.prompt_async(ANSI("\n\x1b[2mPress ESC or Enter to return to chat...\x1b[0m"))
                    except (KeyboardInterrupt, EOFError):
                        pass
                    exit_alternate_screen()
                    continue

                if user_input.strip().lower() == "/model":
                    new_config = await select_model_interactive(get_model_registry())
                    if new_config:
                        selected_config = new_config
                        llm = get_llm(selected_config)
                        model_supported = model_supports_tools(selected_config)
                        agentic_enabled = model_supported
                        llm_with_tools = None
                        if agentic_enabled:
                            try:
                                llm_with_tools = llm.bind_tools(tools)
                            except Exception as e:
                                console.print(f"[bold yellow]⚠ Warning: Model does not support tool binding: {e}. Disabling Agentic Mode.[/bold yellow]")
                                agentic_enabled = False
                                selected_config["supports_tools"] = False
                                disable_model_tool_support(selected_config["id"])
                        console.print(Panel(
                            f"Switched to Model: [bold cyan]{selected_config['id']}[/bold cyan] ({selected_config['model_name']})\n"
                            f"Provider: [bold yellow]{selected_config['provider']}[/bold yellow]\n"
                            f"Mode: [bold magenta]{'Agentic (Tool-enabled)' if agentic_enabled else 'Standard Chat'}[/bold magenta]\n\n"
                            f"Chat context has been preserved.",
                            title="[bold green]Model Switched[/bold green]",
                            border_style="green",
                            expand=False
                        ))
                    continue

                if user_input.strip().lower() in ["/systemprompt", "/system_prompt", "/system"]:
                    await run_system_prompt_loop(messages)
                    continue

                if user_input.strip().lower() == "/mcp":
                    enter_alternate_screen()
                    while True:
                        raw_config = load_raw_mcp_config()
                        mcp_servers = raw_config.get("mcpServers", {})
                        server_list = list(mcp_servers.keys())
                        
                        table = Table(title="Manage MCP Servers (Persistent)", show_header=True, header_style="bold magenta")
                        table.add_column("No.", justify="right", width=4)
                        table.add_column("Server Name", style="bold cyan")
                        table.add_column("Status", style="green")
                        table.add_column("Command", style="yellow")
                        
                        for idx, name in enumerate(server_list):
                            server_def = mcp_servers[name]
                            
                            # Check missing environment variables
                            has_missing_env = False
                            for k, v in server_def.get("env", {}).items():
                                if isinstance(v, str) and v.startswith("$"):
                                    if not os.getenv(v[1:]):
                                        has_missing_env = True
                            for arg in server_def.get("args", []):
                                if isinstance(arg, str) and arg.startswith("$"):
                                    if not os.getenv(arg[1:]):
                                        has_missing_env = True
                                        
                            if has_missing_env:
                                status = "[red]Unavailable (Missing Env Vars)[/red]"
                            elif server_def.get("enabled", True) is False:
                                status = "[yellow]Disabled[/yellow]"
                            else:
                                status = "[green]Enabled[/green]"
                                
                            cmd_str = f"{server_def.get('command', '')} {' '.join(server_def.get('args', []))}"
                            if len(cmd_str) > 40:
                                cmd_str = cmd_str[:37] + "..."
                            table.add_row(str(idx + 1), name, status, cmd_str)
                            
                        console.print(table)
                        console.print("\nInstructions:\n"
                                      "1. Enter one or more numbers (separated by space or comma) to toggle their states.\n"
                                      "   (e.g., '1' or '1, 2' or '1 3')\n"
                                      "2. Press ESC or Enter to exit back to chat.")
                        
                        mcp_choice_session = create_pt_session(key_bindings=alternate_screen_kb)
                        try:
                            choice = await mcp_choice_session.prompt_async(ANSI("\n\x1b[1;37mSelect number(s) to toggle (or ESC to cancel): \x1b[0m"))
                            if choice is None or not choice.strip():
                                break
                            
                            # Parse multiple choices (comma-separated or space-separated)
                            raw_input = choice.strip()
                            normalized_input = raw_input.replace(",", " ")
                            parts = normalized_input.split()
                            
                            if not parts:
                                break
                                
                            indices = []
                            for p in parts:
                                try:
                                    idx = int(p) - 1
                                    if 0 <= idx < len(server_list):
                                        indices.append(idx)
                                    else:
                                        console.print(f"[bold red]Invalid server number '{p}' ignored.[/bold red]")
                                except ValueError:
                                    console.print(f"[bold red]Non-integer input '{p}' ignored.[/bold red]")
                                    
                            if not indices:
                                await asyncio.sleep(1.5)
                                enter_alternate_screen()
                                continue
                                
                            any_modified = False
                            for s_idx in indices:
                                target_name = server_list[s_idx]
                                target_def = mcp_servers[target_name]
                                
                                # Check missing environment variables for selection
                                has_missing_env = False
                                for k, v in target_def.get("env", {}).items():
                                    if isinstance(v, str) and v.startswith("$"):
                                        if not os.getenv(v[1:]):
                                            has_missing_env = True
                                for arg in target_def.get("args", []):
                                    if isinstance(arg, str) and arg.startswith("$"):
                                        if not os.getenv(arg[1:]):
                                            has_missing_env = True
                                            
                                if has_missing_env:
                                    console.print(f"[bold red]Cannot toggle '{target_name}': Required environment variables are missing.[/bold red]")
                                    continue
                                    
                                # Toggle enabled field and save
                                current_state = target_def.get("enabled", True)
                                new_state = not current_state
                                target_def["enabled"] = new_state
                                any_modified = True
                                
                                if new_state:
                                    console.print(f"[bold green]Enabled MCP server '{target_name}' persistently.[/bold green]")
                                else:
                                    console.print(f"[bold yellow]Disabled MCP server '{target_name}' persistently.[/bold yellow]")
                            
                            if any_modified:
                                save_raw_mcp_config(raw_config)
                                reload_mcp = True
                                await asyncio.sleep(1.5)
                            break
                        except (KeyboardInterrupt, EOFError):
                            break
                            
                    exit_alternate_screen()
                    if reload_mcp:
                        break
                    continue

                if user_input.strip().lower() == "/config_mcp":
                    modified = await run_mcp_config_loop()
                    if modified:
                        reload_session = create_pt_session(key_bindings=alternate_screen_kb)
                        try:
                            reload_choice = await reload_session.prompt_async(
                                ANSI("\n\x1b[1;33mMCP Servers configuration modified. Reload MCP servers now? (Y/n): \x1b[0m")
                            )
                            if reload_choice is not None and reload_choice.strip().lower() != 'n':
                                reload_mcp = True
                                break
                        except (KeyboardInterrupt, EOFError):
                            pass
                    continue

                if user_input.strip().lower() == "/config_model":
                    await run_model_config_loop()
                    continue

                if user_input.strip().lower() in ["/check_models", "/checkmodels", "/check"]:
                    console.print("[bold cyan]Verifying tool-calling (Agentic) capability for all registered models...[/bold cyan]")
                    
                    from langchain_core.tools import tool
                    @tool
                    def dummy_tool(x: str) -> str:
                        """Dummy tool."""
                        return ""
                    test_tools = [dummy_tool]
                    
                    registry = get_model_registry()
                    
                    table = Table(title="Model Tool Support Verification", show_header=True, header_style="bold magenta")
                    table.add_column("Model ID", style="bold cyan")
                    table.add_column("Provider", style="yellow")
                    table.add_column("Status", style="green")
                    table.add_column("Notes", style="white")
                    
                    modified = False
                    
                    for m in registry:
                        mid = m["id"]
                        provider = m["provider"]
                        
                        try:
                            # 1. Skip models that require API keys if keys are missing
                            has_key = True
                            if provider == "google" and not os.getenv("GOOGLE_API_KEY"):
                                has_key = False
                            elif provider == "openai" and not os.getenv("OPENAI_API_KEY"):
                                has_key = False
                                
                            if not has_key:
                                table.add_row(mid, provider, "[yellow]Skipped[/yellow]", "Missing API Key")
                                continue
                                
                            # 2. Instantiate LLM and try binding tools locally
                            test_llm = get_llm(m)
                            test_llm.bind_tools(test_tools)
                            
                            # Successful: restore tool support
                            if m.get("supports_tools") == False:
                                m.pop("supports_tools", None)
                                modified = True
                            table.add_row(mid, provider, "[bold green]✔ Supported[/bold green]", "Ready for Agentic Mode")
                        except Exception as e:
                            # Unsuccessful: mark as false
                            if m.get("supports_tools") != False:
                                m["supports_tools"] = False
                                modified = True
                            # Simplify exception message for layout
                            err_str = str(e)
                            if len(err_str) > 50:
                                err_str = err_str[:47] + "..."
                            table.add_row(mid, provider, "[bold red]❌ Not Supported[/bold red]", err_str)
                            
                    if modified:
                        save_model_registry(registry)
                        console.print("[bold yellow]Model registry updated persistently.[/bold yellow]")
                        
                    console.print(table)
                    continue

                if user_input.strip().lower() == "/clear":
                    system_prompt_msg = None
                    if messages and isinstance(messages[0], SystemMessage):
                        system_prompt_msg = messages[0]
                    messages.clear()
                    if system_prompt_msg:
                        messages.append(system_prompt_msg)
                    console.print(Panel(
                        "Chat conversation history has been cleared." + 
                        (" (Active system prompt preserved)" if system_prompt_msg else ""),
                        title="[bold green]Chat Cleared[/bold green]",
                        border_style="green",
                        expand=False
                    ))
                    continue

                if user_input.strip().lower() == "/agentic":
                    if not model_supports_tools(selected_config):
                        console.print(f"[bold red]✖ Model '{selected_config['id']}' does not support tool calling or agentic mode.[/bold red]")
                    else:
                        agentic_enabled = not agentic_enabled
                        if agentic_enabled:
                            try:
                                llm_with_tools = llm.bind_tools(tools)
                                status_str = "[bold green]ENABLED[/bold green] (Tool-calling active)"
                                console.print(Panel(
                                    f"Agentic Mode is now: {status_str}",
                                    title="[bold green]Settings Changed[/bold green]",
                                    border_style="green",
                                    expand=False
                                ))
                            except Exception as e:
                                console.print(f"[bold yellow]⚠ Warning: Model does not support tool binding: {e}. Disabling Agentic Mode.[/bold yellow]")
                                agentic_enabled = False
                                llm_with_tools = None
                                selected_config["supports_tools"] = False
                                disable_model_tool_support(selected_config["id"])
                        else:
                            llm_with_tools = None
                            console.print(Panel(
                                "Agentic Mode is now: [bold yellow]DISABLED[/bold yellow] (Standard Chat active)",
                                title="[bold green]Settings Changed[/bold green]",
                                border_style="green",
                                expand=False
                            ))
                    continue

                messages.append(HumanMessage(content=user_input))
                
                try:
                    if agentic_enabled:
                        try:
                            final_response = await run_agent_loop(llm_with_tools, messages, tools)
                            console.print("\n[bold purple]Agent:[/bold purple]")
                            console.print(Markdown(safe_get_content_str(final_response)))
                        except Exception as e:
                            console.print(f"[bold yellow]⚠ Warning: Agentic execution failed. Disabling Agentic Mode. Error: {e}[/bold yellow]")
                            agentic_enabled = False
                            llm_with_tools = None
                            
                            # Fallback for non-agentic models
                            with console.status("[bold blue]Agent is invoking LLM (Fallback)...[/bold blue]"):
                                response = await llm.ainvoke(messages)
                            
                            # Check for thinking tag in non-agentic response (like DeepSeek-R1 fallback)
                            cleaned_content = extract_and_show_thinking(response.content)
                            response.content = cleaned_content
                            
                            console.print("\n[bold purple]Agent:[/bold purple]")
                            console.print(Markdown(safe_get_content_str(response.content)))
                            messages.append(response)
                    else:
                        # Fallback for non-agentic models
                        with console.status("[bold blue]Agent is invoking LLM...[/bold blue]"):
                            response = await llm.ainvoke(messages)
                        
                        # Check for thinking tag in non-agentic response (like DeepSeek-R1 fallback)
                        cleaned_content = extract_and_show_thinking(response.content)
                        response.content = cleaned_content
                        
                        console.print("\n[bold purple]Agent:[/bold purple]")
                        console.print(Markdown(safe_get_content_str(response.content)))
                        messages.append(response)
                except Exception as e:
                    console.print(f"[bold red]❌ Error: LLM invocation failed. Details: {e}[/bold red]")
                    # Remove the last human message from history since the call failed
                    if messages and isinstance(messages[-1], HumanMessage):
                        messages.pop()

            
            if exit_chat:
                break
            if reload_mcp:
                console.print("[bold yellow]Reloading MCP servers...[/bold yellow]")

