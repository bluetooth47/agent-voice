# Agent Voice UI implementation plan

## Prompt for the implementation agent

Implement the Agent Voice changes described below in the development checkout. Apply the Design Feng Shui skill and keep the existing Omarchy theme roles, transparency, typography, keyboard conventions, and shared components. Use the mockups as layout references and this plan as the source of truth for behavior. Preserve the current Crew map and, on Overview, preserve the stats and existing layout apart from the Voice service control.

Start with the smaller popup and settings changes, then implement Chats as a separate workstream. Reuse Agent Voice's existing chat, typed-turn, agent selection, and permission flows. Verify the normal entry points, the keyboard paths, and the rendered results at normal and narrow widths. Report what was verified and any remaining release blockers. Prepare the changes in the development checkout for review before any deployment or publication.

## Implementation plan

### Toolbar popup

- Put the current microphone state next to the Mute or Unmute action. Give Open mic its own explicit On or Off state and a clear action. Keep the Voice service switch separate and label it so the effect on the whole service is clear.
- Show the active agent's current permission posture beside its name, using the same permission vocabulary as agent settings and the running backend's reported state. Keep this display read-only and preserve any additional explanation available today.
- Remove the popup's voice-selection dropdown. Keep voice selection in the settings flows. Preserve the popup's typed entry, quick toggles, last exchange, and navigation buttons.
- Start with `Panel.qml`. Review the complete popup in its waiting, muted, open-mic, and service-off states.

### Transcription and readout expansion

- Reproduce the reported issue and identify the affected surface. Check both the floating readout in `Hud.qml` and Last heard in `Panel.qml`, since both have an expansion action.
- Make the More label and its arrow one clickable and keyboard-operable control. In the expanded state, the same control says Less and collapses the transcript.
- Expand the existing surface in place. Keep the Omarchy transparency and the original side bars in both states. Use a single panel surface, with the compact content replaced by the expanded content, so it cannot show through underneath.
- Keep the latest question and reply readable from the beginning. Bound the height and allow scrolling for long text. Verify collapsed and expanded states over a visually busy background and with long transcripts.

### Listening, Conversation, and Voice

- Rename Listening to “Microphone and wake phrase.” Keep microphone input, wake detection, and wake-phrase testing here. For Vosk, replace inapplicable Second check and Decision controls with a short explanation. Show those controls for engines that use them.
- Keep Conversation for when listening continues, how follow-ups work, and how Open mic starts and ends. Label the brief follow-up distinctly and show its actual duration in seconds. Give Open mic a separate status and a specific action such as “Turn on open mic.”
- Rename Voice to “Voice and sounds.” Group spoken replies, agent voices, previews, and chimes here. Move the existing transcription settings into the input page so the three destinations have distinct purposes. Preserve existing choices and values.
- Give the Voice library a clear “Browse voices” action when no voices are downloaded. Keep the download size readable beside each voice and its Preview and Download controls.
- Update visible navigation, page titles, search results, and help references together. Retain existing internal setting keys and page identifiers where possible.

### Overview

- Replace the large Voice service bar with a compact, labelled On or Off switch near the top of Overview. Preserve service status, keyboard access, in-progress feedback, and error messages.
- Keep the existing statistics, reporting periods, section order, and other Overview content. The exploratory render moved several sections. Use it only as a reference for the smaller service control.

### Other settings

- Add compact jump links to Readout, Privacy, Keys, and Maintenance near the top of the existing scrolling page. Retain all settings and their current behavior.
- Test that keyboard activation moves focus to the intended section and that each section is reachable at narrow widths.

### Tools and skills

- Rename “Keep” to “Accept file change” where it acknowledges a change made outside Settings. Keep the existing acknowledgement behavior and explain that behavior in the supporting text.
- Put an actionable next step beside a skill-loading error. For a missing description, tell the user to add a description at the top of the skill file. Use the reason the validator actually reported.
- Preserve communal and per-agent skill behavior and the current permissions.

### Permission prompt

- Lead with the agent and action, such as “Allow Sora to run this shell command?” Put the actual approval reason directly below in readable text.
- Keep the exact command inspectable, with the decision buttons visible even when the command is long. Preserve the countdown, default denial, and the existing rules for which approval choices a request can offer.
- Verify an ordinary request and a protected request at normal and narrow widths. Compare the visible approval choices with the existing behavior.

### Chats

- Make Chats a place to talk directly to agents. Add a composer at the bottom of the selected thread, with the recipient visible before Send. Show the user message and the agent reply in the same thread. Support both continuing a saved chat and starting a new one.
- Give Continue visible feedback. Show “Resuming…” while the request is in flight. Confirm which agent is ready only after a successful resume and focus the composer. On failure, keep the thread and draft visible, and show how to retry.
- Move New chat beside the chat list. Consolidate Rename, Pin or Unpin, Export, and Delete in one chat-actions menu, with Delete visually distinct and its existing confirmation preserved.
- Replace the visible Send to another agent and Share with controls with a slim “Agents in this conversation” row and an Add agent action. Show the current participants in one line and keep the recipient selector in the composer. Reuse the existing sharing, handoff, and access rules. Make the effect of adding someone clear, and retain a way to manage an agent's access.
- Make the settings sidebar collapsible to a compact icon rail, with a clear restore control. Keep the chat list available and use the recovered width for the thread.
- Keep Search chats in the list and provide Find in conversation for the open thread. Make the two search scopes clear and preserve the draft when searching. The approved Chats render does not need updating for this requirement.
- Start with `Chats.qml` and `pages/ChatsPage.qml`, and review the typed-turn entry point already used in `Panel.qml`. Verify that a message targets the selected chat and agent even when another chat or agent is active elsewhere.

## Verification and release review

- Use the project preview harness and inspect each affected surface at normal and narrow widths, with a light and a dark Omarchy theme. Check focus, keyboard actions, and shared controls.
- Check the readout against a busy desktop, and confirm that both parts of More operate the same expandable surface.
- Exercise Chats with a new thread, a saved thread, a failed resume, a failed send, and multiple participants. Check that draft text survives recoverable errors and that duplicate submissions are prevented.
- Verify the existing permission, sharing, and settings behavior. Run the repository's `bin/agentvoice-check` and the relevant focused checks before calling the changes ready for review.
- Record the live retest of Tools and skills and the observed Agent Voice timeout during long renders as release-verification items. Treat a repeat timeout as its own issue and capture the conditions that reproduce it.
