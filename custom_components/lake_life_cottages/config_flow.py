"""config_flow.py for Lake Life Cottages Custom Integration."""

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult

from .const import DOMAIN


def _schema(url: str | None = None) -> vol.Schema:
    """Return the form's fields, with the server address filled in if known."""
    return vol.Schema(
        {
            vol.Required("url", default=url or vol.UNDEFINED): str,
            vol.Required("access_token"): str,
        }
    )


def _cleaned(user_input: dict[str, Any]) -> dict[str, str]:
    """Return the fields without the spaces a paste can bring along."""
    return {
        "url": user_input["url"].strip(),
        "access_token": user_input["access_token"].strip(),
    }


class LakeLifeCottagesWSConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Lake Life Cottages Custom Integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up the connection."""
        errors: dict[str, str] = {}

        if user_input is not None:
            data = _cleaned(user_input)
            if data["url"].startswith(("ws://", "wss://")):
                return self.async_create_entry(title=data["url"], data=data)
            errors["base"] = "invalid_url_protocol"

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input["url"] if user_input else None),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the server address or the key, such as for a new key."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            data = _cleaned(user_input)
            if data["url"].startswith(("ws://", "wss://")):
                return self.async_update_reload_and_abort(
                    entry, title=data["url"], data=data
                )
            errors["base"] = "invalid_url_protocol"

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(user_input["url"] if user_input else entry.data["url"]),
            errors=errors,
        )
