<!-- MultiSim MCP, developed by London Yount. https://github.com/LondonYount/NI-MultiSim-MCP | Copyright 2026 London Yount | Apache-2.0 -->
# MultiSim MCP: Setup Guide

Zero-to-running instructions for **Windows with only PowerShell**. No experience with MCP tools is needed. Follow the
sections in order. Every step is a copy-paste PowerShell command, followed by a way to check that it worked.

Works with **Claude Code** and with **Codex**, OpenAI's agent, which is also inside the ChatGPT desktop app. You need only
one of them, and you can connect both.

> **What is an MCP?** A small program that gives an AI agent extra abilities. This one lets it work with NI Multisim on
> your computer. You type a request in plain English, and the circuit is built, simulated and saved for you.

> Run these in **PowerShell** (your prompt shows `PS C:\Users\YourName>`). To open it, press the Windows key, type
> `PowerShell` and press Enter. You do **not** need "Run as administrator" unless a step says so.

---

## 0. What you need

| # | Thing | Required? | Why |
|---|---|---|---|
| 1 | **Windows 10 or 11** | Required | Multisim only runs on Windows |
| 2 | **NI Multisim**, installed and activated | Required | It does the simulating. Tested with version 14.3 |
| 3 | **Python 3.12, 32-bit** | Required | Multisim's automation interface is 32-bit, so Python must be too |
| 4 | **Claude Code** with a paid Claude account, **or Codex / the ChatGPT desktop app** with a ChatGPT account | One of them | Understands your request and runs the tool |

> **The websites will not work.** Multisim runs on your computer, and claude.ai or chatgpt.com in a browser cannot start a
> program there. Use one of the apps above.

You do **not** need Git, Node.js, administrator rights or an API key.

---

## 1. Check Multisim

Open Multisim once from the Start menu. It must start without asking for activation. Then close it.

Keep the sample circuits that NI installs with it. The tool makes its parts library from them on your computer.

**Check:**

```powershell
Test-Path "Registry::HKEY_CLASSES_ROOT\MultisimInterface.MultisimApp"
Test-Path "$env:PUBLIC\Documents\National Instruments\Circuit Design Suite 14.3\samples"
```

Both should print `True`. If one prints `False`, see [Troubleshooting](#9-troubleshooting).

---

## 2. Install Python (32-bit)

```powershell
winget install --id Python.Python.3.12 --architecture x86 --scope user
```

This can stand beside any Python you already have.

**Check:**

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python312-32\python.exe" -c "import struct; print(struct.calcsize('P') * 8)"
```

It should print `32`.

> No `winget`? Download **Windows installer (32-bit)** from <https://www.python.org/downloads/release/python-31210/>
> and run it with the default choices. Later 3.12 versions have no Windows installer.

---

## 3. Install MultiSim MCP

These commands make a folder for the tool in your user folder and install it there. Paste them one at a time:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python312-32\python.exe" -m venv "$env:USERPROFILE\multisim-mcp"
```

```powershell
& "$env:USERPROFILE\multisim-mcp\Scripts\python.exe" -m pip install --prefer-binary "https://github.com/LondonYount/NI-MultiSim-MCP/archive/refs/heads/main.zip"
```

**Check:**

```powershell
& "$env:USERPROFILE\multisim-mcp\Scripts\python.exe" -m pip show multisim-tool
```

It should show the version and `Author: London Yount`.

> Keep `--prefer-binary`. Without it, the installation can stop with an error on 32-bit Python.

> Install it only from this link. A different project uses a similar name on Python's public package site.

---

## 4. Install your agent

Do **4A** for Claude or **4B** for ChatGPT/Codex. If you already have the one you want, go to section 5.

### 4A. Claude Code

**Account note:** Claude Code needs a paid Claude plan or a Console account. The free plan does not include it.

```powershell
irm https://claude.ai/install.ps1 | iex
```

**Close and reopen PowerShell**, then check it and sign in:

```powershell
claude --version
claude
```

The first start opens your browser to sign in. When you are signed in, type `/exit` to return to PowerShell.

### 4B. Codex or the ChatGPT desktop app

**Account note:** Sign in with your ChatGPT account. Your plan decides how much you can use it.

For the terminal:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
```

**Close and reopen PowerShell**, then check it and sign in:

```powershell
codex --version
codex
```

Choose **Sign in with ChatGPT**. When you are signed in, type `/quit` to return to PowerShell.

Prefer a window to a terminal? Install the ChatGPT desktop app and sign in there:

```powershell
winget install --id 9PLM9XGG6VKS -s msstore
```

The desktop app, the Codex terminal and the Codex editor extension share their settings, so section 5B is needed only once.

---

## 5. Connect the two

### 5A. Claude Code

```powershell
claude mcp add --scope user multisim -- "$env:USERPROFILE\multisim-mcp\Scripts\python.exe" -m multisim_tool
```

`--scope user` makes it available in every folder.

**Check:**

```powershell
claude mcp list
```

The line for `multisim` should say it is connected. If it says `Not checked (folder not trusted)`, that is fine too: Claude checks
the connection only in a folder you trust. In section 6 you start Claude in your own folder; type `/mcp` there to see it connected.

### 5B. Codex or the ChatGPT desktop app

**With the `codex` command:**

```powershell
codex mcp add multisim -- "$env:USERPROFILE\multisim-mcp\Scripts\python.exe" -m multisim_tool
```

Codex stops a tool after 60 seconds, but a large drawing can take a few minutes. This allows ten minutes. Paste it as one block:

```powershell
$file = "$env:USERPROFILE\.codex\config.toml"
$text = [IO.File]::ReadAllText($file)
if ($text -notmatch '\[mcp_servers\.multisim\]\s+startup_timeout_sec') {
    $text = $text.Replace('[mcp_servers.multisim]', "[mcp_servers.multisim]`nstartup_timeout_sec = 60`ntool_timeout_sec = 600")
    [IO.File]::WriteAllText($file, $text)
}
```

**Check:**

```powershell
codex mcp get multisim
```

It should show `enabled: true`, `startup_timeout_sec: 60` and `tool_timeout_sec: 600`.

**With only the desktop app:** press the Windows key, type `notepad`, open `C:\Users\YourName\.codex\config.toml` (create it if
it is not there), and add these lines at the end. Replace `YourName`:

```toml
[mcp_servers.multisim]
command = 'C:\Users\YourName\multisim-mcp\Scripts\python.exe'
args = ["-m", "multisim_tool"]
startup_timeout_sec = 60
tool_timeout_sec = 600
```

Restart the app. **Settings > MCP servers** should list `multisim` as enabled, and typing `/mcp` in a chat shows it too.

> Keep the agent on **Windows native** in the app's settings. Inside WSL it cannot reach Multisim.

---

## 6. Your first circuit

Make a folder for your circuits and start your agent there:

```powershell
mkdir "$env:USERPROFILE\Documents\Circuits" -Force
cd "$env:USERPROFILE\Documents\Circuits"
claude
```

The agent may ask whether you trust this folder. It is your own new folder, so say yes.

With Codex, type `codex` in the last line instead. In the ChatGPT desktop app, open that folder as a project.

Then type:

> *Design a common emitter amplifier with a gain of 20 and save it in this folder.*

The agent may ask before it uses a tool for the first time. Choose to allow it.

**The first request takes longer,** because the parts library is made from your own Multisim. Later requests usually take
a few seconds to half a minute. You get a `.ms14` file to open in Multisim, a picture, and the calculation behind it.

> **Which model?** A mid-range model, such as Claude Sonnet, is enough for these jobs and costs less than the largest one.
> The smallest models misread circuit pictures more often.

More to try:

> *Build an inverting op-amp with a gain of 10 and tell me its bandwidth.*
>
> *Measure C:\path\to\my circuit.ms14 and explain why the output clips.*
>
> *Here is a picture of a circuit. Rebuild it in Multisim.* (drag the picture into the window, or paste it)

---

## 7. Update

Close Claude Code, Codex and the ChatGPT app, then run:

```powershell
& "$env:USERPROFILE\multisim-mcp\Scripts\python.exe" -m pip install --upgrade --force-reinstall --no-deps "https://github.com/LondonYount/NI-MultiSim-MCP/archive/refs/heads/main.zip"
```

The check in section 3 shows the version you have now.

---

## 8. Uninstall

Disconnect it from the agent you use:

```powershell
claude mcp remove --scope user multisim
```

```powershell
codex mcp remove multisim
```

Then remove the tool:

```powershell
Remove-Item -Recurse "$env:USERPROFILE\multisim-mcp"
Remove-Item -Recurse "$env:LOCALAPPDATA\MultiSim MCP"
```

The last line removes the parts library and any parts you added. Your circuits are not touched.

---

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| `'claude'` or `'codex' is not recognized` | Close and reopen PowerShell. If it stays, repeat section 4. |
| `irm ... is not recognized` | You are in Command Prompt. Open **PowerShell** (the prompt starts with `PS`). |
| The first check in section 1 prints `False` | Multisim is missing or damaged. Repair it with NI Package Manager. |
| The second check in section 1 prints `False` | The sample circuits are missing or you have another version. Add them with NI Package Manager. |
| The Python check prints `64` or the file is not found | Repeat section 2 and keep `--architecture x86`. |
| The installation in section 3 stops with an error about Rust or `metadata-generation-failed` | Run the command again exactly as written, with `--prefer-binary`. |
| `multisim` is listed as failed | Run the check in section 3. If it works, disconnect it (section 8) and repeat section 5. |
| The tools do not appear | Close the agent, start it again, then type `/mcp`. |
| Codex says a tool timed out | Raise `tool_timeout_sec` as in section 5B, then restart Codex or the app. |
| It works in the app but not on the website | The websites cannot reach a program on your computer. Use the app or the terminal. |
| "Multisim closed" or a request takes very long | Ask again. The tool starts a new hidden Multisim by itself. |
| A part number is not found | Ask for a similar part, or ask to add it from its maker's SPICE model. |

Still stuck? Open an issue at <https://github.com/LondonYount/NI-MultiSim-MCP/issues> with the message you see, your Multisim version and the agent you use.

---

MultiSim MCP is developed by [London Yount](https://github.com/LondonYount) and licensed under the [Apache License 2.0](LICENSE).
