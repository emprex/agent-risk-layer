# ENK-06 · Mail acceptance checklist

Track with #602 and #607. Finish everyday mail work before expanding NEMORYTH.
Use synthetic fixtures in tests. Never commit customer mail, credentials or exports.

## Desktop check

Close the old process after saving drafts. From the updated checkout run
`python3 desktop/enkyron.py` in the usual PySide6 environment. Mail should
show New email at the left and four filters above the panes even before
selecting a message. A disabled command needs a compatible selection.

![Qt Mail workspace with synthetic messages](ENK-06-mail.png)

The screenshot shows the actual Qt widget with synthetic messages. The system
icon theme and text scaling may differ. Press F8 to expand or restore a message.
Ctrl+N composes, Ctrl+R replies, Ctrl+Shift+R opens Reply all, Ctrl+F finds
in the current message, Ctrl+Shift+F focuses search and F5 requests a sync.
Search by From, To, Subject or Body using Search or Enter. Body covers cached
plain text only. The search does not inspect attachments or all archived HTML.

## Reference workflows

- [Evolution](https://help.gnome.org/evolution/intro-main-window.html) — folders, toolbar, search, list and preview together.
- [Thunderbird](https://support.mozilla.org/en-US/kb/getting-started-thunderbird-main-window-supernova) — quick filters and message actions.
- [Outlook](https://support.microsoft.com/en-us/outlook/use-and-configure-the-reading-pane-to-preview-messages-in-outlook) — reading pane and text zoom.
- [Gmail](https://support.google.com/mail/answer/2473038?hl=en) — archive, report spam, delete, move, labels and follow-up.

## Acceptance order

Only checked items below were exercised in the reader change. Unchecked items include
existing features that still need end-to-end validation. Test on Debian at laptop
width and on a second display. Work windows must move and resize independently.

### 1. Read without extra steps

- [x] Select a clipped message. Show archived text inline even if layout precedes all visible text. Keep the preview if retrieval fails.
- [x] Keep active markup inert. Preserve meaningful image descriptions and omit empty placeholders. Show no remote content automatically.
- [x] Find text and change font size. Distinguish identical subjects by date and mailbox in the combined list.
- [ ] Verify newsletters, image-only messages, quoted replies, tables, Unicode, keyboard navigation, separate windows and accessibility on Debian.
- [x] Keep bounded, allowlisted formatting past the preview. Test plain text switching, later image references after consent and stale image responses.
- [ ] Verify rendering on Debian with real newsletter layouts and remote images. Links remain inert.
- [ ] Check long threads. Automatic expansion covers three clipped archived bodies among the first 50 messages, up to 120,000 characters each. Use Read full text for further content within archive limits.

### 2. Process incoming mail

- [x] In Spam, Not spam requests a move to the local Inbox for the selected conversation. Ignore stale selection.
- [ ] Check Archive, Spam, Trash, restore, move, read/unread, flag, labels and custom folders across refresh and restart. Verify an unsent response survives navigation.
- [x] Filter unread, starred and attachment references before pagination in saved conversations. Verify sender mailbox isolation for attachment matches.
- [x] Exercise persistent commands, explicit From/To/Subject/Body searches, and F8 expansion and restore with fixtures.
- [x] Test toolbar signals for read state, stars, separate window and Reply all. Keep unsent text when updating the star.
- [ ] Check all-mail search and sorting. Complete date filters and search beyond cached text. Verify duplicate handling.
- [x] Select visible local conversations (up to 50), confirm Spam or Trash, move atomically and undo the last batch in the same session. Reject undo if a row changed. Exercise with Qt and database fixtures.
- [x] Use native extended selection in the local conversation list. Click to read, Ctrl+click to toggle, Shift+click for a range, Ctrl+A for visible eligible conversations on this page, Esc to clear. Reuse the filing toolbar and right-click menu.
- [ ] On Debian, check Ctrl+A → Archive → Undo. Confirm unread counts, automatic refresh, and empty Inbox status after a failed receive.
- [ ] Distinguish local filing from provider actions. Verify sender blocking, reversible rules, safe unsubscribe and false-positive recovery separately. Moving mail locally does not stop delivery.

### 3. Write, send and follow up

- [x] Test the Mail task split button and Calendar appointment form with Qt fixtures. The arrow offers Create appointment. The editor requires Save and sends no invitations. Open source email resolves a local reference in notes.
- [ ] On Debian, save a Mail appointment, restart, reopen its source from Calendar and check that the same conversation opens.

- [ ] Verify account identity, compose, reply, reply all, forward, To/Cc/Bcc, address completion, signature, templates and attachment limits.
- [ ] Reopen drafts after restart. Verify Sent, threading, offline recovery, failure and retry without duplicate delivery.
- [ ] Verify received attachments from metadata through quarantine, approval, preview and export. Confirm links to CRM, tickets, calendar and follow-up tasks stay scoped to the selected message.
- [ ] Test manual and automatic receive, account separation, notifications, provider errors, privacy and responsiveness with a large mailbox.

### 4. My Day in Mail

- [x] Keep the conversation visible. Show today's London appointments and open tasks due today side by side with the reader. Ignore stale responses and distinguish errors from an empty day.
- [x] Check the editor before writing. Dropping a conversation on Tasks or Calendar prepares an entry with a local reference. Scheduling a task copies its title and notes without completing it. Refresh every five minutes while visible and after a confirmed write.
- [ ] Verify physical drag and drop, right-click completion, detached windows, restart and source links on Debian with PostgreSQL. Check smaller displays and day rollover.
- [ ] Test contacts and recipient lookup, recurring entries, reminders, invitation responses, overdue tasks, and duplicate-free retry before claiming broader Outlook parity.

Interaction references: [Outlook on the web](https://www.microsoft.com/en-gb/microsoft-365/outlook/web-email-login-for-outlook) and [Microsoft My Day](https://support.microsoft.com/en-us/outlook/calendar/drag-a-message-to-create-a-task).

### 5. Desktop ribbon and reading layout

- [x] Keep New email, Send / Receive and My Day reachable with the ribbon collapsed. Ctrl+F1 toggles the ribbon. The active tab can reopen it.
- [x] Sync the selected mailbox or all accounts via the existing Resend workflow. Guard unsent replies. Restrict folder rename and delete to custom folders.
- [x] View changes the reading pane between Right and Bottom while leaving the folder tree vertical. Hide folders independently. Reset layout restores folders, right pane and 100% message text. F8 expands and restores the reader.
- [x] Show conversation count, selected count, sync feedback and zoom below the panes. The percentage resets text size when clicked.
- [ ] Verify Calendar, Tasks and Contacts navigation with real data and detached windows on Debian. Check both mailbox scopes, offline status, high DPI and 1366×768. Session layout changes are not persisted.

Reference: [Microsoft Outlook reading pane](https://support.microsoft.com/en-us/outlook/use-and-configure-the-reading-pane-to-preview-messages-in-outlook).
