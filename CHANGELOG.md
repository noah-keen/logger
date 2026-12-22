# Changelog

## 1.0.0 (unreleased)

The first version for other people.

**New**

- Desktop apps for macOS and Windows. No Python, browser or connection needed.
- Activities: log what you did by name, with an optional duration, time and note. Suggestions, categories, colors, merge, rename and archive.
- Quiet days, so "nothing much happened" and "not recorded" are different things.
- Patterns, activity pages, and Rings with a written review of each year and a picture you can save.
- Undo for edits, removals and cleared days.
- Backups: one a day, one before anything risky, and a file you can keep elsewhere. Restore by merging or replacing, with a preview.
- Export to CSV, and import from CSV.
- Recovery when a journal file is damaged, blocked, or from a newer version.
- A sample journal, kept apart from your own.
- Dark theme, keyboard shortcuts, and a choice of which fields each day shows.

**Changed**

- The map works offline. Street maps and address search are off until you turn them on.
- Search understands dates, activities and categories, and looks through every field.
- Fonts and the map library ship with the app instead of loading from the internet.
- The day editor saves only the fields that changed, one save at a time.

**Fixed**

- Dates without leading zeros could file one day twice. Upgrading repairs them.
- Bank files that show purchases as negative amounts were read as refunds.
- Importing the same calendar or statement twice no longer doubles it.

**Coming from an earlier version**

An existing `logger.db` upgrades when it is opened, after a backup is made. To move one into the desktop app, choose it in **Settings › Restore or import**. The seed scripts and the AppleScript launcher are gone. The sample journal and the desktop app replace them.
