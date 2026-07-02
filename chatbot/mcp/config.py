import os
import json
from typing import Dict, Any
from chatbot.config import MCP_SERVERS_JSON_PATH

DEFAULT_MCP_CONFIG = {
    "mcpServers": {
        "filesystem": {
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-filesystem", "/home/deepak-sahu/Personals"],
            "env": {
                "MCP_ROOTS": "/home/deepak-sahu/Personals"
            }
        },
        "tinyfish": {
            "command": "npx",
            "args": ["-y", "tinyfish-mcp"],
            "env": {
                "TINYFISH_API_KEY": "$TINYFISH_API_KEY"
            }
        },
        "brave-search": {
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-brave-search"],
            "env": {
                "BRAVE_API_KEY": "$BRAVE_API_KEY"
            }
        },
        "context7": {
            "command": "npx",
            "args": ["-y", "@upstash/context7-mcp", "--api-key", "$CONTEXT7_API_KEY"],
            "env": {}
        }
    }
}

def load_raw_mcp_config() -> Dict[str, Any]:
    """Loads raw MCP config dictionary from file or creates default."""
    if not os.path.exists(MCP_SERVERS_JSON_PATH):
        save_raw_mcp_config(DEFAULT_MCP_CONFIG)
        return DEFAULT_MCP_CONFIG
    try:
        with open(MCP_SERVERS_JSON_PATH, "r") as f:
            return json.load(f)
    except Exception:
        # Fallback to default in case of error
        return DEFAULT_MCP_CONFIG

def save_raw_mcp_config(config: Dict[str, Any]):
    """Saves raw MCP config dictionary to file."""
    with open(MCP_SERVERS_JSON_PATH, "w") as f:
        json.dump(config, f, indent=2)

def get_mcp_servers_config() -> Dict[str, Any]:
    """Generates the dictionary configuration for MCP servers after expanding environment variables and filtering inactive ones."""
    raw_config = load_raw_mcp_config()
    mcp_servers = raw_config.get("mcpServers", {})
    
    common_env = {
        "DOTENVX_LOG_LEVEL": "error",
        "DOTENV_CONFIG_QUIET": "true"
    }
    
    servers_config = {}
    
    for server_name, server_def in mcp_servers.items():
        if server_def.get("enabled", True) is False:
            continue
            
        # Check if any required environment variable is missing
        # We look at all strings starting with '$' in env and args.
        # If any of them is empty/None in the environment, we skip the server.
        has_missing_env = False
        
        # 1. Expand env
        env = {}
        for k, v in server_def.get("env", {}).items():
            if isinstance(v, str) and v.startswith("$"):
                env_name = v[1:]
                env_val = os.getenv(env_name)
                if not env_val:
                    has_missing_env = True
                env[k] = env_val or ""
            else:
                env[k] = v
        
        # 2. Expand args
        args = []
        for arg in server_def.get("args", []):
            if isinstance(arg, str) and arg.startswith("$"):
                env_name = arg[1:]
                env_val = os.getenv(env_name)
                if not env_val:
                    has_missing_env = True
                args.append(env_val or "")
            else:
                args.append(arg)
                
        if has_missing_env:
            # Skip loading this server
            continue
            
        # Add common env
        env.update(common_env)
        
        servers_config[server_name] = {
            "transport": "stdio", # default to stdio
            "command": server_def.get("command", ""),
            "args": args,
            "env": env
        }
        
    return servers_config
