# Send a message to everyone who uses Vesper

`announcements.json` on the `main` branch is a list of messages. Vesper 0.64.0 and later reads it
every three hours and shows the ones meant for its version and system: as a card in the app, and as
a line at the next start of the terminal app. Each stays until it is closed, and then never comes
back. Use it when people have to know something or do something, such as a broken updater.

To send one, add it to the list in a pull request. It is out once that is merged.

```json
{
  "messages": [
    {
      "id": "2026-12-updates-windows",
      "title": "Please install the next version by hand",
      "text": "Updates do not work in this version on Windows. Download the new one and run it. Your chats and settings stay.",
      "url": "https://github.com/Kernel-Hunter/vesper/releases/latest",
      "link": "Download",
      "systems": ["windows"],
      "before": "0.64.0",
      "until": "2027-03-01"
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `id` | small letters, digits and `-`. Never use one twice: whoever closed it does not see it again |
| `title`, `text` | plain text, up to 90 and 500 characters |
| `until` | the last day it shows |
| `url`, `link` | optional: a page under `github.com/Kernel-Hunter/vesper/`, and the words on the button |
| `systems` | optional: `windows`, `macos`, `linux` |
| `from`, `before` | optional: the first version that shows it, and the first that does not |
| `where` | optional: `app`, `terminal` |

A message with a mistake is not shown, and the tests fail for it. To see one first, start Vesper with
`VESPER_ANNOUNCEMENTS_FILE=/path/to/your/file.json`.

A message is text and a link, nothing more. It cannot run anything or change a setting.
