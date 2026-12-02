# How DM Manager compares with existing tools

What the native Instagram inbox, Meta Business Suite and one helpdesk (Zendesk) document for Instagram direct messages, compared with DM Manager's features. Sources are the vendors' own help pages, **accessed 2 December 2026**. "Not documented" means no source we read says so; it does not prove the feature is absent. An in-app check is still advisable before relying on any "Not documented" cell. The DM Manager column is the project's own feature list.

| Feature | Instagram app (professional account) | Meta Business Suite inbox | Zendesk (Instagram Direct channel) | DM Manager |
|---|---|---|---|---|
| Inbox ordered overdue first, then priority, then longest wait | Partial: manual Primary / General / Requests folders [S1] | Not documented | Partial: views; missed SLA targets highlighted [S11, S12] | Yes |
| Reply timer, configurable reply-time target, overdue flag | Not documented | Partial: an "identify unanswered messages" automation [S5]; no configurable target documented | Yes: SLA policies for messaging, first and next reply time, Professional / Growth tiers and above [S11, S12] | Yes |
| Lifecycle statuses | Partial: folders, flag, unread [S1] | Partial: unread, follow-up, Done, Spam [S3] | Yes: New / Open / Pending / On-hold / Solved / Closed [S9, S14] | Yes |
| Automatic message-type classification (complaint → urgent) | Partial: manual labels (Lead, Booked, Ordered, Paid, Shipped), some accounts only [S2] | Partial: keyword automations send auto-replies on up to 5 exact keywords; not classification [S5] | Not documented | Yes |
| Saved replies suggested by message type, with name and placeholders | Partial: saved replies with shortcuts and typing suggestions; placeholders not documented [S1] | Partial: saved replies suggested when relevant; placeholders not documented [S4] | Partial: macros with placeholders; suggestion by type not documented [S13] | Yes |
| Assignment to a teammate | Not documented | Yes [S3, S6] | Yes [S10, S13] | Yes |
| Private team notes | Not documented | Yes [S3] | Yes [S10] | Yes |
| Timed follow-up reminders | Partial: flag / mark unread [S1] | Partial: follow-up mark and filter [S3] | Not documented | Yes |
| Bulk actions | Yes [S1] | Not documented | Partial: macros bulk-update tickets [S13] | Yes |
| "Also viewing" warning | Not documented | Not documented | Partial: agent collision on tickets; messaging not confirmed [S14] | Yes |
| Reply-time metrics (median, share within target) and export | Not documented | Partial: "very responsive" badge, documented for Messenger only [S7] | Partial: first-reply time and SLA achieved/breached [S15] | Yes |
| Messaging-window enforcement | Not documented | Not documented | Yes: composer blocked after the window [S9] | Yes (window rules: [S8]) |
| Cost and hosting | Free | Free | Paid per agent per month [S16] | Free, open source, self-hostable |

## Positioning

- **Meta Business Suite already covers the basic team inbox** for Instagram at no cost: assignment, private notes, labels, saved replies with suggestions, follow-up marking and filters [S3–S6]. Those features alone do not justify DM Manager.
- **DM Manager's distinct contribution against the free tools** is time-awareness and triage. That means a configurable reply-time target with an overdue flag and overdue-first ordering, automatic classification of messages by type, and reply-time measurement for Instagram. We found no Meta documentation for any of these.
- **A paid helpdesk such as Zendesk** already offers reply-time SLAs, placeholder macros, statuses, collision alerts and window enforcement for Instagram [S9–S15]. Against it, DM Manager's case is cost, simplicity, Instagram-specific defaults and self-hosting, not unique functionality.
- **The claim to test:** with real sellers, these differences shorten reply times and reduce missed customers. That is what the planned pilot measures (`docs/EVALUATION.md` §8).

**Messaging window.** Sources differ on its length:

- Meta's developer page describes a standard window, usually 24 hours, and up to 7 days after a click-to-Direct ad [S8].
- Zendesk describes a 24-hour first-reply rule and a 7-day window [S9].

DM Manager enforces a configurable window (`REPLY_WINDOW_HOURS`, default 24). Check Meta's current policy before going live.

## Sources (all accessed 2 December 2026)

- S1. Instagram Help Centre, "About professional features in Instagram Direct professional inbox", https://help.instagram.com/1264898753662278
- S2. Instagram Help Centre, "How to add labels to Instagram chats", https://help.instagram.com/450006664164235/
- S3. Meta Business Help Centre, "About Inbox in Meta Business Suite", https://www.facebook.com/business/help/294426838452244
- S4. Meta Business Help Centre, "About Inbox suggestions in Meta Business Suite", https://www.facebook.com/business/help/991413128263758
- S5. Meta Business Help Centre, "About Inbox automations in Meta Business Suite", https://www.facebook.com/business/help/395965998733706
- S6. Meta Business Help Centre, "Assign Conversations in Inbox on Meta Business Suite Desktop", https://www.facebook.com/business/help/1200925110276123
- S7. Meta Business Help Centre, "About the Very Responsive Badge for Messenger", https://www.facebook.com/business/help/201893553741970
- S8. Meta for Developers, "Send Messages" (Instagram API with Instagram Login), https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/messaging-api
- S9. Zendesk Help, "Adding and configuring the Instagram Direct channel", https://support.zendesk.com/hc/en-us/articles/4408835013018-Adding-and-configuring-Instagram-Direct
- S10. Zendesk Help, "Agent Workspace for messaging", https://support.zendesk.com/hc/en-us/articles/4408821905434-Agent-Workspace-for-messaging
- S11. Zendesk Help, "Defining SLA policies", https://support.zendesk.com/hc/en-us/articles/4408829459866-Defining-SLA-policies
- S12. Zendesk Help, "About SLA policies and how they work", https://support.zendesk.com/hc/en-us/articles/5600997516058-About-SLA-policies-and-how-they-work
- S13. Zendesk Help, "Creating macros for repetitive ticket responses and actions", https://support.zendesk.com/hc/en-us/articles/4408844187034-Creating-macros-for-repetitive-ticket-responses-and-actions
- S14. Zendesk Help, "Zendesk glossary", https://support.zendesk.com/hc/en-us/articles/4408883411354-Zendesk-glossary
- S15. Zendesk Help, "Metrics and attributes for Zendesk Support", https://support.zendesk.com/hc/en-us/articles/4408827693594-Metrics-and-attributes-for-Zendesk-Support
- S16. Zendesk, "Pricing plans", https://www.zendesk.com/pricing/
