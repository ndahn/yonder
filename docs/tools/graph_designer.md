# Graph Designer

The *Graph Designer* (*Create > Graph Designer*) lets you assemble a new hierarchy or edit an existing one by placing nodes on a canvas and linking them, similar to how you would sketch it out on paper. Nothing is written to the soundbank until you press *Apply*; any problems that prevent this are shown in the dialog.

## Building a Hierarchy

- Add nodes from the palette on the left, the *Add* menu, or by right clicking the canvas.
- Link nodes by dragging from an output terminal to an input terminal. Containers grow a new slot whenever their last free one is used.
- The *Templates* menu sets up common structures like simple, layered or switchable sounds and music playlists for you.
- Music tracks can hold several sources. Use *Arrange Tracks* on a segment to place and trim them, and to set its loop points and markers.

Node types the designer doesn't support yet are greyed out in the palette.

## Editing an Existing Hierarchy

Right click a node in the soundbank tree and select *Open in Graph Designer* to load the node and everything below it. For events, their actions and the actions' targets are loaded as well. Parents outside of the loaded hierarchy (e.g. the *ActorMixer* of a sound) are shown as stand-ins.

Pressing *Apply* edits the loaded nodes in place. Only what the designer shows is changed, everything else (e.g. fade times or transition rules) is kept. New nodes on the canvas are added to the soundbank as usual. A node that is also played by events outside of the canvas is marked, since your changes affect those as well. To create a variation instead, copy and paste the hierarchy first (*Copy > Hierarchy*) and open the copy.

Removing a loaded node from the canvas or unlinking it from its parent removes it from the hierarchy, but not from the soundbank. These nodes are pinned after applying, so you can reattach or delete them.

!!! note

    A few things cannot be shown in the designer. They are kept as they are, but cannot be edited:

    - Actions of types the designer doesn't know.
    - Children of random and switch containers that are not part of the playlist or assigned to a switch.
