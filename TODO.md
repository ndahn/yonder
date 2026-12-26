# Open Points

## Playback
- Music transitions: the default 500 ms fade also applies when entering the first segment. Transition curves, step modes and sync points are not respected, and random playlist modes keep no state.
- Actions: SetVolume, Seek, SetGameParameter and the other property actions are not supported.
- Random/sequence containers: Delay and TriggerRate transitions of continuous containers play without a transition. The GUI can't switch a container to continuous yet.
- Parent properties: the player doesn't apply the actor mixers above the played node. Same for rtpc defaults (STMG of the init bank) and layer containers' `initial_rtpc`. See the yonder bank idea below.

## Code
- `convenience.py`: several functions are marked untested, one as outdated (it also has a "TODO trims").
- Unfinished GUI parts:
  - layer editing ("TODO sorry :)")
  - graph_points curve and other placeholders in `section_widgets.py`
  - playlists can't be edited in the node panels
  - no batch processing in the convert wav dialog
  - designer nodes lack effects, aux sends and ducking
- Streamed wems are not copied when saving a bank to a new location (`yonder.py`, "copy streamed wems to new location").
- Large attributes panels are slow: the transition matrix of the main MSC in cs_smain creates about 100k items (a click handler registry and a tooltip per cell) and takes several seconds to build in the app.
- `attenuation_plot.py` and `interpolation_curve.py` redraw their custom series every frame while visible, which keeps dpg's callback thread busy. The graph view now draws static items instead.

## Ideas
- yonder bank: ship the vanilla actor mixer hierarchy, buses and rtpc defaults of each game as a stripped down bank, and generate a mod specific one when a mod ships its own cs_main or init bank.
  Once these can be generated from game and mod files, `amx.json` and `gamesyncs.json` can be dropped.
