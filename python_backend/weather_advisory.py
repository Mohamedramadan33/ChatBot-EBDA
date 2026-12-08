"""Live weather advisory for a farm's coordinates (Open-Meteo, no API key required).

A farmer shares a location and gets the spray decision for right now plus the irrigation
deficit for the coming days. This is the single implementation: the Gradio UI's location
button and a WhatsApp location message both call it.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from .persona import format_message_for_channel

logger = logging.getLogger("agripulse")

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

SPRAY_FALLBACK_RULE = (
    "• **قاعدة الرش الحيوي العامة:** يُنصح برش زيت النيم وباسيلس Bt وترايكوديرما آخر النهار "
    "قبل الغروب عندما تكون سرعة الرياح أقل من 15 كم/ساعة والحرارة أقل من 32°م."
)


async def fetch_forecast(latitude: float, longitude: float) -> dict[str, Any] | None:
    """Current conditions plus a 5-day ET0/rain series. None when the service is unreachable."""
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": (
            "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,"
            "soil_temperature_6cm,soil_moisture_3_to_9cm"
        ),
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,et0_fao_evapotranspiration",
        "timezone": "auto",
        "forecast_days": 5,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(OPEN_METEO_FORECAST_URL, params=params)
            response.raise_for_status()
            return response.json()
    except Exception as exc:
        logger.warning("Open-Meteo request failed: %s", exc)
        return None


async def spray_and_irrigation_advisory(
    latitude: float,
    longitude: float,
    label: str = "موقع مزرعتك",
    channel: str = "widget",
) -> str:
    """The advisory text a farmer sees after sharing a location, formatted for the channel."""
    data = await fetch_forecast(latitude, longitude)
    if data is None:
        return format_message_for_channel(
            f"تم استلام إحداثيات الموقع ({latitude:.3f}, {longitude:.3f}) لمزرعتك، "
            "وتعذر سحب رصد الطقس اللحظي حالياً.\n\n" + SPRAY_FALLBACK_RULE,
            channel,
        )

    current = data.get("current", {})
    daily = data.get("daily", {})
    temp = current.get("temperature_2m")
    humidity = current.get("relative_humidity_2m")
    wind = current.get("wind_speed_10m") or 0
    rain_now = current.get("precipitation") or 0
    soil_temp = current.get("soil_temperature_6cm")
    soil_moisture = current.get("soil_moisture_3_to_9cm")

    et0_series = [value or 0.0 for value in (daily.get("et0_fao_evapotranspiration") or [])]
    rain_series = [value or 0.0 for value in (daily.get("precipitation_sum") or [])]
    deficit_mm = max(0.0, round(sum(et0_series) - sum(rain_series), 1))
    water_m3_feddan = round(deficit_mm * 4.2)

    spray_ok = (wind < 15) and (rain_now == 0) and (temp is None or temp <= 32)
    spray_status = (
        "✅ **مناسب للرش الحيوي آخر النهار قبل الغروب** (الرياح هادئة والظروف ممتازة لفاعلية "
        "زيت النيم وباسيلس Bt وترايكوديرما)."
        if spray_ok
        else "⚠️ **يفضل تأجيل الرش الحيوي الآن** بسبب ارتفاع سرعة الرياح أو الحرارة أو الأمطار، "
        "والانتظار لهدوء الرياح قبل الغروب."
    )
    humidity_note = (
        "• **تنبيه رطوبة:** الرطوبة النسبية مرتفعة؛ يُنصح بتوسيع التهوية والرش الوقائي "
        "بباسيلس ساتلس أو الكبريت الميكروني."
        if (humidity is not None and humidity >= 70)
        else "• **حالة الرطوبة:** معتدلة ومستقرة للعمليات الحقلية والرش الورقي لشاي الكمبوست."
    )
    message = (
        f"**نشرة الطقس الحي وتوصيات الرش والري العضوي — {label}** ({latitude:.3f}, {longitude:.3f}):\n\n"
        f"- **الطقس الآن:** الحرارة {temp}°م · الرطوبة {humidity}% · سرعة الرياح {wind} كم/س · "
        f"حرارة التربة {soil_temp}°م · رطوبة التربة {soil_moisture} م³/م³.\n"
        f"- **قرار الرش الحيوي:** {spray_status}\n"
        f"{humidity_note}\n"
        f"- **مقنن الري المتوقع (5 أيام القادمة):** البخر-نتح {round(sum(et0_series), 1)} مم "
        f"مقابل مطر {round(sum(rain_series), 1)} مم (~**{water_m3_feddan} م³ مياه للفدان** "
        "مضروباً في معامل المحصول)."
    )
    return format_message_for_channel(message, channel)
