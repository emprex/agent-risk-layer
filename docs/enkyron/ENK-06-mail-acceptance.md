# ENK-06 · Mail acceptance checklist

Track with #602 and #607. Finish everyday mail work before expanding NEMORYTH.
Use synthetic fixtures in tests. Never commit customer mail, credentials or exports.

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
- [x] Test toolbar signals for read state, stars, separate window and Reply all. Keep unsent text when updating the star.
- [ ] Check all-mail search and sorting. Complete sender, recipient and date filters. Verify bulk selection, undo and duplicate handling.
- [ ] Distinguish local filing from provider actions. Verify sender blocking, reversible rules, safe unsubscribe and false-positive recovery separately. Moving mail locally does not stop delivery.

### 3. Write, send and follow up

- [ ] Verify account identity, compose, reply, reply all, forward, To/Cc/Bcc, address completion, signature, templates and attachment limits.
- [ ] Reopen drafts after restart. Verify Sent, threading, offline recovery, failure and retry without duplicate delivery.
- [ ] Verify received attachments from metadata through quarantine, approval, preview and export. Confirm links to CRM, tickets, calendar and follow-up tasks stay scoped to the selected message.
- [ ] Test manual and automatic receive, account separation, notifications, provider errors, privacy and responsiveness with a large mailbox.
