# Graph Designer

The *Graph Designer* (*Create > Graph Designer*) lets you assemble a new hierarchy by placing nodes on a canvas and linking them, similar to how you would sketch it out on paper. Nothing is written to the soundbank until you press *Create*; any problems that prevent this are shown in the dialog.

## Building a Hierarchy

- Add nodes from the palette on the left, the *Add* menu, or by right clicking the canvas.
- Link nodes by dragging from an output terminal to an input terminal. Containers grow a new slot whenever their last free one is used.
- The *Templates* menu sets up common structures like simple, layered or switchable sounds and music playlists for you.

Node types the designer doesn't support yet are greyed out in the palette.

## Starting from an Existing Hierarchy

Right click a node in the soundbank tree and select *Open in Graph Designer* to load the node and everything below it. For events, their actions and the actions' targets are loaded as well. This is a convenient way to create a variation of an existing structure.

The loaded nodes are copies: pressing *Create* adds them as new objects with new IDs and leaves the originals untouched. Since the names of the originals are already taken, you will usually have to rename the event first. Parents outside of the loaded hierarchy (e.g. the *ActorMixer* of a sound) are shown as stand-ins, so the copies end up in the same place.

!!! note

    A few things cannot be represented in the designer and are simplified when loading:

    - A node used more than once by the same container (e.g. a segment appearing twice in a playlist) is only linked once.
    - Music tracks only keep their first source.
    - Actions of types the designer doesn't know are skipped.
