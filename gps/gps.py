#!/usr/bin/env python3
"""Configure the NEO-F10N and forward UBX NAV-PVT data to CAN."""

import os
import struct
import time

import can
import serial
from dotenv import find_dotenv, load_dotenv
from pyubx2 import UBXMessage, UBXReader, UBX_PROTOCOL


load_dotenv(find_dotenv())


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


GPS_SERIAL_PORT = os.getenv("GPS_SERIAL_PORT", "/dev/serial0")
GPS_BAUD_RATE = int(os.getenv("GPS_BAUD_RATE", "230400"))
GPS_CAN_CHANNEL = os.getenv("GPS_CAN_CHANNEL", "vcan0")
CAN_INTERFACE = os.getenv("CAN_INTERFACE", "socketcan")
CAN_FD = env_bool("CAN_FD", False)
CAN_EXTENDED_ID = env_bool("CAN_EXTENDED_ID", False)
CAN_BITRATE_SWITCH = env_bool("CAN_BITRATE_SWITCH", CAN_FD)
CAN_GPS_BASE_ID = int(os.getenv("CAN_GPS_BASE_ID", "0x500"), 0)

GPS_CONFIG = [
    ("CFG_RATE_MEAS", 100),
    ("CFG_RATE_NAV", 1),
    ("CFG_NAVSPG_DYNMODEL", 4),
    ("CFG_UART1OUTPROT_UBX", 1),
    ("CFG_UART1OUTPROT_NMEA", 0),
    ("CFG_MSGOUT_UBX_NAV_PVT_UART1", 1),
]


def configure_neo_f10n(ser: serial.Serial) -> bool:
    """Configure 10 Hz Automotive NAV-PVT output in RAM and await its ACK."""
    message = UBXMessage.config_set(layers=1, transaction=0, cfgData=GPS_CONFIG)
    ser.reset_input_buffer()
    ser.write(message.serialize())
    ser.flush()

    reader = UBXReader(ser, protfilter=UBX_PROTOCOL)
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        if not ser.in_waiting:
            time.sleep(0.01)
            continue
        _, parsed = reader.read()
        if parsed is None:
            continue
        if parsed.identity == "ACK-ACK":
            return True
        if parsed.identity == "ACK-NAK":
            return False
    return False


def _is_valid_fix(parsed) -> bool:
    flags = getattr(parsed, "flags", None)
    gnss_fix_ok = getattr(flags, "gnssFixOK", None)
    if gnss_fix_ok is None:
        # NAV-PVT fix types 2 and above represent a 2D/3D position fix.
        return parsed.fixType >= 2
    return bool(gnss_fix_ok) and parsed.fixType >= 2


def _telemetry_values(parsed) -> tuple[int, int, int, int, int, int, int, int, int, bool]:
    """Convert NAV-PVT fields to the documented CAN integer scales."""
    return (
        round(parsed.lat * 1e7),
        round(parsed.lon * 1e7),
        round(parsed.gSpeed * 0.36),  # mm/s to 0.01 km/h
        round(parsed.headMot / 1000),  # 1e-5 degrees to 0.01 degrees
        round(parsed.hMSL / 10),  # mm to 0.01 m
        int(parsed.fixType),
        int(parsed.diffSoln),
        int(parsed.numSV),
        int(parsed.hAcc),  # mm to 0.001 m
        _is_valid_fix(parsed),
    )


def _send_sample(bus: can.BusABC, parsed) -> None:
    lat, lon, speed, heading, altitude, fix_type, diff_soln, num_sv, h_acc, valid = (
        _telemetry_values(parsed)
    )
    valid_byte = int(valid)

    if CAN_FD:
        # 26 data bytes plus padding to the valid 32-byte CAN-FD payload size.
        payload = struct.pack(
            "<iiIHiBBBBI6x",
            lat,
            lon,
            speed,
            heading,
            altitude,
            fix_type,
            diff_soln,
            num_sv,
            valid_byte,
            h_acc,
        )
        messages = [(CAN_GPS_BASE_ID, payload)]
    else:
        messages = [
            (CAN_GPS_BASE_ID, struct.pack("<ii", lat, lon)),
            (CAN_GPS_BASE_ID + 1, struct.pack("<IH2x", speed, heading)),
            (CAN_GPS_BASE_ID + 2, struct.pack("<iI", altitude, h_acc)),
            (
                CAN_GPS_BASE_ID + 3,
                struct.pack("<BBBB4x", valid_byte, fix_type, diff_soln, num_sv),
            ),
        ]

    for arbitration_id, payload in messages:
        message = can.Message(
            arbitration_id=arbitration_id,
            data=payload,
            is_extended_id=CAN_EXTENDED_ID,
            is_fd=CAN_FD,
            bitrate_switch=CAN_BITRATE_SWITCH if CAN_FD else False,
        )
        bus.send(message, timeout=0.1)


def main() -> None:
    if not env_bool("GPS_ENABLED", True):
        print("GPS forwarding is disabled by GPS_ENABLED.")
        return

    max_id = 0x1FFFFFFF if CAN_EXTENDED_ID else 0x7FF
    id_count = 1 if CAN_FD else 4
    if CAN_GPS_BASE_ID < 0 or CAN_GPS_BASE_ID + id_count - 1 > max_id:
        raise ValueError(
            f"CAN_GPS_BASE_ID must allow {id_count} {'extended' if CAN_EXTENDED_ID else 'standard'} ID(s)"
        )

    with serial.Serial(GPS_SERIAL_PORT, GPS_BAUD_RATE, timeout=1.0) as gps:
        print(f"Configuring NEO-F10N on {GPS_SERIAL_PORT} at {GPS_BAUD_RATE} baud...")
        if configure_neo_f10n(gps):
            print("Configuration confirmed: 10 Hz Automotive UBX-NAV-PVT.")
        else:
            print("Warning: no configuration ACK received; continuing to read NAV-PVT.")

        reader = UBXReader(gps, protfilter=UBX_PROTOCOL)
        with can.interface.Bus(
            channel=GPS_CAN_CHANNEL,
            interface=CAN_INTERFACE,
            fd=CAN_FD,
        ) as bus:
            print(
                f"Sending GPS data to {GPS_CAN_CHANNEL} ({'CAN-FD' if CAN_FD else 'CAN 2.0'}), "
                f"base ID 0x{CAN_GPS_BASE_ID:X}."
            )
            consecutive_can_errors = 0
            last_can_error_log = 0.0
            try:
                while True:
                    _, parsed = reader.read()
                    if parsed is None or parsed.identity != "NAV-PVT":
                        continue
                    try:
                        _send_sample(bus, parsed)
                    except can.CanError as exc:
                        consecutive_can_errors += 1
                        now = time.monotonic()
                        if now - last_can_error_log >= 5.0:
                            print(
                                f"CAN transmit failed ({consecutive_can_errors} consecutive samples; "
                                f"dropping current sample): {exc}. Check {GPS_CAN_CHANNEL} state "
                                "and CAN-FD settings."
                            )
                            last_can_error_log = now
                    else:
                        if consecutive_can_errors:
                            print("CAN transmission recovered.")
                            consecutive_can_errors = 0
            except KeyboardInterrupt:
                print("GPS CAN forwarding stopped.")


if __name__ == "__main__":
    main()
