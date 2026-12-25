<div align="center">
    <a href="https://dandysoftware.com">
        <img alt="Dandy Logo" src="https://dandysoftware.com/static/img/dandy_icon_128.png"/>
    </a>
</div>

# Dandy

![Build](https://img.shields.io/github/actions/workflow/status/stratusadv/dandy/run_tests.yml)
![Python Versions](https://img.shields.io/pypi/pyversions/dandy)
![PyPI Version](https://img.shields.io/pypi/v/dandy)
![Downloads](https://img.shields.io/pypi/dm/dandy)

A powerful open-source Python framework that simplifies the development of artificial intelligence software.

### Get Started

Start by installing with `pip install dandy` and then checking out our [quick start guide](https://dandysoftware.com/getting_started/quick_start/) for more steps.

### Documentation

Check out the [Dandy Website](https://dandysoftware.com) for documentation including tutorials and more.

### Configuration & Agents

Dandy loads settings from `dandy_settings.py` (or `DANDY_SETTINGS_MODULE`), falling back to `.dandy/dandy.json` in the current project or `~/.config/dandy/dandy.json` for user-global defaults. Hosts such as **Dandy IDE** (`pip install "dandy[ide]"`) can also inject settings programmatically with `configure_settings(...)`.

Agent task models are set with `AGENT_CONFIG` in `dandy_settings.py`, e.g. `AGENT_CONFIG = {'CODING': 'DEFAULT'}` points `CodingAgent` and IDE coding workflows at the `DEFAULT` entry in `LLM_CONFIGS`.

The same settings can be expressed as JSON when you don't want a Python module. Keys are case-insensitive at the top level (`llm_configs` === `LLM_CONFIGS`), so a minimal `.dandy/dandy.json` looks like:

```json
{
  "llm_configs": {
    "default": {
      "host": "api.example.com",
      "port": 443,
      "api_key": "your-key",
      "model": "your-model"
    }
  },
  "agent_config": {"coding": "default"}
}
```

