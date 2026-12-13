"""config_flow.py for Lake Life Cottages Custom Integration."""

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

from .const import DOMAIN
from .devices import KINDS

# The options form's checkbox, and the kinds that it fills in
ADD_ALL = "add_all"
ADD_ALL_KINDS = ("lock", "thermostat")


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

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ShareDevicesFlow:
        """Choose the devices to share."""
        return ShareDevicesFlow()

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


class ShareDevicesFlow(OptionsFlowWithReload):
    """Choose the devices to share, with the integration's Configure button.

    They're chosen by entity ID, and kept by registry ID, which stays the same
    when one is renamed.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the devices shared now, and save those chosen."""
        registry = er.async_get(self.hass)
        errors: dict[str, str] = {}

        if user_input is None:
            chosen = {
                kind: [
                    entry.entity_id
                    for id_ in self.config_entry.options.get(kind, [])
                    if (entry := registry.entities.get_entry(id_))
                ]
                for kind in KINDS
            }
        else:
            chosen = {kind: user_input.get(kind, []) for kind in KINDS}
            if user_input.get(ADD_ALL):
                # shown again with them filled in, to look over first
                for kind in ADD_ALL_KINDS:
                    chosen[kind] = list(
                        dict.fromkeys([*chosen[kind], *self._all_of(kind)])
                    )
            else:
                options: dict[str, list[str]] = {}
                for kind, entity_ids in chosen.items():
                    entries = [registry.async_get(id_) for id_ in entity_ids]
                    options[kind] = [entry.id for entry in entries if entry]
                    if len(options[kind]) < len(entity_ids):
                        # (a few made in YAML have no ID of their own)
                        errors[kind] = "no_unique_id"
                if not errors:
                    return self.async_create_entry(data=options)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(ADD_ALL, default=False): bool,
                    **{
                        vol.Optional(
                            kind, description={"suggested_value": chosen[kind]}
                        ): EntitySelector(
                            EntitySelectorConfig(
                                filter={"domain": domains}, multiple=True
                            )
                        )
                        for kind, domains in KINDS.items()
                    },
                }
            ),
            errors=errors,
        )

    @callback
    def _all_of(self, kind: str) -> list[str]:
        """Return every entity of a kind that's in use."""
        return sorted(
            entry.entity_id
            for entry in er.async_get(self.hass).entities.values()
            if entry.domain in KINDS[kind] and not entry.disabled
        )
