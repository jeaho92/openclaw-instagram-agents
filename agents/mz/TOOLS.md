# TOOLS.md - MZ Agent Local Config

## Browser

- Profile: `openclaw` (CDP port 18800)
- Instagram account: (your Instagram handle)
- Session saved in browser profile (auto-login)

## Google Sheets Service Account

- Key: `~/.openclaw/credentials/google-sheets-sa.json`
- Spreadsheet ID: (your spreadsheet ID)
- Sheet: "MZ" (columns: URL, Likes, Comments, Shares, Handle)

## Communication

- Research agent: `openclaw agent --agent research --message "..."`
- Telegram report: `openclaw agent --deliver --reply-channel telegram --reply-to <USER_ID> --message "..."`

## Cron Jobs

### instagram-reels-browse
- Schedule: 10:00, 14:00, 20:00 KST daily
- Task: Browse Instagram Reels, record to Google Sheets
