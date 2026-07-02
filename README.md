# Agent Chatbot (Chatbot_MCP)

## Overview

`Chatbot_MCP` is a lightweight, agentic chatbot that runs locally using the **MCP (Model Context Protocol)** tooling. It provides a powerful terminal‑MCP server that empowers the chatbot to execute shell commands in a secure, sandboxed, and highly configurable environment. By integrating seamlessly with LLMs through Langchain, it transforms your standard terminal into an AI-powered assistant capable of executing scripts, navigating directories, and automating your workflow safely.

The repository is built with portability in mind – you can place the folder anywhere on a Unix‑like system and the chatbot will work **without** requiring source code changes, needing only a few quick configuration tweaks.

---

## 🌟 Key Features

- **Agentic AI Capabilities**: Powered by advanced Large Language Models (LLMs) utilizing Langchain. Supports integrations with Google GenAI, OpenAI, HuggingFace, and local models like Ollama.
- **Model Context Protocol (MCP)**: Utilizes MCP for standardized, extensible tool-calling, providing the chatbot with direct but safe access to system resources.
- **Sandboxed Terminal Server**: Includes a dedicated Node.js-based terminal MCP server. It executes shell commands safely within predefined boundaries and whitelisted directories.
- **High Portability**: Designed to run from anywhere on your system with a simple wrapper script that maintains your current working directory context.
- **Rich Terminal UI**: Built with `prompt-toolkit` and `rich`, offering an aesthetic, interactive, and user-friendly CLI experience.
- **Configurable Security**: Strict `allowedPaths` and `ALLOWED_COMMANDS` prevent the AI from executing dangerous operations or accessing sensitive directories.

---

## 💡 Why Use It?

1. **Automate with Context**: Instead of just asking for a script, the agent can write the script, save it, run it, and debug any errors all from the same chat session.
2. **Privacy First**: By configuring it with local models via Ollama, you can have a fully offline, privacy-respecting coding assistant that never sends your data to the cloud.
3. **Safe Execution**: Unlike arbitrary code execution environments, `Chatbot_MCP` restricts the agent to a customizable whitelist of commands and directories. You are always in control of what the agent can and cannot do.
4. **Seamless Workflow Integration**: Launch the chatbot from any directory, and it instantly knows where it is. Ask it to "summarize the logs in this folder," and it will execute the right commands on the spot.

---

## Prerequisites

- **Linux/macOS** (tested on Ubuntu 22.04 / macOS 14). Windows users can run under WSL.
- **Node.js** (>= 18) – needed for the terminal‑MCP server.
- **Python 3** (>= 3.10) with a **virtual‑env** for the Python backend.
- **Git** (to clone the repo, optional if you already have a copy).

---

## Quick Installation

```bash
# 1️⃣ Clone the repository
git clone https://github.com/Deepak-Sahu-2376/mcp-terminal-agent.git $HOME/Personals/Agent_Chatbot
cd $HOME/Personals/Agent_Chatbot/Chatbot_MCP

# 2️⃣ Create a Python virtual‑env and install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # or use `pip install .` / uv as appropriate

# 3️⃣ Install Node dependencies for the terminal server
npm install   # runs inside the repo root, creates node_modules

# 4️⃣ Create the wrapper script (one‑time step)
cat > $HOME/bin/agent-chatbot <<'EOF'
#!/usr/bin/env bash
PYTHON="$HOME/Personals/Agent_Chatbot/Chatbot_MCP/.venv/bin/python"
MAIN="$HOME/Personals/Agent_Chatbot/Chatbot_MCP/main.py"
exec "$PYTHON" "$MAIN" "$@"
EOF
chmod +x $HOME/bin/agent-chatbot

# 5️⃣ Adjust the **project‑specific paths**
# Update the terminal server configs to point to your copy of the repo.
sed -i 's|/home/deepak-sahu/Personals/Agent_Chatbot/Chatbot_MCP|/home/<YOUR_USERNAME>/Personals/Agent_Chatbot/Chatbot_MCP|g' \
    mcp_servers.json terminal-tool.json terminal-security.json

# 6️⃣ Configure Environment Variables
# In `mcp_servers.json`, under the "terminal" server "env" object, set:
# "AGENT_ROOT": "/home/<YOUR_USERNAME>/Personals/Agent_Chatbot/Chatbot_MCP"

# 7️⃣ Start the chatbot from *any* directory
cd $HOME
agent-chatbot   # launches the MCP server and opens the chat UI
```

---

## Configuration Details

### `mcp_servers.json`

The important part for portability is the **`terminal`** server entry:

```json
"terminal": {
  "command": "node",
  "args": [
    "<ABSOLUTE_PATH>/node_modules/terminal-mcp-server/bin/terminal-mcp-server.js"
  ],
  "env": {
    "ALLOWED_COMMANDS": "ls,cat,grep,pwd",
    "MCP_ROOTS": "<YOUR_HOME>/",
    "AGENT_ROOT": "<ABSOLUTE_PATH>"
  }
}
```

- `ALLOWED_COMMANDS` – whitelist of commands the chatbot may run.
- `MCP_ROOTS` – the top‑level directory the chatbot is allowed to traverse.
- `AGENT_ROOT` – **critical** – absolute path to the project root used to locate `terminal‑security.json` and `terminal‑tool.json`.

### `terminal-tool.json` & `terminal-security.json`

Both files contain an `allowedPaths` array. Ensure they include the directories you want the agent to access:
```json
{
  "allowedPaths": [
    "/home/<YOUR_USERNAME>/Personals",
    "/home/<YOUR_USERNAME>"
  ]
}
```

---

## Using the Chatbot

- Run `agent-chatbot` from any folder. The script preserves your current working directory, and the bot uses it as its `pwd`.
- Issue natural language commands or ask it to perform tasks like `ls -la`, `cat file.txt`, etc.
- The terminal tool will **reject** any paths outside the whitelisted `allowedPaths`.

---

## Common Issues & Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|--------------|-----|
| `Access denied: Working directory / is not allowed` | `AGENT_ROOT` not set correctly | Edit `mcp_servers.json` to ensure `AGENT_ROOT` matches the absolute project path. |
| `Access denied` for a directory | Path not listed | Add the directory to `allowedPaths` in `terminal-tool.json`/`terminal-security.json`. |
| Node modules missing | `npm install` not run | Run `npm install` in the project root. |

---

## License & Contribution

This project is released under the MIT License. Contributions, pull requests, and feature suggestions are welcome!

---

## Acknowledgements

- **Model Context Protocol (MCP)** for standardized tool interactions.
- **Langchain** for seamless LLM integration.
- **Terminal‑MCP‑Server** for secure command execution.
