# Answering Claude Code's permission prompts from the dial

## Intent

Phonebox's most used feature is answering a coding agent's permission prompt from the
phone. The dial already knows when Claude Code is waiting ("Claude needs you" plus a
beep) but you still have to walk to the keyboard. With a `PermissionRequest` hook the
prompt itself can go to the dial, be answered with a turn and a press, and the decision
goes back to Claude Code. Nothing else about the session status changes.

## Goals

- A permission prompt shows on the watch face within a second, with what is being asked
  ("Bash: git push origin main", the project), and is answered by turning to Allow or
  Deny and pressing. No answer, or a hold, leaves it to the terminal as today.
- Works for every session on this computer, through the hooks `dial-agent install`
  already manages. On by default; `ask = false` under `[claude_code]` turns it off.
- No extra process spawn on every tool call: Claude Code starts a hook process per
  event, and a Python start costs ~0.2 s, so only events that already go to the dial.

## Non-goals

- Answering prompts from Claude Code on other machines (phonebox's remote hooks need a
  network listener with keys; the dial sits on one computer).
- Editing the command ("updatedInput"), "always allow" rules, typed answers to
  questions. Allow or deny, nothing else.
- Showing the prompt in every app: the beep is heard everywhere, the card is drawn by
  the watch face (where the dial sits almost all the time). Other apps can follow later.

## Approaches

1. **Blocking hook + files, answered over the existing serial command path (chosen).**
   `dial-agent event` on `PermissionRequest` writes an ask file, waits up to 50 s for an
   answer file, and prints Claude Code's decision JSON. The running agent relays open
   asks to the dial as `{"ask":"Bash: git push","aid":7,"ap":"my-project"}` with a 2 s
   heartbeat, the dial answers `{"answer":"allow","aid":7}` over the same port as the
   volume commands, and the agent writes the answer file. An ask whose hook process is
   gone (Claude Code cancelled it, the terminal answered first, the timeout passed) is
   withdrawn with an empty `ask`. Everything reuses what exists: the hook command, the
   per-session files, the mailbox, `parse_command`.
2. **A long-lived connection from the hook to the agent (socket).** Faster than file
   polling, but a listener is a new surface and a new thing to secure, for a saving of
   100 ms per prompt. Rejected.
3. **Answering through the `Notification` hook's state only.** It fires six seconds
   after the prompt appeared and carries no way to answer. Rejected.

## Decisions

- **Hook**: `PermissionRequest`, all tools, `timeout: 60`, no `onFailure`, so a hook
  that times out or fails leaves the normal prompt untouched. The hook waits
  `ASK_WAIT_S` = 50 s for the dial. Allow returns `decision.behavior: "allow"` with no
  input change; deny returns `"deny"` with the message "Denied from the dial".
- **What the dial shows**: `tool: detail`, ASCII, at most 44 characters: Bash shows the
  command, file tools the file name, WebFetch the host, MCP tools their short name,
  anything else the tool name. The project is the working directory's name.
- **Wire**: host to dial `{"ask":text,"aid":N,"ap":project}` on change and every 2 s
  while open, `{"ask":"","aid":N}` once when it closes; dial to host
  `{"answer":"allow"|"deny","aid":N}`. The dial trusts an ask only while its heartbeat
  is fresh (6 s), so a dead agent never leaves a stale card.
- **Dial controls**: the watch face switches to the ask view by itself. Nothing is
  selected at first; turn clockwise selects Allow, anticlockwise Deny, press sends the
  selection (confirm or cancel sound), hold dismisses the card without answering (the
  terminal keeps the prompt). A withdrawn ask takes the card away.
- **Sounds**: the ask beeps like "needs you" (`fxAlarm`); the later `Notification`
  state change for the same prompt does not beep again while an ask is or just was on
  screen.
- **Several prompts at once**: the oldest open ask is shown; the next appears when it
  closes.

## Left to the builder

- Whether Claude Code kills the hook process when the prompt is answered in the
  terminal first; if not, a card can linger up to 50 s. Measure, and if it lingers,
  consider a `PreToolUse` hook limited to a cheap matcher.
- Line wrapping of the ask text inside the rings.
