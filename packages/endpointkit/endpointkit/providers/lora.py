# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Send and hear LoRa packets, with the board's radio as an endpointkit ``lora.radio`` endpoint.

Register the provider on a board whose config has a ``lora`` role, and the
radio is listed under ``lora.radio`` as ``lora:radio``. Choose it, then open
it at a frequency your region allows (915 MHz in the Americas, 868 in
Europe, 433 in parts of Asia)::

    import endpointkit
    from endpointkit.providers import lora as loraradio

    loraradio.register()
    endpointkit.select("lora.radio", "lora:radio")
    radio = loraradio.open_radio(915.0)    # you pick the frequency; nothing guesses it
    radio.send(b"hello")                   # milliseconds on the air
    got = radio.recv(5000)                 # (payload, rssi_dbm, snr_db) or None
    radio.close()                          # the radio's power off again

Choosing the radio only marks it chosen: the radio has power, and its pins
are driven, from `open_radio` until `Radio.close`. A board config with no
``lora`` role lists nothing, and `register` says so by raising `OSError`, so a
caller can leave the kind out.

The packets are point-to-point LoRa, 1 to 255 bytes: no LoRaWAN, no
addressing. Every radio within range on the same frequency and spreading
factor hears every packet.
"""

import endpointkit

try:
    import board_peripherals
except ImportError:  # a computer, or a firmware with no board config
    board_peripherals = None

#: The kind's name.
KIND = "lora.radio"

#: The role a board config names its LoRa radio by.
ROLE = "lora"


class Radio:
    """One open LoRa radio, powered until `close`.

    Args:
        device: what the board config's ``lora()`` made (``sx1262.SX1262``).
        release: called with the role's name on `close`, to switch the radio off.
    """

    def __init__(self, device, release=None):
        self.device = device
        self._release = release
        self.closed = False

    def send(self, data):
        """Transmit *data* (1 to 255 bytes) and wait until it's out.

        Returns:
            The milliseconds it took on the air.
        """
        if self.closed:
            raise OSError("the radio is closed")
        return self.device.send(bytes(data))

    def recv(self, timeout_ms=0):
        """Listen up to *timeout_ms* for a packet.

        Returns:
            ``(payload, rssi_dbm, snr_db)``, or None when none came.
        """
        if self.closed:
            raise OSError("the radio is closed")
        return self.device.receive(timeout_ms)

    def channel_active(self):
        """True when another radio's preamble is on the air here."""
        return self.device.channel_active()

    def close(self):
        """Switch the radio off, where the board can."""
        if self.closed:
            return
        self.closed = True
        if self._release is not None:
            self._release(ROLE)

    deinit = close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class LoraRadios(endpointkit.Provider):
    """The board's LoRa radio under ``lora.radio``: one endpoint, ``lora:radio``.

    Args:
        peripherals: the board's ``board_peripherals`` module.
    """

    kind = KIND
    name = "lora"

    def __init__(self, peripherals):
        endpointkit.Provider.__init__(self)
        self.peripherals = peripherals

    def _has_radio(self):
        return ROLE in getattr(self.peripherals, "PERIPHERALS", ())

    def scan(self):
        if not self._has_radio():
            return []
        return [self.endpoint("radio", "LoRa radio", caps={"role": ROLE})]

    def apply(self, endpoint, chosen):
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE

    def open(self, endpoint, mhz, sf=9, bw_khz=125, power_dbm=10):
        """Power the radio, tune it to *mhz* and give it as a `Radio`.

        *mhz* has no default: the frequency a radio may use depends on where
        you are. Keep *power_dbm* legal there too.

        Raises:
            OSError: the board config has no LoRa radio.
        """
        if not self._has_radio():
            raise OSError("this board config has no LoRa radio")
        release = getattr(self.peripherals, "release", None)
        device = getattr(self.peripherals, ROLE)()
        try:
            device.configure(mhz, sf=sf, bw_khz=bw_khz, power_dbm=power_dbm)
        except Exception:
            if release is not None:
                release(ROLE)
            raise
        return Radio(device, release)


_provider = []


def register(registry=None, peripherals=None):
    """Make the ``lora.radio`` kind known and register this board's radio once.

    Registering again returns the provider already registered.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own when None.
        peripherals: the board's ``board_peripherals``; the imported one when None.

    Raises:
        OSError: the board config has no ``lora`` role, so there is no radio to list.
    """
    if _provider and registry is None:
        return _provider[0]
    if peripherals is None:
        peripherals = board_peripherals
    if ROLE not in getattr(peripherals, "PERIPHERALS", ()):
        raise OSError("this board config has no LoRa radio")
    endpointkit.add_kind(KIND, endpointkit.ONE, "LoRa radio", "settings_input_antenna")
    provider = LoraRadios(peripherals)
    (registry if registry is not None else endpointkit).register(provider)
    if registry is None:
        _provider.append(provider)
    return provider


def open_radio(mhz, registry=None, **settings):
    """Open the chosen LoRa radio at *mhz*; see `LoraRadios.open`.

    Raises:
        OSError: no LoRa radio is chosen.
    """
    registry = registry if registry is not None else endpointkit.registry
    chosen = registry.selected(KIND)
    if not chosen:
        raise OSError("no LoRa radio is chosen")
    return chosen[0].provider.open(chosen[0], mhz, **settings)
