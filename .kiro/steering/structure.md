# Project Structure

```
.
├── .kiro/
│   └── steering/        # AI assistant steering rules
├── .vscode/
│   └── settings.json    # Editor configuration
├── main.py              # Agent entrypoint
├── tools/               # @tool decorated functions for the agent
└── requirements.txt     # Python dependencies
```

## Key Directories

- **Root** — Agent entrypoint and configuration files
- **tools/** — Individual tool modules using the Strands `@tool` decorator; each file should contain one or a small group of related tools
- **.kiro/steering/** — Steering documents for AI assistant guidance
