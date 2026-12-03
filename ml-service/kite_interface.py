"""Compatibility aliases for older imports; Groww is the active broker."""

from groww_interface import (
    GrowwInterface as KiteInterface,
    LiveGroww as LiveKite,
    PaperGroww as PaperKite,
    create_groww,
    exceptions,
    get_active_groww,
)


def get_active_kite():
    return get_active_groww()


def create_kite(config: dict):
    return create_groww(config)
