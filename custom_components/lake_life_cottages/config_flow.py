"""config_flow.py for Lake Life Cottages Custom Integration."""

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult

from . import DOMAIN

_LOGGER = logging.getLogger(__name__)


class LakeLifeCottagesWSConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Lake Life Cottages Custom Integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial setup step initiated by the user interface."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Input validation can happen here (e.g., regex checking url format)
            if not user_input["url"].startswith(("ws://", "wss://")):
                errors["base"] = "invalid_url_protocol"
            else:
                return self.async_create_entry(title=user_input["url"], data=user_input)

        # Show input form to user
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("url", default="ws://192.168.1.50/stream"): str,
                    vol.Required("access_token"): str,
                }
            ),
            errors=errors,
        )
