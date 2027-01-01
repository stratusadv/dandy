# Dandy Markdown Craft

A **hands-first** reading and editing experience built directly into
Explore. Soft-wrapped paragraphs automatically reflow to the column
width, and you can jump to [sound.py](dandy_ide/infrastructure/sound.py)
or press `i` to edit the full document.

## Authoring Checklist

- [x] Centered book-width typography & outline rail
- [x] Interactive checkboxes right in Read mode
- [ ] Double-click or press `i` to jump into styled Source edit

## Architecture Flow

```mermaid
flowchart LR
  Read["Read Mode"] -->|"i / 2×click"| Source["Styled Source Edit"]
  Source -->|"Ctrl+S"| Disk["Saved File"]
  Source -->|"Esc / m"| Read
```

## Shortcuts

| Action | Key | Scope |
| --- | --- | --- |
| Edit full file | `i` / `2×click` | Read mode |
| Back to Read | `Esc` / `m` | Source edit |
| Smart format | `Ctrl+B` / `Ctrl+I` / `Ctrl+K` | Source edit |
| Toggle Outline | `o` | Read mode |
