# Unicorn Viz Documentation Index

Owner: Studio Documentation
Status: active
Last updated: 2026-12-06

This is the canonical map for project documentation.

## Product Documentation

- [User Guide](user-guide.md)
- [Configuration Reference](configuration.md)
- [Effect Settings Reference](effect-settings.md)
- [Audio Profile Reference](audio-profile-reference.md)
- [Developer Guide](developer-guide.md)
- [Testing Guide](testing.md)
- [Drop-in Documentation Registry](drop-ins.md)
- [Scorecard — unicorn-viz vs the visualizer / VJ field](scorecard.md)
- [DDJ-REV1 MIDI reference](midi/README.md)
- [Security Policy](../SECURITY.md)

## Packaging & Installation

- [docs/packaging](packaging)
  - Windows native dependency build — field notes & remediation ideas (2026-07-11): [docs/packaging/windows-native-deps-2026-07-11.md](packaging/windows-native-deps-2026-07-11.md)

## Architecture Decision Records

- [docs/adr](adr)
  - Auto VJ system — beat detection, BPM detector constants and audio/mood profile architecture (living ADR): [docs/adr/vj-system.md](adr/vj-system.md)
  - Auto VJ training & model tuning — corpus, lock-coverage metric, scorecards, LLM scoring and packaging workflow (living ADR): [docs/adr/training-model.md](adr/training-model.md)

## Working Documentation

- Planning: [docs/planning](planning)
- **Bug remediation plan — the working checklist for all 134 findings (14 P1) from the six 2026-09-30 audits, in waves; owner decisions recorded, W1 teams UV Install / UV Threads / UV Core (2026-09-30, active):** [docs/planning/bug-remediation-plan-2026-09-30.md](planning/bug-remediation-plan-2026-09-30.md)
- **Streaming (OBS) + audio-runtime recommendations — OBS settings for a high-quality visualizer stream, display costs, switching the audio process to free-threaded Python (2026-09-24, for owner review):** [docs/planning/streaming-and-audio-runtime-recommendations-2026-09-24.md](planning/streaming-and-audio-runtime-recommendations-2026-09-24.md)
- **Auto VJ per-frame cost plan — decision-identical cuts, and the detector-in-the-audio-process option (2026-09-24, proposed, paused for owner discussion):** [docs/planning/auto-vj-per-frame-cost-plan-2026-09-24.md](planning/auto-vj-per-frame-cost-plan-2026-09-24.md)
- **GPU mixer console + audio process split + multithreading — the combined mission (2026-09-24, active, executing):** [docs/planning/gpu-console-and-audio-process-2026-09-24.md](planning/gpu-console-and-audio-process-2026-09-24.md)
- **OpenCV Windows FFmpeg plugin license notice — LGPL status confirmed three ways, provenance and the verbatim FFmpeg/libvpx/aom texts (2026-10-01):** [docs/third-party/opencv-windows-ffmpeg-plugin-NOTICE.txt](third-party/opencv-windows-ffmpeg-plugin-NOTICE.txt)
- **libdrm 2.4.115 license notice for the OpenCV Linux wheel (verbatim MIT headers of the compiled files, with package and source provenance) (2026-10-01):** [docs/third-party/libdrm-2.4.115-NOTICE.txt](third-party/libdrm-2.4.115-NOTICE.txt)
- **Patched free-threaded wheels — recipe and provenance: fork commit pins, the OpenCV patch (with the hash the release notes cite), `--patched` build modes, the Windows script, as-built manifests, and what was measured reproducible (2026-10-02):** [tools/packaging/ft-patched/README.md](../tools/packaging/ft-patched/README.md)
- **Beat-tracker bench — how to rerun the comparison of the project's beat detector with madmom / BTrack / Essentia / BeatNet, prepare a corpus, and compare a new run with the committed rc.40 tables (2026-12-06):** [tools/beat-tracker-bench/README.md](../tools/beat-tracker-bench/README.md)
- **Third-party notices for the sphn wheel — license audit result and the notice to attach to the release (2026-10-01):** [docs/third-party/sphn-0.2.1-THIRD-PARTY-NOTICES.md](third-party/sphn-0.2.1-THIRD-PARTY-NOTICES.md)
- **Free-threaded (cp314t) wheels for moderngl / glcontext / python-rtmidi — recipe, GIL findings, startup-check spec, Windows build options and `Py_mod_gil` assessment (2026-09-30, W1):** [docs/planning/free-threaded-wheels-2026-09-30.md](planning/free-threaded-wheels-2026-09-30.md)
- **Free-threaded Python (no-GIL) — findings, dependency audit and starting point for the free-threading team (2026-09-24, research handoff):** [docs/planning/free-threaded-python-2026-09-24.md](planning/free-threaded-python-2026-09-24.md)
- **Ideas to experiment with later — a living backlog of technically-verified-but-unscheduled ideas (2026-09-18, ongoing):** [docs/planning/experiment-later-backlog.md](planning/experiment-later-backlog.md)
- **Multi-head Control Room surface — include/exclude toggle audit + monitor-assignment proposal for the mixer/Control Room windows (2026-09-21, shipped 2026-09-22):** [docs/planning/multihead-control-room-surface-2026-09-21.md](planning/multihead-control-room-surface-2026-09-21.md)
- **auto-vj-01 Performance rows for the config editor — handoff to the VJ seat (2026-09-16, proposed, owner-gated):** [docs/planning/auto-vj-config-editor-performance-rows-2026-09-16.md](planning/auto-vj-config-editor-performance-rows-2026-09-16.md)
- **Music video decks — video files as DJ tracks, deck-clocked video layer, fader-driven fade (2026-09-13, consensus reached, tickets issued):** [docs/planning/music-video-decks-plan-2026-09-13.md](planning/music-video-decks-plan-2026-09-13.md)
- **Control Room drop-in integration & uplift plan — every non-visual drop-in registers a panel/page, CR built-ins (POST FX, OUTPUT, STREAM) retire into their owners (2026-09-05, proposed, awaiting owner decisions §7):** [docs/planning/control-room-drop-in-integration-plan-2026-09-05.md](planning/control-room-drop-in-integration-plan-2026-09-05.md)
- **Post-soak reminders — Progressive Trance/Melodic Techno genre gap, 8192-sample low-band buffer ideas (2026-09-04, deferred to "next week"):** [docs/planning/post-soak-reminders-2026-09-04.md](planning/post-soak-reminders-2026-09-04.md)
- **Recommender & director excellence plan — labels → recommender recalibration → detector v3 → director (2026-08-31, active; carries the 2026-08-31 tuning-experiment follow-ups and the ID3 library-calibration program):** [docs/planning/recommender-director-excellence-plan-2026-08-31.md](planning/recommender-director-excellence-plan-2026-08-31.md)
- **Auto VJ v3 roadmap + accelerated local-track replay plan (2026-08-17; Part 2 landed 2026-08-18, Thread 1 / BeatTrackerV3 landed 2026-09-03 — its Part 0 is the live post-bench program: director mode quantization, then the detector observation re-tune):** [docs/planning/auto-vj-v3-roadmap-and-accelerated-replay-2026-08-17.md](planning/auto-vj-v3-roadmap-and-accelerated-replay-2026-08-17.md)
- **Auto VJ genre intelligence + BPM/genre candidate matching plan (2026-08-20, planning only):** [docs/planning/auto-vj-genre-intelligence-candidate-matching-2026-08-20.md](planning/auto-vj-genre-intelligence-candidate-matching-2026-08-20.md)
- **Auto VJ round-three planning — v1/v2/v3 consolidation, rolling windows, genre-fit-weighted candidate scoring (2026-08-14, draft, open threads pending consensus):** [docs/planning/auto-vj-round-three-planning-2026-08-14.md](planning/auto-vj-round-three-planning-2026-08-14.md)
- **Auto VJ drop-score redesign — trigger/sustain split (2026-08-11, draft, pending external audio review before implementation):** [docs/planning/auto-vj-drop-score-redesign-plan-2026-08-11.md](planning/auto-vj-drop-score-redesign-plan-2026-08-11.md)
- **Auto VJ coherence-window & detector-confidence plan (2026-08-10, two experiments shipped, judgment deferred to overnight session data):** [docs/planning/auto-vj-coherence-window-plan-2026-08-10.md](planning/auto-vj-coherence-window-plan-2026-08-10.md)
- **Performance remediation plan — webcam+mirror, measured (2026-08-08):** [docs/planning/performance-remediation-plan-2026-08-08.md](planning/performance-remediation-plan-2026-08-08.md)
- **v1.0-RC1 release task list (2026-08-03, active):** [docs/planning/rc1-release-task-list-2026-08-03.md](planning/rc1-release-task-list-2026-08-03.md)
- **NDI output plan — `ndi-out-01`, deferred pending the proprietary SDK (2026-08-08):** [docs/planning/ndi-output-plan-2026-08-08.md](planning/ndi-output-plan-2026-08-08.md)
- **Video output interop plan — PipeWire/DMA-BUF, v4l2loopback, NDI (proposed, 2026-08-07):** [docs/planning/video-output-interop-plan-2026-08-07.md](planning/video-output-interop-plan-2026-08-07.md)
- Auto VJ phrase-aware song structure plan (draft, 2026-08-05, pending dj-mixer-01 team review of §6): [docs/planning/auto-vj-phrase-structure-plan-2026-08-05.md](planning/auto-vj-phrase-structure-plan-2026-08-05.md)
- **Auto VJ director/detector/recommender refinement plan (draft, 2026-08-09, open questions pending discussion pass):** [docs/planning/auto-vj-director-detector-refinement-plan-2026-08-09.md](planning/auto-vj-director-detector-refinement-plan-2026-08-09.md)
- Auto VJ recommender accuracy tracking spec (proposed, 2026-08-06, not yet implemented): [docs/planning/auto-vj-recommender-accuracy-tracking-2026-08-06.md](planning/auto-vj-recommender-accuracy-tracking-2026-08-06.md)
- Auto-exit on set end — dj-mixer-01 + media-01 (proposed, 2026-08-07, pending mixer/media team implementation): [docs/planning/headless-auto-exit-plan-2026-08-07.md](planning/headless-auto-exit-plan-2026-08-07.md)
- AI DJ + public system interface plan (draft, 2026-07-17): [docs/planning/ai-dj-public-interface-plan.md](planning/ai-dj-public-interface-plan.md)
- Program feed — every audio source tells the VJ what is coming (draft, 2026-07-18): [docs/planning/program-feed-plan.md](planning/program-feed-plan.md)
- "Give me a tour" guided onboarding plan (backlog v2 vision, 2026-07-18): [docs/planning/guided-tour-plan.md](planning/guided-tour-plan.md)
- First-run tour v1 — centered slide dialog with show-on-startup toggle (2026-07-18, ships before the v2 spotlight tour): [docs/planning/first-run-tour-plan-2026-07-18.md](planning/first-run-tour-plan-2026-07-18.md)
- Cross-platform installer plan (gold-star roadmap, refreshed 2026-06-21): [docs/planning/installers.md](planning/installers.md)
- Installer team brief (2026-12-06; the remaining Python 3.11 fallbacks, open install findings, and what changed in the release tooling): [docs/planning/installer-team-brief-2026-12-06.md](planning/installer-team-brief-2026-12-06.md)
- Auto VJ training protocol: [docs/planning/auto-vj-training-pack-protocol.md](planning/auto-vj-training-pack-protocol.md)
- Hotkey architecture refactor: [docs/planning/hotkey-architecture-refactor.md](planning/hotkey-architecture-refactor.md)
- Hotkey cross-platform conflict remap plan (2026-06-03): [docs/planning/hotkey-cross-platform-conflict-remap-plan-2026-06-03.md](planning/hotkey-cross-platform-conflict-remap-plan-2026-06-03.md)
- Prioritized action plan (2026-06-03): [docs/planning/prioritized-action-plan-2026-06-03.md](planning/prioritized-action-plan-2026-06-03.md)
- Effect tweakables backlog (2026-06-04): [docs/planning/effect-tweakables-backlog-2026-06-04.md](planning/effect-tweakables-backlog-2026-06-04.md)
- Feature review remediation plan (2026-06-10): [docs/planning/feature-review-remediation-plan-2026-06-10.md](planning/feature-review-remediation-plan-2026-06-10.md)
- Multi-head viewport regression tests issue (2026-06-14): [docs/planning/multihead-viewport-regression-tests-issue-2026-06-14.md](planning/multihead-viewport-regression-tests-issue-2026-06-14.md)
- Help screen additions milestone (2026-06-14): [docs/planning/help-additions-milestone-2026-06-14.md](planning/help-additions-milestone-2026-06-14.md)
- Global atomic state unification (2026-06-18): [docs/planning/global-state-unification-2026-06-18.md](planning/global-state-unification-2026-06-18.md)
- Compositor dedup implementation plan (2026-06-18): [docs/planning/compositor-dedup-implementation-plan-2026-06-18.md](planning/compositor-dedup-implementation-plan-2026-06-18.md)
- Deferred work register (2026-06-18): [docs/planning/deferred-work-2026-06-18.md](planning/deferred-work-2026-06-18.md)
- Configuration editor plan (2026-07-01): [docs/planning/configuration-editor-plan.md](planning/configuration-editor-plan.md)
- CTA in-app editor + extraction plan (2026-07-13): [docs/planning/cta-editor-and-extraction-plan.md](planning/cta-editor-and-extraction-plan.md)
- Auto VJ tags + hotkey system overhaul plan (2026-07-13): [docs/planning/vj-tags-and-hotkey-system-plan.md](planning/vj-tags-and-hotkey-system-plan.md)
- VJ mood-tag rollout spec + verification (2026-07-13): [docs/planning/vj-mood-tag-rollout.md](planning/vj-mood-tag-rollout.md)
- Deferred offscreen audience FBO plan (2026-06-18): [docs/planning/offscreen-audience-fbo-deferred-plan-2026-06-18.md](planning/offscreen-audience-fbo-deferred-plan-2026-06-18.md)
- Video drop-ins plan — Video Clips rename + new Video Player (2026-07-06): [docs/planning/video-drop-ins-2026-07-06.md](planning/video-drop-ins-2026-07-06.md)
- Mono-file refactor plan (2026-06-19): [docs/planning/mono-file-refactor-plan-2026-06-19.md](planning/mono-file-refactor-plan-2026-06-19.md)
- ProjectM-only mode + effects browser examination (2026-06-30): [docs/planning/projectm-only-mode-and-effects-browser-2026-06-30.md](planning/projectm-only-mode-and-effects-browser-2026-06-30.md)
- Effects consolidation analysis (Option B category packs selected 2026-06-30): [docs/planning/effects-consolidation-analysis.md](planning/effects-consolidation-analysis.md)
- DJ mixer drop-in plan — `dj-mixer-01` two-deck audio mixer for Pioneer DDJ-REV1 (2026-07-07): [docs/planning/dj-mixer-drop-in-plan.md](planning/dj-mixer-drop-in-plan.md)
- Mixer-only mode plan — boot profile + hosted single-window console (2026-07-18, lives with the mixer team): [drop-ins/dj-mixer-01/docs/mixer-only-mode-plan.md](../drop-ins/dj-mixer-01/docs/mixer-only-mode-plan.md)
- Second-window Linux mitigation strategies (2026-07-09, closed — SDL2 texture-framebuffer + moderngl/Wayland root-cause audit, explicit-GL fix implemented and owner-confirmed): [docs/planning/control-room-mixer-second-window-mitigation-strategies-2026-07-09.md](planning/control-room-mixer-second-window-mitigation-strategies-2026-07-09.md)
- Tooltip system plan — control room / mixer / overlays full-surface audit + shared architecture (2026-07-13): [docs/planning/tooltip-system-plan-2026-07-13.md](planning/tooltip-system-plan-2026-07-13.md)
- Control Room panel registry, pages & runtime layout — declarative `vj_api.register_operator_panel()` registry so drop-ins claim CR space instead of being hardcoded, alphabetical page tabs, runtime-store-owned layout prefs; supersedes drop-in-planning.md's CR follow-ups (2026-09-04, approved direction; bug-fix pass first): [planning/control-room-panel-registry-plan-2026-09-04.md](planning/control-room-panel-registry-plan-2026-09-04.md)
- Control Room deck-sim plan — controller-mirror view (toggle between master controls and an Akai APC mini mk2-shaped grid, two-way action/LED mapping, gated on midi-controllers-01) (2026-09-04, approved direction, lives with the control-room team): [drop-ins/control-room-01/docs/deck-sim-plan.md](../drop-ins/control-room-01/docs/deck-sim-plan.md)
- Director placement scoring — per-call "did the scene land" metrics with chance baselines, built into packaging (2026-09-03): [docs/planning/director-placement-scoring-2026-09-03.md](planning/director-placement-scoring-2026-09-03.md)
- E5 envelope-clock redesign patch — timing-correct onset envelope for the beat tracker, parked pending a stack re-tune (2026-09-03): [docs/planning/patches/e5-envelope-clock-redesign-2026-09-03.patch](planning/patches/e5-envelope-clock-redesign-2026-09-03.patch)
- MIDI drop-in extraction plan — moving core MIDI coupling into a drop-in (planning, 2026-06-18): [docs/planning/midi-drop-in-extraction.md](planning/midi-drop-in-extraction.md)
- Documentation CI/CD pipeline plan (draft, 2026-05-24): [docs/planning/documentation-cicd-pipeline-plan.md](planning/documentation-cicd-pipeline-plan.md)
- Auto VJ breakdown / impact / climax plan + report (status archive, 2026-06-18): [docs/planning/auto-vj-breakdown-impact-climax-plan.md](planning/auto-vj-breakdown-impact-climax-plan.md)
- In-app recording implementation plan (status archive, 2026-06-18): [docs/planning/recording-implementation-plan.md](planning/recording-implementation-plan.md)
- Audit response plan (status archive, 2026-06-18): [docs/planning/plan-audit-response.md](planning/plan-audit-response.md)
- Beta-1 cut checklist — primary + drop-ins (2026-05-24, status archive): [docs/planning/beta-1-cut-checklist-2026-05-24.md](planning/beta-1-cut-checklist-2026-05-24.md)
- Plan truth sync report (2026-05-24, status archive): [docs/planning/plan-truth-sync-2026-05-24.md](planning/plan-truth-sync-2026-05-24.md)
- Active audit tracker: [docs/audits](audits)
  - **Audio Out, CTA, OSC Bridge and Spotify audit — last of the series (2026-11-27; 0 P1, 8 P2, 22 P3, all open; recommended tests included):** [audits/2026-11-27-audio-out-cta-osc-spotify-audit.md](audits/2026-11-27-audio-out-cta-osc-spotify-audit.md)
  - **Video Out and MIDI Controllers audit (2026-11-27; 2 P1, 15 P2, 24 P3, all open; no hardware touched; recommended tests included):** [audits/2026-11-27-video-out-and-midi-controllers-audit.md](audits/2026-11-27-video-out-and-midi-controllers-audit.md)
  - **Webcam and Streaming audit (2026-11-27; 0 P1, 9 P2, 17 P3, all open; includes a live Rumble test-endpoint run and recommended tests):** [audits/2026-11-27-webcam-and-streaming-audit.md](audits/2026-11-27-webcam-and-streaming-audit.md)
  - **Banner, Lyrics and Chat audit (2026-11-27; 0 P1, 8 P2, 22 P3, all open; recommended tests included):** [audits/2026-11-27-banner-lyrics-chat-audit.md](audits/2026-11-27-banner-lyrics-chat-audit.md)
  - **Textures, Sims, Unicorn Tears and Grand Finale audit (2026-11-27; 0 P1, 8 P2, 19 P3, all open; recommended tests included):** [audits/2026-11-27-textures-sims-unicorn-tears-grand-finale-audit.md](audits/2026-11-27-textures-sims-unicorn-tears-grand-finale-audit.md)
  - **Media player + Image Showcase audit — media-01 and images-01 (2026-11-27; 2 P1, 17 P2, 26 P3, all open; recommended tests included):** [audits/2026-11-27-media-and-images-audit.md](audits/2026-11-27-media-and-images-audit.md)
  - **Video Clips + Videos audit — performance and clip loading (2026-11-27; 3 P1, 9 P2, 14 P3, all open; measured optimization options):** [audits/2026-11-27-video-clips-and-videos-audit.md](audits/2026-11-27-video-clips-and-videos-audit.md)
  - **Beat-flash, color-grade and candy-frame audit (2026-11-27; 0 P1, 4 P2, 27 P3, all open):** [audits/2026-11-27-beat-flash-color-grade-candy-frame-audit.md](audits/2026-11-27-beat-flash-color-grade-candy-frame-audit.md)
  - **Post-FX + video post-FX audit — postfx-01 and video-postfx-01 (2026-11-27; slot+hue+rotation chain reads the texture it writes, nine of ten slots end with a hard cut, vignette darkens the center, video layers blink at every loop, an unreadable clip starts a thread and logs a traceback every frame, 8 ms upload per 1080p layer frame, 0 P1 / 6 P2 / 18 P3):** [docs/audits/2026-11-27-postfx-and-video-postfx-audit.md](audits/2026-11-27-postfx-and-video-postfx-audit.md)
  - **Control Room + multi-head audit — control-room-01 and multi-head-01 (2026-11-27; Control Room destroyed inside its own event handler by Shift+M and by MOVE CONTROL ROOM HERE, HUD blanks the console, MIDI launcher cannot select, stale frames keep live hit rects, one bad panel freezes the console, excluded middle display still covered, no Wayland guard on runtime mode switch, 1 P1 / 12 P2 / 22 P3):** [docs/audits/2026-11-27-control-room-and-multi-head-audit.md](audits/2026-11-27-control-room-and-multi-head-audit.md)
  - **Effects packs + projectM audit — all 13 effects-* packs (68 effects) and projectm-01 (2026-11-26; every 09-30 effects finding still open, speed changes jump ~40 effects after the core apply_speed change, rides fail at any non-default march_steps, 3D Cube draws no cube, Particle Storm collapses to 24 particles, Hacker Terminal 2.0 shows no text, projectM delete follows symlinks out of the preset tree, 1 P1 / 25 P2 / 50 P3):** [docs/audits/2026-11-26-effects-and-projectm-audit.md](audits/2026-11-26-effects-and-projectm-audit.md)
  - **DJ mixer audit — engine, ui.py, controller, autoplay, library, hardware input (2026-11-26; phaser breaks real time, named output device leaves the mixer silent, headless run ends 25 s into its last track, library audit quarantines playable tracks, SETTINGS click moves hidden deck faders, double-click deletes a file, no load/eject guard on a playing deck, 1 failing test, 8 P1 / 40 P2 / 31 P3):** [docs/audits/2026-11-26-dj-mixer-audit.md](audits/2026-11-26-dj-mixer-audit.md)
  - **Tools audit — packaging, install, launchers, commit hooks, generators, beat-tracker bench (2026-11-25; release scripts overwrite archived builds, one-line installer runs unverified scripts from a mismatched repo path, default Linux install fails on Fedora, docs-check hook cannot fail, scoped pytest misses importing tests, seat refresh can rewind a drop-in branch, 4 P1 / 30 P2 / 29 P3):** [docs/audits/2026-11-25-tools-audit.md](audits/2026-11-25-tools-audit.md)
  - **Training kit audit — packager, daemon, replay harness, keystroke logger, train/promote (2026-11-25; packaging sweeps real screenshots and recordings into replay buckets, replay `--override` is a silent no-op for most director keys, `--seed` does not seed the controller, LLM prompt contradicts its own weights, promote pipeline changes nothing, 1 P1 / 10 P2 / 20 P3):** [docs/audits/2026-11-25-training-kit-audit.md](audits/2026-11-25-training-kit-audit.md)
  - **Auto VJ drop-in audit — auto_vj.py, beat_grid.py, Fire DJ celebration (2026-11-25; all 18 findings from 09-30 still open, audio-clock jump stalls the render thread, one NaN kills drop signals, ~30 `[auto_vj]` keys unsettable, silence does not reset v3, detector timing depends on frame rate, Fire DJ overlay never drawn, 4 P1 / 16 P2 / 30 P3):** [docs/audits/2026-11-25-auto-vj-audit.md](audits/2026-11-25-auto-vj-audit.md)
  - **Core audit — every line of `unicornviz/` (2026-11-25; perf-logging toggle exits the app, crash isolation still partial, ping-pong leak still open, dead capture after one failed read, early exits abort teardown, 42 Pillow advisories, 4 P1 / 22 P2 / 48 P3):** [docs/audits/2026-11-25-core-audit.md](audits/2026-11-25-core-audit.md)
  - **Hardware (APC mini mk2, DDJ-REV1) + real GPU run bug audit (2026-09-30; REV1 LEDs dead since 09-24, USB blip kills controllers for the session, "MIDI disabled" still drives the APC, dead APC faders, `--effect-duration` unusable, Ctrl+C crashes shutdown, APC left driverless after exit, 18 findings):** [docs/audits/2026-09-30-hardware-and-gpu-run-bug-audit.md](audits/2026-09-30-hardware-and-gpu-run-bug-audit.md)
  - **Effects + cameras bug audit — all 83 effects, their shaders and webcam-01 (2026-09-30; speed hotkeys hard-cut 34 effects, float32 hash collapse kills sparkles, Class A still open, wrapped phases pop, camera probe freezes the show, 20 findings):** [docs/audits/2026-09-30-effects-and-cameras-bug-audit.md](audits/2026-09-30-effects-and-cameras-bug-audit.md)
  - **UI files bug audit — every line of overlays.py + dj-mixer ui.py (2026-09-30; mixer-only boot profile takes no input, non-ASCII glyphs wrong, stuck quantized roll, THROW OUT dead air in hamster, backup restore undone by next save, 24 findings):** [docs/audits/2026-09-30-ui-files-bug-audit.md](audits/2026-09-30-ui-files-bug-audit.md)
  - **Windows bug audit (2026-09-30; bundled Python 3.11 breaks mixer track loads, installers skip drop-in deps, mic instead of loopback, mixer device picker, pythonw/console issues, 24 findings):** [docs/audits/2026-09-30-windows-bug-audit.md](audits/2026-09-30-windows-bug-audit.md)
  - **Auto VJ director + recommender bug audit (2026-09-30; full read — out-of-range genre profile never replaced, one toggle can end mode changes, drops never cancelled, 18 findings):** [docs/audits/2026-09-30-auto-vj-director-recommender-audit.md](audits/2026-09-30-auto-vj-director-recommender-audit.md)
  - **Bug audit — core + all drop-ins, bugs only (2026-09-30; ping-pong effect leak, recording/streaming main-thread freezes, partial crash isolation, settings-store wipe, 30 findings ranked):** [docs/audits/2026-09-30-bug-audit.md](audits/2026-09-30-bug-audit.md)
  - **Config menu coverage — config.toml keys vs. menu rows, gaps, owner decisions (2026-09-24):** [docs/audits/2026-09-24-config-menu-coverage-audit.md](audits/2026-09-24-config-menu-coverage-audit.md)
  - **Drop-in performance options audit — every drop-in's cost knobs, tiered for the config editor's Performance tab (2026-09-16):** [docs/audits/2026-09-16-dropin-performance-options.md](audits/2026-09-16-dropin-performance-options.md)
  - **System audit — bugs and unexpected side effects (2026-09-05; tests overwriting owner state, store race, per-frame silent excepts, open items ranked):** [docs/audits/2026-09-05-system-audit.md](audits/2026-09-05-system-audit.md)
  - **Director placement + detector observation — full day report (2026-09-03; E6 panel/ablation, owner variant E8 rounds 1–3, OSS bench, dense-envelope prototype):** [docs/audits/2026-09-03-director-and-detector-day-report.md](audits/2026-09-03-director-and-detector-day-report.md)
  - **BPM / tempo detection audit — internal analysis + external state of the art (2026-08-13):** [docs/audits/2026-08-13-bpm-tempo-detection-audit.md](audits/2026-08-13-bpm-tempo-detection-audit.md)
  - **Auto VJ music-theory & algorithms audit — drop-score redesign review (2026-08-11):** [docs/audits/2026-08-11-auto-vj-music-theory-audit.md](audits/2026-08-11-auto-vj-music-theory-audit.md)
  - **Auto VJ director scene-detection audit (2026-08-09):** [docs/audits/2026-08-09-director-scene-detection-audit.md](audits/2026-08-09-director-scene-detection-audit.md)
  - **Licensing & third-party code audit (2026-08-08):** [docs/audits/2026-08-08-licensing-audit.md](audits/2026-08-08-licensing-audit.md)
  - **BPM detector audit — the "consistently 20 hot" root cause (2026-08-04):** [docs/audits/2026-08-04-bpm-detector-audit.md](audits/2026-08-04-bpm-detector-audit.md)
  - **Full system audit — final pre-RC1 (2026-08-03):** [docs/audits/2026-08-03-full-system-audit.md](audits/2026-08-03-full-system-audit.md)
  - Windows platform report (2026-08-03): [docs/audits/2026-08-03-windows-platform-report.md](audits/2026-08-03-windows-platform-report.md)
  - Video render pipeline & platform audit (2026-07-08): [docs/audits/2026-07-08-render-pipeline-platform-audit.md](audits/2026-07-08-render-pipeline-platform-audit.md)
  - Feature review tracker (active): [docs/audits/feature-review.md](audits/feature-review.md)
  - Full system audit (2026-07-01): [docs/audits/2026-07-01-full-system-audit.md](audits/2026-07-01-full-system-audit.md)
  - Full system audit (2026-06-19): [docs/audits/2026-06-19-full-system-audit.md](audits/2026-06-19-full-system-audit.md)
  - Full system audit (2026-06-17): [docs/audits/2026-06-17-full-system-audit.md](audits/2026-06-17-full-system-audit.md)
- Archived debug and handoff notes: [docs/archive/debug](archive/debug)
  - Audio startup regression + validation hardening (2026-06-04): [docs/archive/debug/audio-startup-regression-2026-06-04.md](archive/debug/audio-startup-regression-2026-06-04.md)
  - Control room / DJ mixer second-window investigation (2026-07-08 → 2026-07-09, closed/resolved): [docs/archive/debug/control-room-mixer-second-window-investigation-2026-07-09.md](archive/debug/control-room-mixer-second-window-investigation-2026-07-09.md)
  - Auto VJ profile-aware beat detection (2026-05-22): [docs/archive/debug/auto-vj-profile-aware-detection-2026-05-22.md](archive/debug/auto-vj-profile-aware-detection-2026-05-22.md)
  - Auto VJ beat detection full rebuild plan (2026-05-21): [docs/archive/debug/auto-vj-beat-detection-rebuild-plan-2026-05-21.md](archive/debug/auto-vj-beat-detection-rebuild-plan-2026-05-21.md)
  - Auto VJ beat detection deep analysis & handoff (2026-05-21): [docs/archive/debug/auto-vj-handoff-2026-05-21.md](archive/debug/auto-vj-handoff-2026-05-21.md)
  - Auto VJ drop detection debug report (2026-05-21): [docs/archive/debug/auto-vj-drop-detection-debug-2026-05-21.md](archive/debug/auto-vj-drop-detection-debug-2026-05-21.md)
- Archived audit reports and review snapshots: [docs/archive/audits](archive/audits)
  - Full system audit (2026-06-01): [docs/archive/audits/2026-06-01-system-audit.md](archive/audits/2026-06-01-system-audit.md)
  - Hotkey refactor P0 hotfix brief (2026-06-01): [docs/archive/audits/2026-06-01-hotkey-refactor-regressions.md](archive/audits/2026-06-01-hotkey-refactor-regressions.md)
  - 24-hour committed-work regression audit (2026-06-03): [docs/archive/audits/2026-06-03-24h-regression-audit.md](archive/audits/2026-06-03-24h-regression-audit.md)
  - Drop-in README documentation audit (2026-05-19): [docs/archive/audits/dropin-audit-report-2026-05-19.md](archive/audits/dropin-audit-report-2026-05-19.md)
  - Drop-in submodule migration completion report (2026-05-19): [docs/archive/audits/submodule-migration-complete-2026-05-19.md](archive/audits/submodule-migration-complete-2026-05-19.md)
- Archived audits and notes formerly at the repo root: [docs/archive/legacy-root-audits](archive/legacy-root-audits)
  - Fedora 44 migration prep (last updated 2026-06-03): [docs/archive/legacy-root-audits/fedora-44-prep.md](archive/legacy-root-audits/fedora-44-prep.md)
  - Code audit (2026-05-14): [docs/archive/legacy-root-audits/2026-05-14-code-audit.md](archive/legacy-root-audits/2026-05-14-code-audit.md)
  - Multi-monitor (multi-head) audit (2026-05-10): [docs/archive/legacy-root-audits/multi-head-2026-05-10.md](archive/legacy-root-audits/multi-head-2026-05-10.md)
  - Code audit (2026-05-09): [docs/archive/legacy-root-audits/2026-05-09-code-audit.md](archive/legacy-root-audits/2026-05-09-code-audit.md)
  - Competitive analysis (2026-05-09): [docs/archive/legacy-root-audits/2026-05-09-competitive-analysis.md](archive/legacy-root-audits/2026-05-09-competitive-analysis.md)
  - Feature enhancement suggestions (2026-05-09): [docs/archive/legacy-root-audits/2026-05-09-feature-enhancements.md](archive/legacy-root-audits/2026-05-09-feature-enhancements.md)
- Historical/superseded notes: [docs/archive](archive)

## Documentation SOP

- Canonical user/developer docs live under `docs/`.
- Root markdown files are limited to top-level entry docs.
- New docs must be linked from at least one index page (the docs-check
  hook runs `tools/check_docs.py --fail-on-orphans` and rejects any
  `docs/**/*.md` not reachable from the root `README.md`).
- Maintained docs should include `Owner`, `Status`, and `Last updated`.
- Superseded docs should be moved to `docs/archive/` and marked as historical.

## Maintenance Checklist

- Update docs when behavior or controls change.
- Verify links when moving files.
- Keep drop-in docs status current in [drop-ins.md](drop-ins.md).
- Keep planning work visible in [../plan.md](../plan.md).
