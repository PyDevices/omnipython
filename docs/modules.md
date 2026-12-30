# Other modules

The modules that are a single file rather than a package. `appdev.lvgl`
sets up LVGL as it is imported, so it is described in [LVGL](guides/lvgl.md)
instead.

For `boarddev.configure_usb_device()` and `boarddev.configure_hosted_sdio()`,
see [ESP32-P4 startup settings](boards/board-contract.md#esp32-p4-startup-settings)
in the board contract.

Use {py:meth}`boardweb.Server.captive` to answer requests that match no route.
Use {py:meth}`boardweb.Request.authorize` to check a password before handling a
request.

```{eval-rst}
.. automodule:: avmp4mux

.. automodule:: backends

.. automodule:: boarddev

.. automodule:: boardweb

.. autoclass:: endpointkit.Registry
   :members: device_setting, set_device_setting, discover, pair_device

.. autoclass:: endpointkit.Provider
   :members: discover

.. automodule:: endpointkit.providers.boardserial

.. automodule:: endpointkit.providers.espnow

.. automodule:: endpointkit.providers.eth

.. automodule:: inputevents

.. automodule:: keycodes

.. automodule:: endpointkit.providers.lora

.. automodule:: orientation

.. automodule:: boardssdp

.. automodule:: endpointkit.providers.thread

.. automodule:: usb_hid

.. automodule:: endpointkit.providers.webserial

.. automodule:: wifi_manager

.. automodule:: endpointkit.providers.wifi
```

## omip

You can use [omip's package.json keys](reference/omip-package-json.md) to
choose install folders, runtime dependencies and native builds.

```{eval-rst}
.. automodule:: omip
```
