"""Prepare built-in dataset extensions."""

from .tdx.abi import read_abi


def prepare_plugins(config):
    return {"tdx-abi": read_abi(config.abi, config.abi_scopes)} if config.abi else {}
