# TOOLS.md - Research Agent Local Config

## Browser

- Profile: `research` (CDP port 18801)
- Instagram account: (your research Instagram handle)

## Google Sheets Service Account

- Key: `~/.openclaw/credentials/research-sheets-sa.json`
- Spreadsheet ID: (your spreadsheet ID)
- MZ Sheet: "MZ" (read-only, written by MZ agent)
- Research Sheet: "Research" (written by this agent)

## Communication

- MZ agent: `openclaw agent --agent main --message "..."`
- Telegram report: `openclaw agent --deliver --reply-channel telegram --reply-to <USER_ID> --message "..."`
