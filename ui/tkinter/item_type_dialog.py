from .choice_dialog import ChoiceDialog


class ItemTypeDialog(ChoiceDialog):
    def __init__(self, parent_window, item_type, on_success):
        super().__init__(parent_window, "Item Type", "Choose what kind of item you're uploading.", "#129691",
                         lambda: item_type.names, lambda: item_type.current, item_type.get_info, on_success)
