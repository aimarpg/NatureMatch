from pathlib import Path

import yaml


def load_yaml(path: str | Path) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def load_station_section(path: str | Path, name: str) -> dict:
    try:
        config = load_yaml(path)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    section = config.get(name) if isinstance(config, dict) else None
    if not isinstance(section, dict):
        raise ValueError(f"{path}: expected a {name} mapping")
    return section


def load_ultrasonic_pins(path: str | Path) -> tuple[int, int]:
    config = load_station_section(path, "ultrasonic")
    outer, inner = config.get("a_pin_bcm"), config.get("b_pin_bcm")
    if any(type(pin) is not int or not 0 <= pin <= 27 for pin in (outer, inner)):
        raise ValueError("ultrasonic.a_pin_bcm and b_pin_bcm must be BCM GPIO numbers from 0 to 27")
    if outer == inner:
        raise ValueError("the two ultrasonic sensors must use different pins")
    return outer, inner
