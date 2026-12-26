"""Koordinátor BVK Water Meter: jeden scrape přes Browserless → všechny senzory + statistiky."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.components import persistent_notification
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util, slugify
from homeassistant.util.unit_conversion import VolumeConverter

from .const import (
    BROWSERLESS_TIMEOUT_MS,
    DOMAIN,
    HTTP_TIMEOUT_S,
    LOGIN_FAILED_PREFIX,
    MAX_LOGIN_FAILURES,
)
from .stats import add_months, compute_stats, months_range, prev_month

_LOGGER = logging.getLogger(__name__)


@dataclass
class BVKData:
    """Výsledek jednoho průchodu portálem."""

    value: float
    reading_time: str | None
    meter_number: str | None
    daily: dict[date, int] = field(default_factory=dict)
    monthly: dict[tuple[int, int], float] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    statistics_imported_days: int = 0


class BVKCoordinator(DataUpdateCoordinator[BVKData]):
    """Stahuje data z portálu BVK a importuje denní spotřebu do dlouhodobých statistik."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        session: aiohttp.ClientSession,
        name: str,
        username: str,
        password: str,
        browserless_url: str,
        browserless_token: str | None,
        js_code: str,
        update_interval: timedelta,
        backfill_months: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=None,  # YAML platforma, bez config entry
            name=DOMAIN,
            update_interval=update_interval,
        )
        self._session = session
        self._username = username
        self._password = password
        self._browserless_url = browserless_url
        self._browserless_token = browserless_token
        self._js_code = js_code
        self._backfill_months = backfill_months
        self.display_name = name
        # Externí statistika pro Energy dashboard: "bvk_water_meter:spotreba_<účet>"
        self.statistic_id = f"{DOMAIN}:spotreba_{slugify(username)}"
        self.login_failures = 0
        self._notification_id = f"{DOMAIN}_login_{slugify(username)}"

    # ------------------------------------------------------------------ update
    async def _async_update_data(self) -> BVKData:
        if self.login_failures >= MAX_LOGIN_FAILURES:
            # Žádný další pokus se špatným heslem – hrozí zablokování účtu
            raise UpdateFailed(
                f"Přihlašování pozastaveno po {self.login_failures} odmítnutých pokusech – "
                "oprav bvk_username/bvk_password v secrets.yaml a restartuj Home Assistant"
            )
        months = await self._async_months_to_fetch()
        raw = await self._async_call_browserless(months)

        for line in raw.get("log", []):
            _LOGGER.debug("scraper: %s", line)
        if not raw.get("ok"):
            error = str(raw.get("error") or "")
            if error.startswith(LOGIN_FAILED_PREFIX):
                self.login_failures += 1
                if self.login_failures >= MAX_LOGIN_FAILURES:
                    persistent_notification.async_create(
                        self.hass,
                        f"Portál BVK {self.login_failures}× po sobě odmítl přihlášení:\n\n"
                        f"`{error}`\n\n"
                        "Další pokusy jsou pozastaveny, aby se účet nezablokoval. "
                        "Ověř údaje na https://zis.bvk.cz/, oprav `bvk_username` / "
                        "`bvk_password` v `secrets.yaml` a restartuj Home Assistant.",
                        title="BVK Vodoměr: přihlášení selhalo",
                        notification_id=self._notification_id,
                    )
            raise UpdateFailed(f"Scraper: {error} (url={raw.get('url')})")
        if self.login_failures:
            self.login_failures = 0
            persistent_notification.async_dismiss(self.hass, self._notification_id)
        try:
            value = float(raw["value"])
        except (KeyError, TypeError, ValueError) as err:
            raise UpdateFailed(f"Scraper vrátil neplatnou hodnotu: {raw.get('value')!r}") from err

        daily: dict[date, int] = {}
        for row in raw.get("daily") or []:
            try:
                daily[date.fromisoformat(row["date"])] = int(row["liters"])
            except (KeyError, TypeError, ValueError):
                continue
        monthly: dict[tuple[int, int], float] = {}
        for row in raw.get("monthly") or []:
            try:
                y, m = (int(x) for x in row["month"].split("-"))
                monthly[(y, m)] = float(row["m3"])
            except (KeyError, TypeError, ValueError):
                continue
        warnings = list(raw.get("warnings") or [])
        for w in warnings:
            _LOGGER.warning("BVK: %s", w)

        data = BVKData(
            value=value,
            reading_time=raw.get("reading_time"),
            meter_number=raw.get("meter_number"),
            daily=daily,
            monthly=monthly,
            stats=compute_stats(daily, monthly, dt_util.now().date()),
            warnings=warnings,
        )

        # Import do statistik nesmí shodit senzory
        try:
            data.statistics_imported_days = await self._async_insert_statistics(daily)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("BVK: import denní spotřeby do statistik selhal")

        _LOGGER.info(
            "BVK: stav %.3f m³ (odečet %s), denních záznamů %d, do statistik %d dní",
            value,
            data.reading_time,
            len(daily),
            data.statistics_imported_days,
        )
        return data

    async def _async_call_browserless(self, months: list[tuple[int, int]]) -> dict[str, Any]:
        params = {"timeout": str(BROWSERLESS_TIMEOUT_MS)}
        if self._browserless_token:
            params["token"] = self._browserless_token
        payload = {
            "code": self._js_code,
            "context": {
                "username": self._username,
                "password": self._password,
                "months": [list(m) for m in months],
            },
        }
        try:
            async with self._session.post(
                f"{self._browserless_url}/chromium/function",
                params=params,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT_S),
            ) as resp:
                if resp.status != 200:
                    text = (await resp.text())[:300]
                    raise UpdateFailed(f"Browserless HTTP {resp.status}: {text}")
                data = await resp.json(content_type=None)
        except asyncio.TimeoutError as err:
            raise UpdateFailed(f"Timeout {HTTP_TIMEOUT_S} s při volání Browserless") from err
        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Browserless nedostupný: {err}") from err
        except ValueError as err:
            raise UpdateFailed(f"Neplatná JSON odpověď Browserless: {err}") from err
        if not isinstance(data, dict):
            raise UpdateFailed(f"Neočekávaná odpověď Browserless: {str(data)[:200]}")
        return data

    # ------------------------------------------------------------- statistics
    async def _async_last_stat_date(self) -> date | None:
        last = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, 1, self.statistic_id, True, {"sum"}
        )
        rows = last.get(self.statistic_id) if last else None
        if not rows:
            return None
        return dt_util.as_local(dt_util.utc_from_timestamp(rows[0]["start"])).date()

    async def _async_months_to_fetch(self) -> list[tuple[int, int]]:
        """Aktuální + předchozí měsíc; při prvním běhu nebo po výpadku i starší měsíce."""
        today = dt_util.now().date()
        cur = (today.year, today.month)
        prev = prev_month(*cur)
        oldest = add_months(*cur, -(self._backfill_months - 1))
        try:
            last = await self._async_last_stat_date()
        except Exception:  # noqa: BLE001 – recorder nedostupný → jen běžné měsíce
            _LOGGER.exception("BVK: nelze zjistit poslední statistiku")
            return [prev, cur]
        if last is None:
            start = oldest
        else:
            start = max(oldest, min(prev, (last.year, last.month)))
        return months_range(start, cur)

    async def _async_insert_statistics(self, daily: dict[date, int]) -> int:
        """Upsert denních řádků (start = místní půlnoc dne, sum = kumulativ v m³)."""
        if not daily:
            return 0
        days = sorted(daily)
        first_start = dt_util.start_of_local_day(days[0])

        # Základ součtu = poslední uložený řádek PŘED prvním importovaným dnem
        before = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            first_start - timedelta(days=400),
            first_start,  # konec je exkluzivní (start_ts < end)
            {self.statistic_id},
            "hour",
            None,
            {"sum"},
        )
        rows_before = before.get(self.statistic_id) if before else None
        base = float(rows_before[-1]["sum"] or 0.0) if rows_before else 0.0

        cumulative = base
        stats: list[StatisticData] = []
        for d in days:
            m3 = daily[d] / 1000.0
            cumulative += m3
            stats.append(
                StatisticData(
                    start=dt_util.start_of_local_day(d),
                    state=round(m3, 3),
                    sum=round(cumulative, 3),
                )
            )

        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"{self.display_name} – denní spotřeba (portál BVK)",
            source=DOMAIN,
            statistic_id=self.statistic_id,
            unit_class=VolumeConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        )
        async_add_external_statistics(self.hass, metadata, stats)
        return len(stats)
