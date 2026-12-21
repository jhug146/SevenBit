from state.config.base_config import BaseConfig


class AccountConfig(BaseConfig):
    def load(self, data):
        self._data = data
        self.current_key = data["default"]
        self._current = data[self.current_key]
        self._validate()

    @property
    def names(self):
        """Every account in accounts.json."""
        return [key for key in self._data if key != "default"]

    def refresh_names(self, data):
        """Pick up accounts added to accounts.json since start-up, keeping the current one as it is."""
        self._data = {**data, self.current_key: self._current}

    @property
    def name(self): return self._current["name"]

    @property
    def appid(self): return self._current["credentials"]["appid"]

    @property
    def certid(self): return self._current["credentials"]["certid"]

    @property
    def refresh_token(self): return self._current["credentials"].get("refresh_token")

    @property
    def allowed_destinations(self): return self._current.get("allowed_destinations")

    @property
    def build_condition(self): return self._current["build_condition"]

    @property
    def website_url(self): return self._current["website"]["url"]

    @property
    def website_item(self): return self._current["website"]["item"]

    @property
    def website_images(self): return self._current["website"]["images"]

    @property
    def fastforex_api_key(self): return self._current["fastforex-api-key"]

    @property
    def import_folder(self): return self._current["import_folder"]

    def policies(self, item_type_name): return self._current["policies"][item_type_name]

    def set_upload_attr(self, upload):
        self.upload = upload

    def switch_account(self, name):
        try:
            self._current = self._data[name]
            self.current_key = name
            self.upload.update_connections()
            return True
        except (ValueError, KeyError):
            return False
