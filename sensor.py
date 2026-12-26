"""Senzory BVK Water Meter – stav vodoměru a statistiky spotřeby (data z portálu BVK)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components.sensor import (
    PLATFORM_SCHEMA as SENSOR_PLATFORM_SCHEMA,
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    CONF_NAME,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    PERCENTAGE,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant, callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BROWSERLESS_TOKEN,
    CONF_BROWSERLESS_URL,
    CONF_ENERGY_BACKFILL_MONTHS,
    DEFAULT_BROWSERLESS_URL,
    DEFAULT_ENERGY_BACKFILL_MONTHS,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    MAX_ENERGY_BACKFILL_MONTHS,
    METER_REPLACEMENT_MIN_DROP_M3,
    NOISE_DECREASE_M3,
)
from .coordinator import BVKCoordinator, BVKData

_LOGGER = logging.getLogger(__name__)

PLATFORM_SCHEMA = SENSOR_PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_USERNAME): cv.string,
        vol.Required(CONF_PASSWORD): cv.string,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_BROWSERLESS_URL, default=DEFAULT_BROWSERLESS_URL): cv.url,
        vol.Optional(CONF_BROWSERLESS_TOKEN): cv.string,
        vol.Optional(
            CONF_ENERGY_BACKFILL_MONTHS, default=DEFAULT_ENERGY_BACKFILL_MONTHS
        ): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_ENERGY_BACKFILL_MONTHS)),
    }
)

SCRAPER_JS_PATH = Path(__file__).parent / "scraper.js"


def _local_midnight(iso: str | None) -> datetime | None:
    return dt_util.start_of_local_day(date.fromisoformat(iso)) if iso else None


@dataclass(frozen=True, kw_only=True)
class BVKStatDescription(SensorEntityDescription):
    """Popis statistického senzoru."""

    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    last_reset_fn: Callable[[dict[str, Any]], datetime | None] | None = None


STAT_SENSORS: tuple[BVKStatDescription, ...] = (
    BVKStatDescription(
        key="spotreba_tyden",
        name="spotřeba tento týden",
        icon="mdi:calendar-week",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda s: s.get("week_m3"),
        last_reset_fn=lambda s: _local_midnight(s.get("week_start")),
        attrs_fn=lambda s: {
            "od": s.get("week_start"),
            "dni_s_daty": s.get("week_days"),
            "minuly_tyden_m3": s.get("last_week_m3"),
            "minuly_tyden_kompletni": s.get("last_week_complete"),
            "poslednich_7_dni_m3": s.get("last7_m3"),
        },
    ),
    BVKStatDescription(
        key="spotreba_mesic",
        name="spotřeba tento měsíc",
        icon="mdi:calendar-month",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda s: s.get("month_m3"),
        last_reset_fn=lambda s: _local_midnight(s.get("month_start")),
        attrs_fn=lambda s: {
            "dni_s_daty": s.get("month_days"),
            "minuly_mesic_m3": s.get("prev_month_m3"),
            "poslednich_30_dni_m3": s.get("last30_m3"),
        },
    ),
    BVKStatDescription(
        key="spotreba_rok",
        name="spotřeba tento rok",
        icon="mdi:calendar",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda s: s.get("year_m3"),
        last_reset_fn=lambda s: _local_midnight(s.get("year_start")),
        attrs_fn=lambda s: {
            "zdroj": s.get("year_source"),
            "mesice_m3": s.get("year_months"),
            "minuly_rok_m3": s.get("prev_year_m3"),
            "minuly_rok_pocet_mesicu": s.get("prev_year_months_count"),
        },
    ),
    BVKStatDescription(
        key="prumer_den",
        name="průměrná denní spotřeba",
        icon="mdi:water-outline",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="L/den",
        suggested_display_precision=0,
        value_fn=lambda s: s.get("avg_month_l"),
        attrs_fn=lambda s: {
            "obdobi": "aktuální měsíc (dny s daty)",
            "dni": s.get("month_days"),
            "prumer_7_dni_l": s.get("avg7_l"),
            "prumer_30_dni_l": s.get("avg30_l"),
            "posledni_den": s.get("last_day"),
            "posledni_den_l": s.get("last_day_l"),
        },
    ),
    BVKStatDescription(
        key="porovnani_mesic",
        name="porovnání s minulým měsícem",
        icon="mdi:compare-horizontal",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        value_fn=lambda s: s.get("compare_pct"),
        attrs_fn=lambda s: {
            "porovnavane_dny": f"1.–{s.get('compare_days')}." if s.get("compare_days") else None,
            "tento_mesic_m3": s.get("month_m3"),
            "minuly_mesic_stejne_obdobi_m3": s.get("prev_month_same_period_m3"),
            "rozdil_m3": s.get("compare_diff_m3"),
            "minuly_mesic_celkem_m3": s.get("prev_month_m3"),
        },
    ),
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Nastavení platformy z configuration.yaml."""
    js_code = await hass.async_add_executor_job(SCRAPER_JS_PATH.read_text, "utf-8")
    username: str = config[CONF_USERNAME]
    name: str = config[CONF_NAME]

    coordinator = BVKCoordinator(
        hass,
        session=async_get_clientsession(hass),
        name=name,
        username=username,
        password=config[CONF_PASSWORD],
        browserless_url=config[CONF_BROWSERLESS_URL].rstrip("/"),
        browserless_token=config.get(CONF_BROWSERLESS_TOKEN),
        js_code=js_code,
        update_interval=config.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        backfill_months=config[CONF_ENERGY_BACKFILL_MONTHS],
    )

    entities: list[SensorEntity] = [BVKMeterSensor(coordinator, name, username)]
    entities += [BVKStatSensor(coordinator, name, username, d) for d in STAT_SENSORS]
    async_add_entities(entities)

    # První scrape na pozadí – setup platformy má limit 60 s, scrape trvá 15–30 s
    hass.async_create_background_task(coordinator.async_refresh(), "bvk_water_meter_first_refresh")


class BVKMeterSensor(CoordinatorEntity[BVKCoordinator], RestoreSensor):
    """Stav chytrého vodoměru BVK v m³ (total_increasing, s ochranou proti chybným poklesům)."""

    _attr_device_class = SensorDeviceClass.WATER
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
    _attr_suggested_display_precision = 3
    _attr_icon = "mdi:water-pump"

    def __init__(self, coordinator: BVKCoordinator, name: str, username: str) -> None:
        super().__init__(coordinator)
        self._attr_name = name
        # Stejné unique_id jako v1/v2 → zachová se entity_id v registru
        self._attr_unique_id = f"bvk_water_meter_{username}"
        self._reading_time: str | None = None
        self._meter_number: str | None = None
        self._last_success: datetime | None = None
        self._note: str | None = None
        self._pending_replacement: tuple[float, str | None] | None = None
        self._processed: BVKData | None = None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        err = self.coordinator.last_exception
        return {
            "reading_time": self._reading_time,
            "meter_number": self._meter_number,
            "last_success": self._last_success.isoformat() if self._last_success else None,
            "last_error": str(err) if err and not self.coordinator.last_update_success else self._note,
            "pending_meter_replacement": (
                self._pending_replacement[0] if self._pending_replacement else None
            ),
            "energy_statistic_id": self.coordinator.statistic_id,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None and last.native_value is not None:
            try:
                self._attr_native_value = float(last.native_value)
            except (TypeError, ValueError):
                pass
        if (last_state := await self.async_get_last_state()) is not None:
            self._reading_time = last_state.attributes.get("reading_time")
            self._meter_number = last_state.attributes.get("meter_number")
        if self.coordinator.data is not None:
            self._apply(self.coordinator.data)

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.last_update_success and self.coordinator.data is not None:
            self._apply(self.coordinator.data)
        self.async_write_ha_state()

    def _apply(self, data: BVKData) -> None:
        if data is self._processed:  # stejná data (např. listener po neúspěšném refreshi)
            return
        self._processed = data
        value, reading_time = data.value, data.reading_time
        previous = self._attr_native_value
        drop = float(previous) - value if previous is not None else 0.0

        if drop > NOISE_DECREASE_M3:
            if drop < METER_REPLACEMENT_MIN_DROP_M3:
                self._note = f"Ignorován drobný pokles {previous} → {value} m³"
                _LOGGER.warning("BVK: %s", self._note)
                return
            pending = self._pending_replacement
            confirmed = (
                pending is not None
                and value >= pending[0] - NOISE_DECREASE_M3
                and reading_time is not None
                and reading_time != pending[1]
            )
            if not confirmed:
                self._pending_replacement = (value, reading_time)
                self._note = (
                    f"Možná výměna vodoměru: {previous} → {value} m³ "
                    f"(odečet {reading_time}), čekám na potvrzení dalším odečtem"
                )
                _LOGGER.warning("BVK: %s", self._note)
                return
            _LOGGER.warning(
                "BVK: výměna vodoměru potvrzena (%s → %s m³, odečty %s a %s)",
                previous, value, pending[1], reading_time,
            )

        self._pending_replacement = None
        self._attr_native_value = value
        self._reading_time = reading_time
        self._meter_number = data.meter_number or self._meter_number
        self._last_success = dt_util.now()
        self._note = None


class BVKStatSensor(CoordinatorEntity[BVKCoordinator], SensorEntity):
    """Statistika spotřeby počítaná z denních/měsíčních dat portálu."""

    entity_description: BVKStatDescription

    def __init__(
        self,
        coordinator: BVKCoordinator,
        name: str,
        username: str,
        description: BVKStatDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_name = f"{name} {description.name}"
        self._attr_unique_id = f"bvk_water_meter_{username}_{description.key}"

    @property
    def _stats(self) -> dict[str, Any] | None:
        return self.coordinator.data.stats if self.coordinator.data else None

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self._stats) if self._stats else None

    @property
    def last_reset(self) -> datetime | None:
        fn = self.entity_description.last_reset_fn
        return fn(self._stats) if fn and self._stats else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self._stats) if fn and self._stats else None
