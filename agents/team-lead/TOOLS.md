# TOOLS.md - Team Lead (Dorambbu) Config

## Team Communication

- MZ agent: `openclaw agent --agent main --message "..."`
- Search agent: `openclaw agent --agent research --message "..."`
- Telegram report: `openclaw agent --deliver --reply-channel telegram --reply-to <USER_ID> --message "..."`

## Google Sheets (Read-only for QA)

- Spreadsheet ID: (your spreadsheet ID)
- MZ Sheet: "MZ" (written by MZ agent)
- Research Sheet: "Research" (written by Search agent)
- Service Account Key: `~/.openclaw/credentials/google-sheets-sa.json`

## QA Script

```bash
python3 ~/.openclaw/workspace-team-lead/scripts/qa-inspect.py
```

Outputs JSON report to `~/.openclaw/workspace-team-lead/qa-result.json`
