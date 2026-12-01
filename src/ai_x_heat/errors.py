class HeatError(Exception):
    """Invalid config, raw bundle, or computation."""


class ConfigError(HeatError):
    """The dashboard config cannot be used."""


class FetchError(HeatError):
    """The X API request failed, or the token is missing."""
