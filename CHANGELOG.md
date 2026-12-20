v1.0.28 20th December 2026 - Optional production on/off switch (firmware 7 and 8): with ENVOY_INSTALLER_USER / ENVOY_INSTALLER_PASS set, the state of /ivp/mod/603980032/mode/power is published to PRODUCTION_TOPIC (default MQTT_TOPIC + "/production", ON/OFF, retained) every PRODUCTION_INTERVAL seconds (default 60) and ON/OFF commands on PRODUCTION_TOPIC + "/set" are applied. Home Assistant finds it as a switch through MQTT discovery (MQTT_DISCOVERY, default on). The Envoy only accepts this endpoint from an installer token; installer tokens last 12 hours and are renewed automatically. Retained commands are ignored so a restart never replays one.

v1.0.27 20th December 2026 - Optional per-microinverter data (INVERTERS, firmware 7 and 8): polls /api/v1/production/inverters and /ivp/pdm/device_data every INVERTERS_INTERVAL seconds (default 60) and publishes one retained JSON document to INVERTERS_TOPIC (default MQTT_TOPIC + "/inverters") with watts, lifetime/today Wh, AC/DC voltage and current and temperature per serial. Micros missing from device_data keep their last values, so lifetime counters never go backwards; the cache is restored from the retained message after a restart.

v1.0.26 5th December 2026 - Resilient startup: the first /info request now has a timeout, retries for a few minutes and falls back to the other scheme if ENVOY_USE_HTTPS is wrong, so a transient outage or a firmware that dropped port 80 no longer kills the add-on with a traceback. The scheme that answered is reused by the polling and streaming loops. Malformed or unreadable /info now exits with a clear message instead of a NameError. ENVOY_PASSWORD removed (the installer password is always derived from the serial number); ENVOY_USER / ENVOY_USER_PASS are optional and only used by firmware 7 and 8. Error retries are floored at one second, stdout is unbuffered, and log timestamps are no longer frozen at process start.

v1.0.25 13th November 2026 - Implemented HTTP connection pooling via requests.Session() to keep connections alive and significantly reduce processing load on the Envoy. With thanks to @justinh998

v1.0.24 27th June 2026 - Changes to restore stream when used on Raspberry Pi on using Home Assistant v 2026.6.4 and Operating system version 6.18.33-haos-raspi. 
Also adds option to build as a standalone container without HomeAssistant

v1.0.22 10th January 2026 - Change Boolean settings in options.json for use in standalone

v1.0.21 24th December 2025 - Add option to fully use https endpoints to cater for new firmware D8.3.5286 (da7504) and later thanks to https://github.com/joergbattermann

v1.0.20 6th December 2025 - Update Documentation example for Home Assistant changes to template: formatting

v1.0.18 20th Sept 2024 - Better handling for Batteries allowing it to be optional 

v1.0.15 19th Sept 2024 - Added Version 8 battery support with thanks to https://github.com/Underlyingglitch

v1.0.14 28th July - add debug code. ONLY ENABLE FOR TESTING !!!!!!

v1.0.12 23rd July - cater for R5 Envoy

v1.0.11 20th July 2023 Cache the token in a file, only generating a new one if the cached one is not avaliable or expired.

Firmware 5 and 7 compatible thanks to helderfmf

** Note - you must now configure your Envoy username and password to obtain token for Firmware 7

Auto find which firmware is installed in Envoy.

Auto generate token for firmware 7.

Auto generate password for firmware 5.

MQTT_TOPIC configurable.

MQTT_TOPIC_FREEDS configurable Optionally.

Get values with 1s interval for FW 7.

v1.0.7      - 22nd December 2022 - Updated Documentation for new mqtt integration method in configuration.yaml

Auto generate password for firmware 5.

v1.0.4      - 10th April 2022 - Added delay in start

v1.0.3      - 8th April 2022 - Added Mqtt Port to Configuration

v1.0.2      - 8th April 2022 - Update Documentation

v1.0.1      - 7th April 2022 - Initial release
