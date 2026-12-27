from __future__ import annotations
import atexit
from dearpygui import dearpygui as dpg


# Prevent interactions with dpg once python is exiting
_shutting_down = False


@atexit.register
def _mark_shutdown() -> None:
    global _shutting_down
    _shutting_down = True


class DpgItem:
    """Base class for Dear PyGui widget wrappers.

    Parameters
    ----------
    tag : int or str
        Unique identifier; auto-generated if 0.
    width : int
        Pixel width of the widget.
    """

    __instance_store: dict[str | int, DpgItem] = {}

    @classmethod
    def get_instance(cls, tag: str | int) -> DpgItem:
        return cls.__instance_store.get(tag)

    @classmethod
    def destroy_container(cls, dpg_root: str | int) -> None:
        # Popups and windows are root-level containers and may keep other objects alive through
        # closures. To avoid this we can either:
        # v1) pass callback for registering items for cleanup -> messy
        # v2) return list of items to explicitly cleanup -> messy
        # v3) traverse the dpg tree and close DpgItems explicitly -> yay

        if not dpg.does_item_exist(dpg_root):
            item = cls.__instance_store.pop(dpg_root, None)
            if item:
                item.destroy()
            return

        # Large containers can hold many thousands of items, but only a few of them
        # are DpgItems. Walking up from those is much faster than walking down.
        root = dpg.get_alias_id(dpg_root) if isinstance(dpg_root, str) else dpg_root
        found: list[tuple[int, DpgItem]] = []

        for tag, item in list(cls.__instance_store.items()):
            if not dpg.does_item_exist(tag):
                continue

            depth = 0
            current = dpg.get_alias_id(tag) if isinstance(tag, str) else tag
            while current and current != root:
                current = dpg.get_item_parent(current)
                depth += 1

            if current == root:
                found.append((depth, item))

        # Children first, like a walk down would
        for _, item in sorted(found, key=lambda x: -x[0]):
            item.destroy()
            cls.__instance_store.pop(item.tag, None)

    def __init__(self, tag: str = 0, ctx: str = None) -> None:
        if not tag:
            tag = dpg.generate_uuid()

        self._tag = tag
        self._ctx = ctx
        DpgItem.__instance_store[tag] = self

    def __del__(self):
        # __init__ may have failed before it got this far
        tag = getattr(self, "_tag", None)
        if tag is None:
            return

        if DpgItem.__instance_store.get(tag) is not self:
            # A later widget took this tag over. Its items are not ours to
            # delete, and many destroy() implementations would do exactly that
            return

        DpgItem.__instance_store.pop(tag, None)
        self.destroy()

    def destroy(self) -> None:
        pass

    def _delete_item(self, tag: str) -> bool:
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)
            try:
                dpg.remove_alias(tag)
            except SystemError:
                pass

            return True

        return False

    @property
    def tag(self) -> str:
        return self._tag

    def _t(self, suffix: str) -> str:
        if self._ctx:
            suffix = f"{self._ctx}/{suffix}"
        return f"{self._tag}/{suffix}"

    @property
    def size(self) -> tuple[int, int]:
        return dpg.get_item_rect_size(self._tag)

    @property
    def width(self) -> int:
        return dpg.get_item_rect_size(self._tag)[0]

    @property
    def height(self) -> int:
        return dpg.get_item_rect_size(self._tag)[1]
