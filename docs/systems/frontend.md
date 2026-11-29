# Studio frontend

**Owns** the creator’s path from inputs to a chosen performance. React and TypeScript handle presentation and local interaction. The server owns persistent state.

Registration, sign-in, remembered sessions and recovery are implemented as a responsive account entry experience. The API client sends same-origin credentials and the in-memory CSRF token on writes. Registration and recovery require a recovery-code handoff before entering the studio. The header identifies the active account and provides sign-out. See the [identity contract](auth.md).

## First increment

Projects (film, series, audio drama, etc.) organize scenes and dialogue. The sidebar provides a project selector and project creation dialog (`POST /api/projects`), displaying scenes scoped to the active project (or across all projects). The prototype voice cast preview and static workspace tag are removed from the sidebar. Creators can audition and shape voices directly in the Character voices library. Expose ordered scenes for the active project, a dialogue list, the selected line, its direction and a take player. Show who speaks, what they say, shot timing where supplied, and the origin of each recording. Supply a native play/seek control. Let creators choose another take, approve a specific one, download approved audio and create a scene by pasting dialogue. Explain availability at the action that needs it.

The adjacent **Sound library** is a first-class route, not another sidebar prototype list. Its creator offers Generate, Record and Upload. The generation form progressively captures audible production direction and reports durable queue/provider failure states; the recording form has permission handling, a live meter, time limit, retake and WAV conversion. Built-in, generated, recorded and uploaded ambience/Foley/SFX/music share search, provenance, audition, workspace/project availability and scene placement. See the [sound contract](sound-library.md).

The project metadata exposes **Collaborate**. Owners invite emails and manage editor/viewer roles in a modal; shared projects are labelled with their owner in the selector. Selecting a shared project changes API and media context atomically. Viewer mode removes creation and sequence mutation actions, disables the direction fieldset, and shows a persistent read-only banner. Backend authorization remains authoritative. See [project collaboration](collaboration.md).

Keep draft and saved direction visibly distinguishable. Reload authoritative state on mutation or conflict. Prevent a late request from substituting one line’s recording or note for another. The browser sends a render command only after a creator action, never on navigation, playback or page load.

## Next interfaces

- Accept text, files, microphone notes and mixed references through a shared intake surface. Offer a draft when the input is an idea. Show inferred speakers for correction.
- Let creators highlight a phrase, type or demonstrate the change and select any hard lock. Show whether the provider can repair a phrase or needs a full retake before spending allowance.
- Compare from the same cue with matched audition gain. Add neighboring lines, keyboard shortcuts, undo and accessible text for all audio review findings.

**Verify** desktop and narrow layouts, keyboard reachability, independent line drafts, empty scripts, unavailable provider messages, switching audio, approval and persistence after a reload.

## Correction workflow update

The [implemented correction workflow](../corrections.md) covers note compilation, automated take review, timestamped human issues, editable suggestions and final approval. It supersedes the initial manual-only milestone above.
